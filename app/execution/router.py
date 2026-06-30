"""ExecutionRouter — selects the right adapter per asset and mode.

In paper mode, all swaps go through PaperAdapter.
In live mode, all swaps go through JupiterAdapter.

The router is keyed on the execution mode, not per-asset, because the
universe is Solana SPL tokens only — there's only one venue (Jupiter).
"""
from __future__ import annotations

import logging
from typing import Optional

from ..config import ExecutionMode, get_settings
from .base import BalanceResult, ExecutionAdapter, QuoteResult, SwapResult
from .paper import PaperAdapter

logger = logging.getLogger("exec_router")


class ExecutionRouter:
    def __init__(self) -> None:
        self.s = get_settings()
        self._adapter: Optional[ExecutionAdapter] = None

    def _get_adapter(self) -> ExecutionAdapter:
        if self._adapter is not None:
            return self._adapter
        if self.s.execution_mode == ExecutionMode.LIVE:
            from .jupiter_adapter import JupiterAdapter
            self._adapter = JupiterAdapter()
        else:
            self._adapter = PaperAdapter()
        return self._adapter

    async def quote(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
    ) -> QuoteResult:
        return await self._get_adapter().quote(
            input_mint, output_mint, amount_usd, side
        )

    async def swap(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
        client_order_id: str,
        slippage_bps: int = 300,
    ) -> SwapResult:
        return await self._get_adapter().swap(
            input_mint, output_mint, amount_usd, side, client_order_id, slippage_bps
        )

    async def fetch_balances(self) -> BalanceResult:
        return await self._get_adapter().fetch_balances()

    async def fetch_position(self, mint: str) -> Optional[float]:
        return await self._get_adapter().fetch_position(mint)

    async def aclose(self) -> None:
        if self._adapter is not None:
            await self._adapter.aclose()
            self._adapter = None
