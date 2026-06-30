"""Token verification script — M3 Phase 0.

Verifies each of the 29 Solana mint addresses against:
1. Jupiter token list (verified flag)
2. Solana RPC — mint authority + freeze authority (must be revoked)
3. Birdeye — liquidity and 24h volume data

Outputs a JSON report and prints a summary. Run with:
    python -m app.scripts.verify_tokens

Usage:
    cd SolanaBot
    python -m app.scripts.verify_tokens
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import asdict, dataclass
from typing import Optional

import httpx

from app.config import MINT_MAP, get_settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("verify_tokens")


@dataclass
class VerificationResult:
    symbol: str
    mint: str
    jupiter_verified: bool
    mint_authority_revoked: bool
    freeze_authority_revoked: bool
    liquidity_usd: Optional[float]
    volume_24h_usd: Optional[float]
    tradable: bool
    errors: list[str]


async def check_jupiter_verified(
    client: httpx.AsyncClient, mint: str
) -> tuple[bool, Optional[dict]]:
    """Check if mint is in Jupiter's verified token list."""
    try:
        resp = await client.get(
            "https://token.jup.ag/all",
            timeout=15.0,
        )
        if resp.status_code != 200:
            return False, None
        tokens = resp.json()
        for token in tokens:
            if token.get("address") == mint:
                return token.get("verified", False), token
        return False, None
    except Exception as exc:
        logger.warning("jupiter check failed for %s: %s", mint, exc)
        return False, None


async def check_mint_authorities(
    client: httpx.AsyncClient, rpc_url: str, mint: str
) -> tuple[bool, bool, Optional[dict]]:
    """Check if mint and freeze authorities are revoked via Solana RPC.

    Returns (mint_authority_revoked, freeze_authority_revoked, raw_account_data).
    """
    try:
        resp = await client.post(
            rpc_url,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getAccountInfo",
                "params": [
                    mint,
                    {"encoding": "jsonParsed"},
                ],
            },
            timeout=15.0,
        )
        data = resp.json()
        account = data.get("result", {}).get("value")
        if account is None:
            return False, False, None
        parsed = account.get("data", {}).get("parsed", {})
        info = parsed.get("info", {})
        mint_auth = info.get("mintAuthority") is None
        freeze_auth = info.get("freezeAuthority") is None
        return mint_auth, freeze_auth, info
    except Exception as exc:
        logger.warning("RPC check failed for %s: %s", mint, exc)
        return False, False, None


async def check_birdeye_liquidity(
    client: httpx.AsyncClient, api_key: Optional[str], mint: str
) -> tuple[Optional[float], Optional[float]]:
    """Fetch liquidity and 24h volume from Birdeye."""
    if not api_key:
        return None, None
    try:
        resp = await client.get(
            "https://public-api.birdeye.so/defi/token_overview",
            params={"address": mint},
            headers={
                "accept": "application/json",
                "x-chain": "solana",
                "X-API-KEY": api_key,
            },
            timeout=15.0,
        )
        if resp.status_code != 200:
            return None, None
        data = resp.json().get("data", {})
        return (
            float(data.get("liquidity", 0)),
            float(data.get("volume24hUSD", 0)),
        )
    except Exception as exc:
        logger.warning("birdeye check failed for %s: %s", mint, exc)
        return None, None


async def verify_one(
    client: httpx.AsyncClient,
    rpc_url: str,
    birdeye_key: Optional[str],
    entry,
) -> VerificationResult:
    mint = entry.mint
    symbol = entry.symbol
    errors: list[str] = []

    # 1. Jupiter verified
    jup_verified, jup_data = await check_jupiter_verified(client, mint)

    # 2. Mint/freeze authority
    mint_revoked, freeze_revoked, _ = await check_mint_authorities(client, rpc_url, mint)
    if not mint_revoked:
        errors.append("mint authority NOT revoked")
    if not freeze_revoked:
        errors.append("freeze authority NOT revoked")

    # 3. Birdeye liquidity
    liq, vol = await check_birdeye_liquidity(client, birdeye_key, mint)

    # Tradable = verified OR (freeze revoked AND mint revoked AND liquidity >= min)
    s = get_settings()
    has_liquidity = liq is not None and liq >= s.min_liquidity_usd
    tradable = freeze_revoked and mint_revoked and has_liquidity

    return VerificationResult(
        symbol=symbol,
        mint=mint,
        jupiter_verified=jup_verified,
        mint_authority_revoked=mint_revoked,
        freeze_authority_revoked=freeze_revoked,
        liquidity_usd=liq,
        volume_24h_usd=vol,
        tradable=tradable,
        errors=errors,
    )


async def main() -> None:
    s = get_settings()
    rpc_url = s.solana_rpc_url
    birdeye_key = s.birdeye_api_key

    logger.info("verifying %d mint addresses...", len(MINT_MAP))
    logger.info("rpc: %s", rpc_url)
    logger.info("birdeye key: %s", "yes" if birdeye_key else "no")

    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *[verify_one(client, rpc_url, birdeye_key, entry) for entry in MINT_MAP]
        )

    # Print summary
    print("\n" + "=" * 100)
    print(f"{'Symbol':<12} {'Jupiter':<8} {'MintAuth':<10} {'FreezeAuth':<12} "
          f"{'Liquidity':<14} {'Volume24h':<14} {'Tradable':<10} Errors")
    print("-" * 100)

    tradable_count = 0
    for r in results:
        liq_str = f"${r.liquidity_usd:,.0f}" if r.liquidity_usd else "N/A"
        vol_str = f"${r.volume_24h_usd:,.0f}" if r.volume_24h_usd else "N/A"
        print(
            f"{r.symbol:<12} {'✅' if r.jupiter_verified else '❌':<8} "
            f"{'✅' if r.mint_authority_revoked else '❌':<10} "
            f"{'✅' if r.freeze_authority_revoked else '❌':<12} "
            f"{liq_str:<14} {vol_str:<14} "
            f"{'✅' if r.tradable else '❌':<10} {', '.join(r.errors)}"
        )
        if r.tradable:
            tradable_count += 1

    print("=" * 100)
    print(f"Tradable: {tradable_count}/{len(results)}")

    # Save JSON report
    report = [asdict(r) for r in results]
    with open("token_verification_report.json", "w") as f:
        json.dump(report, f, indent=2)
    logger.info("report saved to token_verification_report.json")

    # Generate config update snippet
    print("\n--- config.py MINT_MAP updates (paste into config.py) ---\n")
    for r in results:
        tier = "HIGH" if (r.liquidity_usd and r.liquidity_usd >= 1_000_000) else \
               "MEDIUM" if (r.liquidity_usd and r.liquidity_usd >= 100_000) else "LOW"
        print(
            f'    # {r.symbol}: tradable={r.tradable}, liq={r.liquidity_usd}, '
            f'freeze={"revoked" if r.freeze_authority_revoked else "ACTIVE"}'
        )


if __name__ == "__main__":
    asyncio.run(main())
