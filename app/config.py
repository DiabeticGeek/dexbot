"""Configuration for the Solana DEX trading bot.

Settings are read from environment variables / a local ``.env`` file. The mint
map is derived from sc-solana.txt and maps each tradable symbol to its Solana
mint address, liquidity tier, and verification status.
"""
from __future__ import annotations

from enum import Enum
from functools import lru_cache
from typing import Optional

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class QuoteCurrency(str, Enum):
    USDC = "USDC"
    SOL = "SOL"


class ExecutionMode(str, Enum):
    PAPER = "paper"
    LIVE = "live"


class LiquidityTier(str, Enum):
    HIGH = "high"       # deep pools, high 24h volume (BONK, WIF, JUP, RAY, POPCAT)
    MEDIUM = "medium"   # moderate liquidity
    LOW = "low"          # thin memecoin pools


class MintEntry(BaseModel):
    symbol: str
    cg_id: str
    mint: str
    name: Optional[str] = None
    tier: LiquidityTier = LiquidityTier.MEDIUM
    tradable: bool = False       # set true after Jupiter + freeze + liquidity verification
    jupiter_verified: bool = False
    freeze_authority_revoked: bool = False
    mint_authority_revoked: bool = False
    liquidity_usd: Optional[float] = None
    volume_24h_usd: Optional[float] = None


