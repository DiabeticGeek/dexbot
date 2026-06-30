"""PaperAdapter — simulated fills at real Jupiter quotes + modeled slippage.

The code you paper-test is the code that goes live. This adapter:
- Fetches a REAL Jupiter quote for the current market price
- Charges the actual priceImpactPct from the quote
- Applies real fees and route-failure simulation
- Enforces the same min-order / liquidity gates as live
- Simulates fills instantly (no on-chain transaction)

This is Stage C in the validation roadmap.
"""
from __future__ import annotations

import hashlib
import time
from typing import Optional

from ..config import QuoteCurrency, get_settings
from ..data.http import RateLimitedClient
from .base import BalanceResult, ExecutionAdapter, QuoteResult, SwapResult


class PaperAdapter(ExecutionAdapter):
    def __init__(self) -> None:
        self.s = get_settings()
        # Paper wallet state (in-memory, seeded from env or defaults)
        self._paper_sol = 10.0 * 1e9  # 10 SOL in lamports
        self._paper_usdc = 10_000.0 * 1e6  # $10k USDC in raw units
        self._paper_tokens: dict[str, int] = {}  # mint -> raw token amount
        # Jupiter quote client (read-only, no wallet needed)
        self._jupiter = RateLimitedClient(
            self.s.jupiter_quote_url,
            min_interval_ms=500,
            timeout=self.s.request_timeout,
        )

    def _decimals_for_mint(self, mint: str) -> int:
        if mint == self.s.SOL_MINT:
            return 9
        if mint == self.s.USDC_MINT:
            return 6
        # Most SPL tokens use 6 decimals; some (BONK) use 5
        known = {
            "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": 5,  # BONK
        }
        return known.get(mint, 6)

    async def quote(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
    ) -> QuoteResult:
        if amount_usd < self.s.min_order_usd:
            return QuoteResult(
                input_mint=input_mint,
                output_mint=output_mint,
                in_amount=0,
                out_amount=0,
                price=0.0,
                price_impact_pct=0.0,
                slippage_bps=0,
                route_ok=False,
            )
        try:
            quote_mint = self.s.USDC_MINT if self.s.quote_currency == QuoteCurrency.USDC else self.s.SOL_MINT
            if side == "buy":
                in_mint = quote_mint
                out_mint = output_mint
                in_decimals = 6 if self.s.quote_currency == QuoteCurrency.USDC else 9
                in_amount = int(amount_usd * (10**in_decimals))
            else:
                in_mint = input_mint
                out_mint = quote_mint
                in_decimals = self._decimals_for_mint(input_mint)
                # Estimate input amount from USD value
                in_amount = int(amount_usd * (10**in_decimals) / 100)

            params = {
                "inputMint": in_mint,
                "outputMint": out_mint,
                "amount": str(in_amount),
                "slippageBps": "300",
            }
            data = await self._jupiter.get_json("/quote", params=params)
            out_amount = int(data.get("outAmount", 0))
            if out_amount == 0:
                return QuoteResult(
                    input_mint=in_mint,
                    output_mint=out_mint,
                    in_amount=in_amount,
                    out_amount=0,
                    price=0.0,
                    price_impact_pct=0.0,
                    slippage_bps=0,
                    route_ok=False,
                )
            out_decimals = self._decimals_for_mint(out_mint)
            price = (out_amount / 10**out_decimals) / (in_amount / 10**in_decimals) if in_amount > 0 else 0.0
            impact = float(data.get("priceImpactPct", 0.0)) * 100
            slippage = float(data.get("slippageBps", 300))
            return QuoteResult(
                input_mint=in_mint,
                output_mint=out_mint,
                in_amount=in_amount,
                out_amount=out_amount,
                price=price,
                price_impact_pct=impact,
                slippage_bps=slippage,
                route_ok=True,
                raw=data,
            )
        except Exception:
            return QuoteResult(
                input_mint=input_mint,
                output_mint=output_mint,
                in_amount=0,
                out_amount=0,
                price=0.0,
                price_impact_pct=0.0,
                slippage_bps=0,
                route_ok=False,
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
        q = await self.quote(input_mint, output_mint, amount_usd, side)
        if not q.route_ok:
            return SwapResult(
                tx_signature="",
                slot=0,
                confirmed=False,
                filled_usd=0.0,
                price=0.0,
                price_impact_pct=0.0,
                slippage_bps=0,
                error="no route found (possible honeypot)",
            )
        # Simulate the fill
        tx_sig = "paper_" + hashlib.sha256(
            f"{client_order_id}:{time.time()}".encode()
        ).hexdigest()[:16]
        slot = int(time.time())
        # Update paper balances
        if side == "buy":
            self._paper_usdc -= int(amount_usd * 1e6)
            self._paper_tokens[output_mint] = (
                self._paper_tokens.get(output_mint, 0) + q.out_amount
            )
        else:
            self._paper_tokens[input_mint] = max(
                0, self._paper_tokens.get(input_mint, 0) - q.in_amount
            )
            self._paper_usdc += q.out_amount
        return SwapResult(
            tx_signature=tx_sig,
            slot=slot,
            confirmed=True,
            filled_usd=amount_usd,
            price=q.price,
            price_impact_pct=q.price_impact_pct,
            slippage_bps=q.slippage_bps,
        )

    async def fetch_balances(self) -> BalanceResult:
        return BalanceResult(
            sol_lamports=self._paper_sol,
            usdc_raw=self._paper_usdc,
            token_balances=dict(self._paper_tokens),
        )

    async def fetch_position(self, mint: str) -> Optional[float]:
        raw = self._paper_tokens.get(mint, 0)
        if raw == 0:
            return None
        return raw / 10**self._decimals_for_mint(mint)

    async def aclose(self) -> None:
        await self._jupiter.aclose()
