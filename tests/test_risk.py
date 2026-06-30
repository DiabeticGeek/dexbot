"""Unit tests for the risk engine.

Tests the pre-trade gates from §7:
- Token tradability (freeze authority, verified)
- Min order USD
- Max per-asset size (including memecoin USD cap)
- Max concurrent positions
- Liquidity caps
- Price impact abort
- Honeypot detection (route_ok)
- Memecoin bucket cap
- Kill switch and drawdown checks
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pytest

from app.config import LiquidityTier, MintEntry, get_settings
from app.models import RiskCheckResult
from app.services.risk import RiskEngine


@dataclass
class MockQuote:
    route_ok: bool = True
    price_impact_pct: float = 0.5


def _make_mint(
    symbol: str = "BONK",
    tier: LiquidityTier = LiquidityTier.HIGH,
    tradable: bool = True,
    freeze_revoked: bool = True,
    liquidity_usd: float = 500_000.0,
    volume_24h_usd: float = 1_000_000.0,
) -> MintEntry:
    return MintEntry(
        symbol=symbol,
        cg_id=f"test-{symbol}",
        mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
        tier=tier,
        tradable=tradable,
        freeze_authority_revoked=freeze_revoked,
        mint_authority_revoked=True,
        jupiter_verified=True,
        liquidity_usd=liquidity_usd,
        volume_24h_usd=volume_24h_usd,
    )


@pytest.fixture
def risk():
    return RiskEngine()


class TestKillSwitch:
    def test_trading_disabled(self, risk):
        result = risk.check_kill_switch(trading_enabled=False, kill_switch=False)
        assert result.passed is False

    def test_kill_switch_tripped(self, risk):
        result = risk.check_kill_switch(trading_enabled=True, kill_switch=True, kill_reason="test")
        assert result.passed is False
        assert "test" in (result.reason or "")

    def test_all_clear(self, risk):
        result = risk.check_kill_switch(trading_enabled=True, kill_switch=False)
        assert result.passed is True


class TestDrawdown:
    def test_no_hwm(self, risk):
        result = risk.check_drawdown(equity_usd=9000, high_water_mark=None)
        assert result.passed is True

    def test_within_limit(self, risk):
        result = risk.check_drawdown(equity_usd=9500, high_water_mark=10000)
        assert result.passed is True  # 5% DD < 15% limit

    def test_exceeds_limit(self, risk):
        result = risk.check_drawdown(equity_usd=8000, high_water_mark=10000)
        assert result.passed is False  # 20% DD > 15% limit


class TestDailyLoss:
    def test_no_data(self, risk):
        result = risk.check_daily_loss(daily_pnl_pct=None)
        assert result.passed is True

    def test_within_limit(self, risk):
        result = risk.check_daily_loss(daily_pnl_pct=-3.0)
        assert result.passed is True  # -3% > -5% limit

    def test_exceeds_limit(self, risk):
        result = risk.check_daily_loss(daily_pnl_pct=-6.0)
        assert result.passed is False  # -6% < -5% limit


class TestPreTrade:
    def test_all_pass(self, risk):
        mint = _make_mint()
        result = risk.check_pre_trade(
            mint_entry=mint,
            order_usd=500.0,
            equity_usd=10_000.0,
            open_positions=2,
            current_memecoin_exposure_usd=0,
            quote_result=MockQuote(route_ok=True, price_impact_pct=0.5),
        )
        assert result.passed is True

    def test_not_tradable(self, risk):
        mint = _make_mint(tradable=False)
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "not verified tradable" in (result.reason or "")

    def test_freeze_authority_not_revoked(self, risk):
        mint = _make_mint(freeze_revoked=False)
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "freeze authority" in (result.reason or "")

    def test_below_min_order(self, risk):
        mint = _make_mint()
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=10.0, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "min" in (result.reason or "").lower()

    def test_exceeds_per_asset_cap(self, risk):
        mint = _make_mint()
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=3000.0, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "per-asset" in (result.reason or "")

    def test_memecoin_usd_cap(self, risk):
        mint = _make_mint(tier=LiquidityTier.LOW)
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=1500.0, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "per-asset" in (result.reason or "")  # capped at $1000 for LOW tier

    def test_max_positions_reached(self, risk):
        mint = _make_mint()
        s = get_settings()
        max_pos = s.effective_max_positions
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=max_pos, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "max positions" in (result.reason or "")

    def test_insufficient_liquidity(self, risk):
        mint = _make_mint(liquidity_usd=10_000.0)  # below $50k min
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
        )
        assert result.passed is False
        assert "liquidity" in (result.reason or "")

    def test_price_impact_too_high(self, risk):
        mint = _make_mint()
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
            quote_result=MockQuote(route_ok=True, price_impact_pct=5.0),
        )
        assert result.passed is False
        assert "price impact" in (result.reason or "")

    def test_honeypot_no_route(self, risk):
        mint = _make_mint()
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0, current_memecoin_exposure_usd=0,
            quote_result=MockQuote(route_ok=False, price_impact_pct=0.0),
        )
        assert result.passed is False
        assert "honeypot" in (result.reason or "").lower() or "route" in (result.reason or "").lower()

    def test_memecoin_bucket_cap(self, risk):
        mint = _make_mint(tier=LiquidityTier.LOW)
        s = get_settings()
        bucket_cap = s.memecoin_bucket_cap_pct / 100 * 10_000  # 35% of $10k = $3500
        result = risk.check_pre_trade(
            mint_entry=mint, order_usd=500, equity_usd=10_000,
            open_positions=0,
            current_memecoin_exposure_usd=bucket_cap,  # already at cap
        )
        assert result.passed is False
        assert "bucket" in (result.reason or "")
