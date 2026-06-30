"""JupiterAdapter — live Solana SPL spot execution via Jupiter aggregator.

Flow:
1. GET /quote on Jupiter Quote API → route, amounts, price impact
2. POST /swap on Jupiter Quote API → unsigned serialized transaction
3. Deserialize with solders, sign with wallet keypair
4. Get priority fee estimate from Helius
5. Submit to Solana RPC (sendTransaction)
6. Poll getSignatureStatuses until confirmed or timeout

Requires:
- Funded Solana hot wallet (SOLANA_WALLET_KEYPAIR in .env)
- Paid RPC (Helius) for reliable transaction landing
"""
from __future__ import annotations

import asyncio
import base58
import logging
import struct
import time
from base64 import b64decode
from typing import Optional

from ..config import QuoteCurrency, get_settings
from ..data.http import RateLimitedClient
from .base import BalanceResult, ExecutionAdapter, QuoteResult, SwapResult

logger = logging.getLogger("jupiter_adapter")

_BIRDEYE_BASE = "https://public-api.birdeye.so"

_KNOWN_DECIMALS: dict[str, int] = {
    "So11111111111111111111111111111111111111112": 9,   # SOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": 6,  # USDC
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": 5,  # BONK
    "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm": 6,  # WIF
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": 6,  # JUP
    "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R": 6,  # RAY
    "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr": 6,  # POPCAT
}


