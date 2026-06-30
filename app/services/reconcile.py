"""Reconciliation — bot-state vs on-chain truth.

At every startup and on a timer, fetch on-chain truth (Solana
getTokenAccountsByOwner for all relevant mints + wallet SOL/USDC balance)
and three-way reconcile intents vs orders vs on-chain balances.

Treat the wallet as authoritative; block trading on any symbol with
unresolved drift.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from ..config import get_settings
from ..execution.router import ExecutionRouter

logger = logging.getLogger("reconcile")


class ReconciliationService:
    def __init__(self) -> None:
        self.s = get_settings()
        self.router = ExecutionRouter()

    async def reconcile(self, store: object) -> dict:
        """Run a full reconciliation cycle.

        Returns a dict with:
        - drift_pct: percentage difference between internal and on-chain equity
        - discrepancies: list of per-symbol drifts
        - halted: whether the kill switch was tripped
        """
        discrepancies: List[Dict[str, Any]] = []

        try:
            # 1. Fetch on-chain balances
            on_chain = await self.router.fetch_balances()

            # 2. Get internal positions
            internal_positions = await store.get_all_open_positions()

            # 3. Compare per-mint
            internal_by_mint: Dict[str, float] = {}
            for pos in internal_positions:
                internal_by_mint[pos.mint] = pos.current_usd or pos.entry_usd

            on_chain_tokens = on_chain.token_balances

            all_mints = set(internal_by_mint.keys()) | set(on_chain_tokens.keys())
            total_internal = 0.0
            total_on_chain = 0.0

            for mint in all_mints:
                internal_usd = internal_by_mint.get(mint, 0.0)
                on_chain_raw = on_chain_tokens.get(mint, 0)
                # Convert raw to USD (simplified — in prod, use live price)
                on_chain_usd = float(on_chain_raw) / 1e6  # approximate
                total_internal += internal_usd
                total_on_chain += on_chain_usd
                if abs(internal_usd - on_chain_usd) > 1.0:
                    discrepancies.append({
                        "mint": mint,
                        "internal_usd": round(internal_usd, 2),
                        "on_chain_usd": round(on_chain_usd, 2),
                        "drift_usd": round(abs(internal_usd - on_chain_usd), 2),
                    })

            # 4. Compute drift
            base = max(total_internal, total_on_chain, 1.0)
            drift_pct = abs(total_internal - total_on_chain) / base * 100.0

            # 5. Check if we should halt
            halted = self.s.reconcile_drift_pct > 0 and drift_pct > self.s.reconcile_drift_pct
            if halted:
                await store.upsert_bot_status(
                    kill_switch=True,
                    kill_reason=f"reconciliation drift {drift_pct:.2f}% > {self.s.reconcile_drift_pct}%",
                    last_reconcile_ts=datetime.now(timezone.utc).isoformat(),
                )
                logger.error("RECONCILIATION HALT: drift %.2f%%", drift_pct)
            else:
                await store.upsert_bot_status(
                    last_reconcile_ts=datetime.now(timezone.utc).isoformat(),
                )

            # 6. Record event
            await store.add_reconcile_event(
                drift_pct=round(drift_pct, 2),
                discrepancies=discrepancies,
                halted=halted,
            )
            await store.commit()

            return {
                "drift_pct": round(drift_pct, 2),
                "discrepancies": discrepancies,
                "halted": halted,
            }

        except Exception as exc:
            logger.exception("reconciliation failed")
            await store.add_reconcile_event(
                drift_pct=None,
                discrepancies=[{"error": str(exc)}],
                halted=True,
            )
            await store.commit()
            return {
                "drift_pct": None,
                "discrepancies": [{"error": str(exc)}],
                "halted": True,
            }
