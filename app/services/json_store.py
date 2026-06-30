"""JSON file store — durable local state for a personal trading bot.

Replaces Postgres for single-user operation. All data is persisted as JSON
files in a ``data/`` directory. Idempotency is enforced in-code by checking
existing records before inserting.

Thread-safe via a single asyncio.Lock per file.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

from ..config import get_settings


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utcnow_dt() -> datetime:
    return datetime.now(timezone.utc)


class JsonStore:
    """Drop-in replacement for Store that uses JSON files instead of Postgres.

    Each "table" is a JSON file containing a list of records. IDs are
    auto-incremented integers. The store loads the file on first access,
    mutates in-memory, and writes back atomically (temp file + rename).
    """

    def __init__(self, data_dir: Optional[str] = None) -> None:
        s = get_settings()
        self.data_dir = data_dir or s.data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self._locks: dict[str, asyncio.Lock] = {}
        self._cache: dict[str, list[dict]] = {}

    def _lock(self, name: str) -> asyncio.Lock:
        if name not in self._locks:
            self._locks[name] = asyncio.Lock()
        return self._locks[name]

    def _path(self, name: str) -> str:
        return os.path.join(self.data_dir, f"{name}.json")

    def _load(self, name: str) -> list[dict]:
        if name in self._cache:
            return self._cache[name]
        path = self._path(name)
        if os.path.exists(path):
            with open(path, "r") as f:
                data = json.load(f)
        else:
            data = []
        self._cache[name] = data
        return data

    def _save(self, name: str) -> None:
        data = self._cache.get(name, [])
        path = self._path(name)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2, default=str)
        os.replace(tmp, path)

    def _next_id(self, records: list[dict]) -> int:
        return max((r.get("id", 0) for r in records), default=0) + 1

    def _ns(self, record: dict) -> SimpleNamespace:
        return SimpleNamespace(**record)

    # --- Intents ---

    async def create_intent(
        self,
        client_order_id: str,
        symbol: str,
        mint: str,
        side: str,
        target_usd: float,
        bar_ts: str,
        reason: Optional[str] = None,
        risk_checks: Optional[dict] = None,
    ) -> SimpleNamespace:
        async with self._lock("intents"):
            records = self._load("intents")
            # Idempotency: check existing
            for r in records:
                if r["client_order_id"] == client_order_id:
                    return self._ns(r)
            record = {
                "id": self._next_id(records),
                "client_order_id": client_order_id,
                "symbol": symbol,
                "mint": mint,
                "side": side,
                "target_usd": target_usd,
                "bar_ts": bar_ts,
                "status": "PENDING",
                "reason": reason,
                "risk_checks": json.dumps(risk_checks) if risk_checks else None,
                "created_at": _utcnow_iso(),
            }
            records.append(record)
            self._save("intents")
            return self._ns(record)

    async def get_intent_by_coid(self, client_order_id: str) -> Optional[SimpleNamespace]:
        records = self._load("intents")
        for r in records:
            if r["client_order_id"] == client_order_id:
                return self._ns(r)
        return None

    async def update_intent_status(self, intent_id: int, status: str) -> None:
        async with self._lock("intents"):
            records = self._load("intents")
            for r in records:
                if r["id"] == intent_id:
                    r["status"] = status
                    break
            self._save("intents")

    # --- Orders ---

    async def create_order(
        self,
        client_order_id: str,
        symbol: str,
        mint: str,
        side: str,
        quote_currency: str,
        target_usd: float,
    ) -> SimpleNamespace:
        async with self._lock("orders"):
            records = self._load("orders")
            # Idempotency: check existing
            for r in records:
                if r["client_order_id"] == client_order_id:
                    return self._ns(r)
            now = _utcnow_iso()
            record = {
                "id": self._next_id(records),
                "client_order_id": client_order_id,
                "symbol": symbol,
                "mint": mint,
                "side": side,
                "quote_currency": quote_currency,
                "target_usd": target_usd,
                "status": "PENDING",
                "tx_signature": None,
                "slot": None,
                "filled_usd": None,
                "price": None,
                "price_impact_pct": None,
                "slippage_bps": None,
                "error": None,
                "created_at": now,
                "updated_at": now,
            }
            records.append(record)
            self._save("orders")
            return self._ns(record)

    async def get_order_by_coid(self, client_order_id: str) -> Optional[SimpleNamespace]:
        records = self._load("orders")
        for r in records:
            if r["client_order_id"] == client_order_id:
                return self._ns(r)
        return None

    async def update_order(self, order_id: int, **kwargs: Any) -> None:
        async with self._lock("orders"):
            records = self._load("orders")
            for r in records:
                if r["id"] == order_id:
                    r.update(kwargs)
                    r["updated_at"] = _utcnow_iso()
                    break
            self._save("orders")

    async def list_orders(self, limit: int = 50) -> list[SimpleNamespace]:
        records = self._load("orders")
        records = sorted(records, key=lambda r: r.get("created_at", ""), reverse=True)
        return [self._ns(r) for r in records[:limit]]

    # --- Fills ---

    async def create_fill(
        self,
        order_id: int,
        tx_signature: str,
        slot: int,
        symbol: str,
        side: str,
        amount_usd: float,
        price: float,
        price_impact_pct: Optional[float] = None,
        confirmed: bool = True,
    ) -> SimpleNamespace:
        async with self._lock("fills"):
            records = self._load("fills")
            record = {
                "id": self._next_id(records),
                "order_id": order_id,
                "tx_signature": tx_signature,
                "slot": slot,
                "symbol": symbol,
                "side": side,
                "amount_usd": amount_usd,
                "price": price,
                "price_impact_pct": price_impact_pct,
                "confirmed": confirmed,
                "created_at": _utcnow_iso(),
            }
            records.append(record)
            self._save("fills")
            return self._ns(record)

    # --- Positions ---

    async def get_open_position(self, symbol: str) -> Optional[SimpleNamespace]:
        records = self._load("positions")
        for r in records:
            if r["symbol"] == symbol and r["status"] == "open":
                return self._ns(r)
        return None

    async def get_all_open_positions(self) -> list[SimpleNamespace]:
        records = self._load("positions")
        return [self._ns(r) for r in records if r["status"] == "open"]

    async def open_position(
        self,
        symbol: str,
        mint: str,
        entry_price: float,
        entry_usd: float,
        bar_ts: str,
    ) -> SimpleNamespace:
        async with self._lock("positions"):
            records = self._load("positions")
            record = {
                "id": self._next_id(records),
                "symbol": symbol,
                "mint": mint,
                "side": "long",
                "entry_price": entry_price,
                "entry_usd": entry_usd,
                "current_price": None,
                "current_usd": None,
                "unrealized_pnl_usd": None,
                "realized_pnl_usd": 0.0,
                "status": "open",
                "opened_at": _utcnow_iso(),
                "closed_at": None,
                "bar_ts": bar_ts,
            }
            records.append(record)
            self._save("positions")
            return self._ns(record)

    async def close_position(
        self,
        position_id: int,
        exit_price: float,
        exit_usd: float,
        realized_pnl: float,
    ) -> None:
        async with self._lock("positions"):
            records = self._load("positions")
            for r in records:
                if r["id"] == position_id:
                    r["status"] = "closed"
                    r["current_price"] = exit_price
                    r["current_usd"] = exit_usd
                    r["unrealized_pnl_usd"] = 0.0
                    r["realized_pnl_usd"] = realized_pnl
                    r["closed_at"] = _utcnow_iso()
                    break
            self._save("positions")

    async def update_position_mark(
        self,
        position_id: int,
        current_price: float,
        current_usd: float,
        unrealized_pnl: float,
    ) -> None:
        async with self._lock("positions"):
            records = self._load("positions")
            for r in records:
                if r["id"] == position_id:
                    r["current_price"] = current_price
                    r["current_usd"] = current_usd
                    r["unrealized_pnl_usd"] = unrealized_pnl
                    break
            self._save("positions")

    async def list_positions(self, open_only: bool = False, limit: int = 50) -> list[SimpleNamespace]:
        records = self._load("positions")
        if open_only:
            records = [r for r in records if r["status"] == "open"]
        records = sorted(records, key=lambda r: r.get("opened_at", ""), reverse=True)
        return [self._ns(r) for r in records[:limit]]

    # --- BotStatus (singleton) ---

    async def get_bot_status(self) -> Optional[SimpleNamespace]:
        records = self._load("bot_status")
        if records:
            return self._ns(records[0])
        return None

    async def upsert_bot_status(self, **kwargs: Any) -> SimpleNamespace:
        async with self._lock("bot_status"):
            records = self._load("bot_status")
            if records:
                records[0].update(kwargs)
                records[0]["updated_at"] = _utcnow_iso()
            else:
                records.append({
                    "id": 1,
                    "execution_mode": "paper",
                    "trading_enabled": False,
                    "kill_switch": False,
                    "kill_reason": None,
                    "equity_usd": None,
                    "high_water_mark": None,
                    "drawdown_pct": None,
                    "daily_pnl_pct": None,
                    "open_positions": 0,
                    "last_trade_ts": None,
                    "last_reconcile_ts": None,
                    "last_bar_ts": None,
                    "consecutive_errors": 0,
                    "updated_at": _utcnow_iso(),
                    **kwargs,
                })
            self._save("bot_status")
            return self._ns(records[0])

    # --- Equity snapshots ---

    async def add_equity_snapshot(
        self,
        equity_usd: float,
        cash_usd: float,
        positions_usd: float,
        realized_pnl: float,
        unrealized_pnl: float,
    ) -> SimpleNamespace:
        async with self._lock("equity_snapshots"):
            records = self._load("equity_snapshots")
            record = {
                "id": self._next_id(records),
                "timestamp": _utcnow_iso(),
                "equity_usd": equity_usd,
                "cash_usd": cash_usd,
                "positions_usd": positions_usd,
                "realized_pnl_usd": realized_pnl,
                "unrealized_pnl_usd": unrealized_pnl,
            }
            records.append(record)
            self._save("equity_snapshots")
            return self._ns(record)

    async def latest_equity_snapshot(self) -> Optional[SimpleNamespace]:
        records = self._load("equity_snapshots")
        if not records:
            return None
        records = sorted(records, key=lambda r: r.get("timestamp", ""))
        return self._ns(records[-1])

    # --- Run ledger ---

    async def get_run_ledger(self, bar_ts: str) -> Optional[SimpleNamespace]:
        records = self._load("run_ledger")
        for r in records:
            if r["bar_ts"] == bar_ts:
                return self._ns(r)
        return None

    async def create_run_ledger(self, bar_ts: str) -> SimpleNamespace:
        async with self._lock("run_ledger"):
            records = self._load("run_ledger")
            record = {
                "id": self._next_id(records),
                "bar_ts": bar_ts,
                "status": "RUNNING",
                "symbols_evaluated": 0,
                "orders_placed": 0,
                "orders_filled": 0,
                "orders_skipped": 0,
                "errors": None,
                "started_at": _utcnow_iso(),
                "completed_at": None,
            }
            records.append(record)
            self._save("run_ledger")
            return self._ns(record)

    async def complete_run_ledger(
        self,
        ledger_id: int,
        status: str,
        symbols_evaluated: int,
        orders_placed: int,
        orders_filled: int,
        orders_skipped: int,
        errors: Optional[list[str]] = None,
    ) -> None:
        async with self._lock("run_ledger"):
            records = self._load("run_ledger")
            for r in records:
                if r["id"] == ledger_id:
                    r["status"] = status
                    r["symbols_evaluated"] = symbols_evaluated
                    r["orders_placed"] = orders_placed
                    r["orders_filled"] = orders_filled
                    r["orders_skipped"] = orders_skipped
                    r["errors"] = json.dumps(errors) if errors else None
                    r["completed_at"] = _utcnow_iso()
                    break
            self._save("run_ledger")

    async def list_run_ledger(self, limit: int = 20) -> list[SimpleNamespace]:
        records = self._load("run_ledger")
        records = sorted(records, key=lambda r: r.get("started_at", ""), reverse=True)
        return [self._ns(r) for r in records[:limit]]

    # --- Reconciliation ---

    async def add_reconcile_event(
        self,
        drift_pct: Optional[float],
        discrepancies: list[dict],
        halted: bool,
    ) -> SimpleNamespace:
        async with self._lock("reconcile_events"):
            records = self._load("reconcile_events")
            record = {
                "id": self._next_id(records),
                "timestamp": _utcnow_iso(),
                "drift_pct": drift_pct,
                "discrepancies": json.dumps(discrepancies),
                "halted": halted,
            }
            records.append(record)
            self._save("reconcile_events")
            return self._ns(record)

    async def list_reconcile_events(self, limit: int = 20) -> list[SimpleNamespace]:
        records = self._load("reconcile_events")
        records = sorted(records, key=lambda r: r.get("timestamp", ""), reverse=True)
        return [self._ns(r) for r in records[:limit]]

    # --- Commit (no-op for JSON) ---

    async def commit(self) -> None:
        pass