class JupiterAdapter(ExecutionAdapter):
    def __init__(self) -> None:
        self.s = get_settings()
        if not self.s.solana_wallet_keypair:
            raise RuntimeError(
                "SOLANA_WALLET_KEYPAIR is required for live execution. "
                "Use EXECUTION_MODE=paper for paper trading."
            )

        from solders.keypair import Keypair

        try:
            kp_str = self.s.solana_wallet_keypair.strip()
            if kp_str.startswith("["):
                import json
                raw = json.loads(kp_str)
                self._keypair = Keypair.from_bytes(bytes(raw))
            else:
                self._keypair = Keypair.from_base58_string(kp_str)
            self._pubkey = str(self._keypair.pubkey())
            logger.info("JupiterAdapter initialized — wallet=%s", self._pubkey)
        except Exception as exc:
            raise RuntimeError(f"Failed to load SOLANA_WALLET_KEYPAIR: {exc}")

        self._jupiter = RateLimitedClient(
            self.s.jupiter_quote_url,
            min_interval_ms=500,
            timeout=self.s.request_timeout,
        )

        self._rpc_url = self.s.solana_rpc_url
        if self.s.helius_api_key and "helius" not in self._rpc_url:
            self._rpc_url = f"https://mainnet.helius-rpc.com/?api-key={self.s.helius_api_key}"
        self._solana_client = None

        birdeye_headers = {"accept": "application/json", "x-chain": "solana"}
        if self.s.birdeye_api_key:
            birdeye_headers["X-API-KEY"] = self.s.birdeye_api_key
        self._birdeye = RateLimitedClient(
            _BIRDEYE_BASE,
            birdeye_headers,
            self.s.birdeye_min_interval_ms,
            self.s.request_timeout,
        )

        self._decimals_cache: dict[str, int] = dict(_KNOWN_DECIMALS)

    def _decimals_for_mint(self, mint: str) -> int:
        return self._decimals_cache.get(mint, 6)

    async def _get_solana_client(self):
        if self._solana_client is None:
            from solana.rpc.async_api import AsyncClient
            self._solana_client = AsyncClient(self._rpc_url)
        return self._solana_client

    async def _fetch_decimals(self, mint: str) -> int:
        if mint in self._decimals_cache:
            return self._decimals_cache[mint]
        try:
            data = await self._birdeye.get_json(
                "/defi/token_overview",
                params={"address": mint},
            )
            decimals = int(data.get("data", {}).get("decimals", 6))
            self._decimals_cache[mint] = decimals
            return decimals
        except Exception:
            self._decimals_cache[mint] = 6
            return 6

    async def _get_priority_fee(self) -> int:
        if not self.s.helius_api_key:
            return 5000
        try:
            client = await self._get_solana_client()
            resp = await client._provider.make_request(
                "getPriorityFeeEstimate",
                {"transactionEncoding": "base64", "options": {"recommended": True}},
            )
            fee = resp.get("result", {}).get("priorityFeeEstimate", 5000)
            return int(float(fee))
        except Exception as exc:
            logger.warning("priority fee estimate failed: %s, using default", exc)
            return 5000

    # --- Quote ---

    async def quote(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
    ) -> QuoteResult:
        if amount_usd < self.s.min_order_usd:
            return QuoteResult(
                input_mint=input_mint, output_mint=output_mint,
                in_amount=0, out_amount=0, price=0.0,
                price_impact_pct=0.0, slippage_bps=0, route_ok=False,
            )

        try:
            quote_mint = self.s.USDC_MINT if self.s.quote_currency == QuoteCurrency.USDC else self.s.SOL_MINT

            if side == "buy":
                in_mint = quote_mint
                out_mint = output_mint
                in_decimals = 6 if self.s.quote_currency == QuoteCurrency.USDC else 9
                if self.s.quote_currency == QuoteCurrency.USDC:
                    in_amount = int(amount_usd * (10**in_decimals))
                else:
                    sol_price = await self._fetch_sol_price()
                    if not sol_price or sol_price <= 0:
                        return QuoteResult(
                            input_mint=in_mint, output_mint=out_mint,
                            in_amount=0, out_amount=0, price=0.0,
                            price_impact_pct=0.0, slippage_bps=0, route_ok=False,
                        )
                    in_amount = int((amount_usd / sol_price) * (10**in_decimals))
            else:
                in_mint = input_mint
                out_mint = quote_mint
                in_decimals = await self._fetch_decimals(input_mint)
                token_price = await self._fetch_token_price(input_mint)
                if not token_price or token_price <= 0:
                    return QuoteResult(
                        input_mint=in_mint, output_mint=out_mint,
                        in_amount=0, out_amount=0, price=0.0,
                        price_impact_pct=0.0, slippage_bps=0, route_ok=False,
                    )
                in_amount = int((amount_usd / token_price) * (10**in_decimals))

            params = {
                "inputMint": in_mint,
                "outputMint": out_mint,
                "amount": str(in_amount),
                "slippageBps": "300",
                "swapMode": "ExactIn",
            }
            data = await self._jupiter.get_json("/quote", params=params)
            out_amount = int(data.get("outAmount", 0))
            if out_amount == 0:
                return QuoteResult(
                    input_mint=in_mint, output_mint=out_mint,
                    in_amount=in_amount, out_amount=0, price=0.0,
                    price_impact_pct=0.0, slippage_bps=0, route_ok=False,
                )

            out_decimals = await self._fetch_decimals(out_mint)
            price = (out_amount / 10**out_decimals) / (in_amount / 10**in_decimals) if in_amount > 0 else 0.0
            impact = float(data.get("priceImpactPct", 0.0)) * 100
            slippage = float(data.get("slippageBps", 300))
            return QuoteResult(
                input_mint=in_mint, output_mint=out_mint,
                in_amount=in_amount, out_amount=out_amount,
                price=price, price_impact_pct=impact,
                slippage_bps=slippage, route_ok=True, raw=data,
            )
        except Exception as exc:
            logger.warning("Jupiter quote failed: %s", exc)
            return QuoteResult(
                input_mint=input_mint, output_mint=output_mint,
                in_amount=0, out_amount=0, price=0.0,
                price_impact_pct=0.0, slippage_bps=0, route_ok=False,
            )

    # --- Swap ---

    async def swap(
        self,
        input_mint: str,
        output_mint: str,
        amount_usd: float,
        side: str,
        client_order_id: str,
        slippage_bps: int = 300,
    ) -> SwapResult:
        try:
            q = await self.quote(input_mint, output_mint, amount_usd, side)
            if not q.route_ok:
                return SwapResult(
                    tx_signature="", slot=0, confirmed=False,
                    filled_usd=0.0, price=0.0, price_impact_pct=0.0,
                    slippage_bps=0,
                    error="no route found (possible honeypot or insufficient liquidity)",
                )

            swap_payload = {
                "quoteResponse": q.raw,
                "userPublicKey": self._pubkey,
                "wrapAndUnwrapSol": True,
                "computeUnitPriceMicroLamports": str(await self._get_priority_fee()),
            }
            swap_data = await self._jupiter.post_json("/swap", json=swap_payload)
            tx_base64 = swap_data.get("swapTransaction")
            if not tx_base64:
                return SwapResult(
                    tx_signature="", slot=0, confirmed=False,
                    filled_usd=0.0, price=q.price,
                    price_impact_pct=q.price_impact_pct,
                    slippage_bps=q.slippage_bps,
                    error="Jupiter returned no swap transaction",
                )

            from solders.transaction import VersionedTransaction

            tx_bytes = b64decode(tx_base64)
            unsigned_tx = VersionedTransaction.from_bytes(tx_bytes)
            signed_tx = VersionedTransaction(unsigned_tx.message, [self._keypair])

            client = await self._get_solana_client()
            from solana.rpc.types import TxOpts

            resp = await client.send_raw_transaction(
                bytes(signed_tx),
                opts=TxOpts(skip_preflight=False, preflight_commitment="confirmed"),
            )
            tx_signature = resp.value if hasattr(resp, "value") else str(resp)

            logger.info("swap submitted — sig=%s coid=%s", tx_signature, client_order_id)

            confirmed, slot = await self._confirm_transaction(tx_signature, timeout=60)

            if confirmed:
                if side == "buy":
                    filled_usd = amount_usd
                else:
                    out_decimals = 6 if self.s.quote_currency == QuoteCurrency.USDC else 9
                    filled_usd = q.out_amount / (10**out_decimals)
                    if self.s.quote_currency == QuoteCurrency.SOL:
                        sol_price = await self._fetch_sol_price()
                        if sol_price:
                            filled_usd *= sol_price

                logger.info("swap confirmed — sig=%s slot=%s filled=$%.2f",
                            tx_signature, slot, filled_usd)
                return SwapResult(
                    tx_signature=tx_signature, slot=slot, confirmed=True,
                    filled_usd=filled_usd, price=q.price,
                    price_impact_pct=q.price_impact_pct, slippage_bps=q.slippage_bps,
                )
            else:
                return SwapResult(
                    tx_signature=tx_signature, slot=0, confirmed=False,
                    filled_usd=0.0, price=q.price,
                    price_impact_pct=q.price_impact_pct, slippage_bps=q.slippage_bps,
                    error=f"transaction not confirmed within timeout — sig={tx_signature}",
                )

        except Exception as exc:
            logger.exception("Jupiter swap failed: %s", exc)
            return SwapResult(
                tx_signature="", slot=0, confirmed=False,
                filled_usd=0.0, price=0.0, price_impact_pct=0.0,
                slippage_bps=0, error=str(exc),
            )

    async def _confirm_transaction(
        self, tx_signature: str, timeout: int = 60
    ) -> tuple[bool, int]:
        client = await self._get_solana_client()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                resp = await client.get_signature_statuses([tx_signature])
                status_list = resp.value if hasattr(resp, "value") else resp.get("value", [])
                if status_list and status_list[0] is not None:
                    status = status_list[0]
                    conf = (
                        status.confirmation_status
                        if hasattr(status, "confirmation_status")
                        else status.get("confirmationStatus", "")
                    )
                    if conf in ("confirmed", "finalized"):
                        slot = status.slot if hasattr(status, "slot") else status.get("slot", 0)
                        return True, slot
                    err = status.err if hasattr(status, "err") else status.get("err")
                    if err:
                        logger.error("transaction failed on-chain: %s — err=%s", tx_signature, err)
                        return False, 0
            except Exception as exc:
                logger.warning("confirmation poll error: %s", exc)
            await asyncio.sleep(2)
        return False, 0

    # --- Balance fetching ---

    async def fetch_balances(self) -> BalanceResult:
        try:
            client = await self._get_solana_client()

            sol_resp = await client.get_balance(self._keypair.pubkey())
            sol_lamports = sol_resp.value if hasattr(sol_resp, "value") else sol_resp.get("value", 0)

            usdc_raw = await self._get_token_balance(self.s.USDC_MINT)

            token_balances: dict[str, int] = {}
            resp = await client.get_token_accounts_by_owner(
                self._keypair.pubkey(),
                {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"},
            )
            accounts = resp.value if hasattr(resp, "value") else resp.get("value", [])
            for account in accounts:
                account_data = account.account if hasattr(account, "account") else account.get("account", {})
                data = account_data.data if hasattr(account_data, "data") else account_data.get("data", "")
                if isinstance(data, str):
                    raw = b64decode(data)
                    if len(raw) >= 72:
                        mint = base58.b58encode(raw[0:32]).decode("utf-8")
                        amount = struct.unpack("<Q", raw[64:72])[0]
                        if amount > 0:
                            token_balances[mint] = amount

            if usdc_raw > 0:
                token_balances[self.s.USDC_MINT] = usdc_raw

            return BalanceResult(
                sol_lamports=sol_lamports,
                usdc_raw=usdc_raw,
                token_balances=token_balances,
            )
        except Exception as exc:
            logger.exception("fetch_balances failed: %s", exc)
            return BalanceResult(sol_lamports=0, usdc_raw=0, token_balances={})

    async def _get_token_balance(self, mint: str) -> int:
        try:
            client = await self._get_solana_client()
            resp = await client.get_token_accounts_by_owner(
                self._keypair.pubkey(),
                {"mint": mint},
            )
            accounts = resp.value if hasattr(resp, "value") else resp.get("value", [])
            total = 0
            for account in accounts:
                account_data = account.account if hasattr(account, "account") else account.get("account", {})
                data = account_data.data if hasattr(account_data, "data") else account_data.get("data", "")
                if isinstance(data, str):
                    raw = b64decode(data)
                    if len(raw) >= 72:
                        amount = struct.unpack("<Q", raw[64:72])[0]
                        total += amount
            return total
        except Exception:
            return 0

    async def fetch_position(self, mint: str) -> Optional[float]:
        raw = await self._get_token_balance(mint)
        if raw == 0:
            return None
        decimals = await self._fetch_decimals(mint)
        return raw / (10**decimals)

    # --- Price helpers ---

    async def _fetch_sol_price(self) -> Optional[float]:
        try:
            data = await self._birdeye.get_json(
                "/defi/price", params={"address": self.s.SOL_MINT},
            )
            return float(data.get("data", {}).get("value", 0))
        except Exception:
            return None

    async def _fetch_token_price(self, mint: str) -> Optional[float]:
        try:
            data = await self._birdeye.get_json(
                "/defi/price", params={"address": mint},
            )
            return float(data.get("data", {}).get("value", 0))
        except Exception:
            return None

    # --- Cleanup ---

    async def aclose(self) -> None:
        await self._jupiter.aclose()
        await self._birdeye.aclose()
        if self._solana_client is not None:
            await self._solana_client.close()
            self._solana_client = None
