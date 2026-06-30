"""ExecutionAdapter interface — the common contract for paper and live execution.

Both PaperAdapter and JupiterAdapter implement this interface so that the
code you paper-test is the code that goes live.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


@dataclass
class QuoteResult:
    """A swap quote from the execution venue."""
    input_mint: str
    output_mint: str
    in_amount: int          # raw token units (lamports for SOL, 6 decimals for USDC)
    out_amount: int         # raw token units
    price: float            # output per input (human-readable)
    price_impact_pct: float
    slippage_bps: float
    route_ok: bool          # False if no route found (honeypot check)
    raw: Optional[dict] = None


@dataclass
class SwapResult:
    """Result of a submitted swap."""
    tx_signature: str
    slot: int
    confirmed: bool
    filled_usd: float
    price: float
    price_impact_pct: float
    slippage_bps: float
    error: Optional[str] = None


@dataclass
class BalanceResult:
    """Token balances for the wallet."""
    sol_lamports: int
    usdc_raw: int
    token_balances: dict[str, int]  # mint -> raw token amount


class ExecutionAdapter(ABC):
    """Common interface for all execution adapters."""

    @abstractmethod
    async def quote(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,  # "buy" (quote→token) or "sell" (token→quote)
    ) -> QuoteResult:
        """Get a quote for a swap. Returns route_ok=False if no route."""
        ...

    @abstractmethod
    async def swap(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
        client_order_id: str,
        slippage_bps: int = 300,
    ) -> SwapResult:
        """Execute a swap. Returns the on-chain result."""
        ...

    @abstractmethod
    async def fetch_balances(self) -> BalanceResult:
        """Fetch current wallet balances (SOL, USDC, and all held SPL tokens)."""
        ...

    @abstractmethod
    async def fetch_position(self, mint: str) -> Optional[float]:
        """Fetch the current token balance for a specific mint (in human units)."""
        ...

    @abstractmethod
    async def aclose(self) -> None:
        """Clean up resources."""
        ...