# --- Mint map from sc-solana.txt (29 Solana CAs) ---
# Tier assignments are initial estimates; will be updated after verification.
MINT_MAP: list[MintEntry] = [
    MintEntry(symbol="VIRTUAL", cg_id="virtual-protocol", mint="3iQL8BFS2vE7mww4ehAqQHAsbmRNCrPxizWAT2Zfyr9y", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="RAY", cg_id="raydium", mint="4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R", tier=LiquidityTier.HIGH),
    MintEntry(symbol="POPCAT", cg_id="popcat", mint="7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr", tier=LiquidityTier.HIGH),
    MintEntry(symbol="PENGU", cg_id="pudgy-penguins", mint="2zMMhcVQEXDtdE6vsFS7S7D5oUodfJHE8vd1gnBouauv", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="TROLL", cg_id="troll-2", mint="5UUH9RTDiSpq6HKS6bp4NdU9PNJpXRXuiw6ShBTBhgH2", tier=LiquidityTier.LOW),
    MintEntry(symbol="BUTTCOIN", cg_id="buttcoin-5", mint="Cm6fNnMk7NfzStP9CZpsQA2v3jjzbcYGAxdJySmHpump", tier=LiquidityTier.LOW),
    MintEntry(symbol="AURA", cg_id="aura-on-sol", mint="DtR4D9FtVoTX2569gaL837ZgrB6wNjj6tkmnX9Rdk9B2", tier=LiquidityTier.LOW),
    MintEntry(symbol="FARTCOIN", cg_id="fartcoin", mint="9BB6NFEcjBCtnNLFko2FqVQBq8HHM13kCyYcdQbgpump", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="GIGACHAD", cg_id="gigachad-2", mint="63LfDmNb3MQ8mw9MtZ2To9bEA2M71kZUUGq5tiJxcqj9", tier=LiquidityTier.LOW),
    MintEntry(symbol="AAVE", cg_id="aave", mint="AavE1kKKnesPw4MuRJmJ9jZs9QzEE8CPxQ3ViczUDfc1", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="ACT", cg_id="act-i-the-ai-prophecy", mint="GJAFwWjJ3vnTsrQVabjBVK2TYB1YtRCQXRDfDgUnpump", tier=LiquidityTier.LOW),
    MintEntry(symbol="WIF", cg_id="dogwifhat", mint="EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm", tier=LiquidityTier.HIGH),
    MintEntry(symbol="JUP", cg_id="jupiter", mint="JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", tier=LiquidityTier.HIGH),
    MintEntry(symbol="PUMP", cg_id="pump-fun", mint="pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn", tier=LiquidityTier.LOW),
    MintEntry(symbol="CAKE", cg_id="pancakeswap", mint="4qQeZ5LwSz6HuupUu8jCtgXyW1mYQcNbFAW1sWZp89HL", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="TRUMP", cg_id="official-trump", mint="6p6xgHyF7AeE6TZkSmFsko444wqoP15icUSqi2jfGiPN", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="SPX", cg_id="spx6900", mint="j3nkxxxzcnnimjkw9hyb2k4luxgwb6t1ftptqvsv3kfr", tier=LiquidityTier.LOW),
    MintEntry(symbol="BONK", cg_id="bonk", mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", tier=LiquidityTier.HIGH),
    MintEntry(symbol="APE", cg_id="apecoin", mint="C1MHyoTJpRTeS9AQCyspNVu2EWAYCZwmJ1jNkEArFP1f", tier=LiquidityTier.LOW),
    MintEntry(symbol="METEORA", cg_id="meteora", mint="METvsvVRapdj9cFLzq4Tr43xK4tAjQfwX76z3n6mWQL", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="USELESS", cg_id="useless-3", mint="Dz9mQ9NzkBcCsuGPFJ3r1bS4wgqKMHBPiVuniW8Mbonk", tier=LiquidityTier.LOW),
    MintEntry(symbol="WOULD", cg_id="would", mint="J1Wpmugrooj1yMyQKrdZ2vwRXG5rhfx3vTnYE39gpump", tier=LiquidityTier.LOW),
    MintEntry(symbol="COMEDIAN", cg_id="comedian", mint="9PR7nCP9DpcUotnDPVLUBUZKu5WAYkwrCUx9wDnSpump", tier=LiquidityTier.LOW),
    MintEntry(symbol="ORCA", cg_id="orca", mint="orcaEKTdK7LKz57vaAYr9QeNsVEPfiu6QeMU1kektZE", tier=LiquidityTier.HIGH),
    MintEntry(symbol="MOODENG", cg_id="moo-deng", mint="ED5nyyWEzpPPiWimP8vYm7sD7TD3LAt3Q3gRTWHzPJBY", tier=LiquidityTier.LOW),
    MintEntry(symbol="ZEREBRO", cg_id="zerebro", mint="8x5VqbHA8D7NkD52uNuS5nnt3PwA8pLD34ymskeSo2Wn", tier=LiquidityTier.LOW),
    MintEntry(symbol="BOME", cg_id="book-of-meme", mint="ukhh6c7mmyiwcf1b9pnwe25tspkddt3h5pqzgz74j82", tier=LiquidityTier.LOW),
    MintEntry(symbol="RENDER", cg_id="render", mint="rndrizkt3mk1iimdxrdwabcf7zg7ar5t4nud4ekhbof", tier=LiquidityTier.MEDIUM),
    MintEntry(symbol="WLF", cg_id="world-liberty-financial", mint="WLFinEv6ypjkczcS83FZqFpgFZYwQXutRbxGe7oC16g", tier=LiquidityTier.LOW),
]

# Canary set — liquid SPL tokens for initial live testing
CANARY_SET = {"BONK", "WIF", "JUP", "RAY", "POPCAT"}

# Well-known Solana mint addresses
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL_MINT = "So11111111111111111111111111111111111111112"
BTC_CG_ID = "bitcoin"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Execution ---
    execution_mode: ExecutionMode = ExecutionMode.PAPER
    quote_currency: QuoteCurrency = QuoteCurrency.USDC
    canary_only: bool = True          # restrict to CANARY_SET when true
    trading_enabled: bool = False      # global kill switch

    # --- Strategy parameters (match Pine v6 Kijun-Sen Median) ---
    kijun_len: int = 21
    med_len: int = 23
    history_bars: int = 64            # min warm-up = 43; keep 64 for safety
    timeframe: str = "1d"

    # --- Capital allocation (§6) ---
    max_positions: int = 6            # K = 6 slots
    canary_max_positions: int = 3     # K = 3 during canary
    rank_weights: list[float] = [0.25, 0.20, 0.175, 0.15, 0.125, 0.10]

    # --- Risk management (§7) ---
    max_drawdown_pct: float = 15.0    # halt + manual re-arm
    daily_loss_pct: float = 5.0       # no new entries that day
    max_consecutive_errors: int = 3   # halt on failed swaps
    max_price_impact_pct: float = 3.0 # abort if Jupiter quote > this
    min_liquidity_usd: float = 50_000.0
    max_pct_of_pool: float = 0.01     # order <= 1% of liquidity
    max_pct_of_volume: float = 0.01   # order <= 1% of 24h volume
    min_order_usd: float = 25.0
    max_per_asset_pct: float = 25.0   # hard ceiling for rank-1
    memecoin_bucket_cap_pct: float = 35.0
    memecoin_max_notional_usd: float = 1000.0  # thin memecoin hard cap
    stale_data_hours: float = 26.0
    reconcile_drift_pct: float = 2.0

    # --- Solana / Jupiter ---
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    helius_api_key: Optional[str] = None
    jupiter_api_url: str = "https://api.jup.ag"
    jupiter_quote_url: str = "https://quote-api.jup.ag/v6"
    solana_wallet_keypair: Optional[str] = None  # base58 private key — use secret manager in prod

    # --- Storage ---
    data_dir: str = "data"  # JSON file store directory
    database_url: Optional[str] = None  # set this to use Postgres instead of JSON

    # --- API keys (data) ---
    birdeye_api_key: Optional[str] = None
    coingecko_demo_key: Optional[str] = None
    discord_webhook_url: Optional[str] = None
    discord_alert_webhook_url: Optional[str] = None  # high-priority alerts

    # --- Auth ---
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440    # 24h
    admin_password: str = "change-me"

    # --- Scheduling (UTC) ---
    trade_cron: str = "15 0 * * *"    # 00:15 UTC daily
    reconcile_cron: str = "*/30 * * * *"  # every 30 min

    # --- Caching / rate limiting ---
    cache_dir: str = "data/cache"
    ohlcv_cache_ttl: int = 3600
    birdeye_min_interval_ms: int = 400
    coingecko_min_interval_ms: int = 2500

    # --- HTTP / CORS ---
    request_timeout: float = 30.0
    cors_origins: str = "*"

    @property
    def effective_max_positions(self) -> int:
        return self.canary_max_positions if self.canary_only else self.max_positions

    @property
    def effective_rank_weights(self) -> list[float]:
        k = self.effective_max_positions
        return self.rank_weights[:k]

    def get_mint_map(self) -> list[MintEntry]:
        if self.canary_only:
            return [m for m in MINT_MAP if m.symbol in CANARY_SET]
        return MINT_MAP

    def get_mint_by_symbol(self, symbol: str) -> Optional[MintEntry]:
        for m in MINT_MAP:
            if m.symbol == symbol:
                return m
        return None

    def get_mint_by_address(self, mint: str) -> Optional[MintEntry]:
        for m in MINT_MAP:
            if m.mint == mint:
                return m
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
