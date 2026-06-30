"""Postgres repository — durable transactional source of truth.

All money-state writes go through this layer. ``client_order_id`` UNIQUE
constraints provide DB-level idempotency backstops for both intents and orders.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    BotStatus,
    EquitySnapshot,
    Fill,
    Intent,
    Order,
    Position,
    ReconcileEvent,
    RunLedger,
)


class Store:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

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
    ) -> Intent:
        intent = Intent(
            client_order_id=client_order_id,
            symbol=symbol,
            mint=mint,
            side=side,
            target_usd=target_usd,
            bar_ts=bar_ts,
            status="PENDING",
            reason=reason,
            risk_checks=json.dumps(risk_checks) if risk_checks else None,
        )
        self.s.add(intent)
        await self.s.flush()
        return intent

    async def get_intent_by_coid(self, client_order_id: str) -> Optional[Intent]:
        result = await self.s.execute(
            select(Intent).where(Intent.client_order_id == client_order_id)
        )
        return result.scalar_one_or_none()

    async def update_intent_status(self, intent_id: int, status: str) -> None:
        await self.s.execute(
            update(Intent).where(Intent.id == intent_id).values(status=status)
        )

    # --- Orders ---

    async def create_order(
        self,
        client_order_id: str,
        symbol: str,
        mint: str,
        side: str,
        quote_currency: str,
        target_usd: float,
    ) -> Order:
        order = Order(
            client_order_id=client_order_id,
            symbol=symbol,
            mint=mint,
            side=side,
            quote_currency=quote_currency,
            target_usd=target_usd,
            status="PENDING",
        )
        self.s.add(order)
        await self.s.flush()
        return order

    async def get_order_by_coid(self, client_order_id: str) -> Optional[Order]:
        result = await self.s.execute(
            select(Order).where(Order.client_order_id == client_order_id)
        )
        return result.scalar_one_or_none()

    async def update_order(
        self, order_id: int, **kwargs
    ) -> None:
        await self.s.execute(update(Order).where(Order.id == order_id).values(**kwargs))

    async def list_orders(self, limit: int = 50) -> list[Order]:
        result = await self.s.execute(
            select(Order).order_by(Order.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())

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
    ) -> Fill:
        fill = Fill(
            order_id=order_id,
            tx_signature=tx_signature,
            slot=slot,
            symbol=symbol,
            side=side,
            amount_usd=amount_usd,
            price=price,
            price_impact_pct=price_impact_pct,
            confirmed=confirmed,
        )
        self.s.add(fill)
        await self.s.flush()
        return fill

    # --- Positions ---

    async def get_open_position(self, symbol: str) -> Optional[Position]:
        result = await self.s.execute(
            select(Position).where(
                Position.symbol == symbol, Position.status == "open"
            )
        )
        return result.scalar_one_or_none()

    async def get_all_open_positions(self) -> list[Position]:
        result = await self.s.execute(
            select(Position).where(Position.status == "open")
        )
        return list(result.scalars().all())

    async def open_position(
        self,
        symbol: str,
        mint: str,
        entry_price: float,
        entry_usd: float,
        bar_ts: str,
    ) -> Position:
        pos = Position(
            symbol=symbol,
            mint=mint,
            side="long",
            entry_price=entry_price,
            entry_usd=entry_usd,
            status="open",
            bar_ts=bar_ts,
        )
        self.s.add(pos)
        await self.s.flush()
        return pos

    async def close_position(
        self,
        position_id: int,
        exit_price: float,
        exit_usd: float,
        realized_pnl: float,
    ) -> None:
        await self.s.execute(
            update(Position)
            .where(Position.id == position_id)
            .values(
                status="closed",
                current_price=exit_price,
                current_usd=exit_usd,
                unrealized_pnl_usd=0.0,
                realized_pnl_usd=realized_pnl,
                closed_at=datetime.now(timezone.utc),
            )
        )

    async def update_position_mark(
        self,
        position_id: int,
        current_price: float,
        current_usd: float,
        unrealized_pnl: float,
    ) -> None:
        await self.s.execute(
            update(Position)
            .where(Position.id == position_id)
            .values(
                current_price=current_price,
                current_usd=current_usd,
                unrealized_pnl_usd=unrealized_pnl,
            )
        )

    async def list_positions(self, open_only: bool = False, limit: int = 50) -> list[Position]:
        stmt = select(Position).order_by(Position.opened_at.desc()).limit(limit)
        if open_only:
            stmt = stmt.where(Position.status == "open")
        result = await self.s.execute(stmt)
        return list(result.scalars().all())

    # --- BotStatus (singleton row) ---

    async def get_bot_status(self) -> Optional[BotStatus]:
        result = await self.s.execute(select(BotStatus).limit(1))
        return result.scalar_one_or_none()

    async def upsert_bot_status(self, **kwargs) -> BotStatus:
        existing = await self.get_bot_status()
        if existing:
            await self.s.execute(
                update(BotStatus).where(BotStatus.id == existing.id).values(**kwargs)
            )
            await self.s.flush()
            await self.s.refresh(existing)
            return existing
        status = BotStatus(**kwargs)
        self.s.add(status)
        await self.s.flush()
        return status

    # --- Equity snapshots ---

    async def add_equity_snapshot(
        self,
        equity_usd: float,
        cash_usd: float,
        positions_usd: float,
        realized_pnl: float,
        unrealized_pnl: float,
    ) -> EquitySnapshot:
        snap = EquitySnapshot(
            equity_usd=equity_usd,
            cash_usd=cash_usd,
            positions_usd=positions_usd,
            realized_pnl_usd=realized_pnl,
            unrealized_pnl_usd=unrealized_pnl,
        )
        self.s.add(snap)
        await self.s.flush()
        return snap

    async def latest_equity_snapshot(self) -> Optional[EquitySnapshot]:
        result = await self.s.execute(
            select(EquitySnapshot).order_by(EquitySnapshot.timestamp.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    # --- Run ledger ---

    async def get_run_ledger(self, bar_ts: str) -> Optional[RunLedger]:
        result = await self.s.execute(
            select(RunLedger).where(RunLedger.bar_ts == bar_ts)
        )
        return result.scalar_one_or_none()

    async def create_run_ledger(self, bar_ts: str) -> RunLedger:
        ledger = RunLedger(bar_ts=bar_ts, status="RUNNING")
        self.s.add(ledger)
        await self.s.flush()
        return ledger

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
        await self.s.execute(
            update(RunLedger)
            .where(RunLedger.id == ledger_id)
            .values(
                status=status,
                symbols_evaluated=symbols_evaluated,
                orders_placed=orders_placed,
                orders_filled=orders_filled,
                orders_skipped=orders_skipped,
                errors=json.dumps(errors) if errors else None,
                completed_at=datetime.now(timezone.utc),
            )
        )

    # --- Reconciliation ---

    async def add_reconcile_event(
        self,
        drift_pct: Optional[float],
        discrepancies: list[dict],
        halted: bool,
    ) -> ReconcileEvent:
        event = ReconcileEvent(
            drift_pct=drift_pct,
            discrepancies=json.dumps(discrepancies),
            halted=halted,
        )
        self.s.add(event)
        await self.s.flush()
        return event

    async def list_reconcile_events(self, limit: int = 20) -> list[ReconcileEvent]:
        result = await self.s.execute(
            select(ReconcileEvent)
            .order_by(ReconcileEvent.timestamp.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    # --- Commit ---

    async def commit(self) -> None:
        await self.s.commit()
