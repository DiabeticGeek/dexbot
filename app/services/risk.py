"""Risk engine — pre-trade gates, circuit breakers, and kill switch.

Implements the risk management policy from §7 of the plan:
- Position limits (per-asset, bucket, gross exposure)
- Kill switches / circuit breakers (global + per-asset)
- Liquidity & slippage guards (critical for thin memecoins)
- Honeypot / freeze authority checks (SPL-specific)

Overriding rule: SKIP the signal rather than force a bad fill.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from ..config import LiquidityTier, MintEntry, get_settings
from ..models import RiskCheckResult

logger = logging.getLogger("risk")


class RiskEngine:
    def __init__(self) -> None:
        self.s = get_settings()

    def check_kill_switch(
        self,
        trading_enabled: bool,
        kill_switch: bool,
        kill_reason: Optional[str] = None,
    ) -> RiskCheckResult:
        checks: Dict[str, Dict[str, Any]] = {}
        checks["trading_enabled"] = {
            "passed": trading_enabled,
            "value": trading_enabled,
        }
        checks["kill_switch"] = {
            "passed": not kill_switch,
            "value": not kill_switch,
            "reason": kill_reason,
        }
        passed = trading_enabled and not kill_switch
        return RiskCheckResult(
            passed=passed,
            checks=checks,
            reason=kill_reason if not passed else None,
        )

    def check_drawdown(
        self,
        equity_usd: float,
        high_water_mark: Optional[float],
    ) -> RiskCheckResult:
        checks: Dict[str, Dict[str, Any]] = {}
        if high_water_mark is None or high_water_mark <= 0:
            checks["drawdown"] = {"passed": True, "value": 0.0}
            return RiskCheckResult(passed=True, checks=checks)
        dd_pct = (high_water_mark - equity_usd) / high_water_mark * 100.0
        passed = dd_pct < self.s.max_drawdown_pct
        checks["drawdown"] = {"passed": passed, "value": round(dd_pct, 2)}
        return RiskCheckResult(
            passed=passed,
            checks=checks,
            reason=f"max drawdown {dd_pct:.1f}% >= {self.s.max_drawdown_pct}%" if not passed else None,
        )

    def check_daily_loss(
        self,
        daily_pnl_pct: Optional[float],
    ) -> RiskCheckResult:
        checks: Dict[str, Dict[str, Any]] = {}
        if daily_pnl_pct is None:
            checks["daily_loss"] = {"passed": True, "value": None}
            return RiskCheckResult(passed=True, checks=checks)
        passed = daily_pnl_pct > -self.s.daily_loss_pct
        checks["daily_loss"] = {"passed": passed, "value": round(daily_pnl_pct, 2)}
        return RiskCheckResult(
            passed=passed,
            checks=checks,
            reason=f"daily loss {daily_pnl_pct:.1f}% >= -{self.s.daily_loss_pct}%" if not passed else None,
        )

    def check_stale_data(
        self,
        last_bar_ts: Optional[str],
    ) -> RiskCheckResult:
        checks: Dict[str, Dict[str, Any]] = {}
        if last_bar_ts is None:
            checks["stale_data"] = {"passed": False, "value": None}
            return RiskCheckResult(
                passed=False, checks=checks, reason="no bar data available"
            )
        try:
            bar_dt = datetime.fromisoformat(last_bar_ts.replace("Z", "+00:00"))
        except Exception:
            bar_dt = datetime.strptime(last_bar_ts, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - bar_dt).total_seconds() / 3600.0
        passed = age_hours <= self.s.stale_data_hours
        checks["stale_data"] = {"passed": passed, "value": round(age_hours, 1)}
        return RiskCheckResult(
            passed=passed,
            checks=checks,
            reason=f"data stale {age_hours:.1f}h > {self.s.stale_data_hours}h" if not passed else None,
        )

    def check_pre_trade(
        self,
        mint_entry: MintEntry,
        order_usd: float,
        equity_usd: float,
        open_positions: int,
        current_memecoin_exposure_usd: float,
        quote_result: Optional[Any] = None,
    ) -> RiskCheckResult:
        """Full pre-trade gate suite for a single order.

        Checks (each violation => SKIP, never silently truncate):
        1. Token tradability (verified mint, freeze authority revoked)
        2. Min order USD
        3. Max per-asset size (% of equity + USD cap for memecoins)
        4. Max concurrent positions
        5. Liquidity (min liquidity, max % of pool/volume)
        6. Price impact (from Jupiter quote)
        7. Honeypot (route_ok from quote)
        8. Memecoin bucket cap
        """
        checks: Dict[str, Dict[str, Any]] = {}
        s = self.s

        # 1. Token tradability
        tradable_ok = mint_entry.tradable and mint_entry.freeze_authority_revoked
        checks["tradable"] = {"passed": tradable_ok, "value": mint_entry.tradable}
        if not tradable_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"{mint_entry.symbol} not verified tradable or freeze authority not revoked",
            )

        # 2. Min order
        min_ok = order_usd >= s.min_order_usd
        checks["min_order"] = {"passed": min_ok, "value": order_usd}
        if not min_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"order ${order_usd:.2f} < min ${s.min_order_usd}",
            )

        # 3. Max per-asset
        max_pct_usd = equity_usd * s.max_per_asset_pct / 100.0
        if mint_entry.tier == LiquidityTier.LOW:
            max_asset_usd = min(max_pct_usd, s.memecoin_max_notional_usd)
        else:
            max_asset_usd = max_pct_usd
        asset_ok = order_usd <= max_asset_usd
        checks["max_per_asset"] = {"passed": asset_ok, "value": order_usd, "cap": max_asset_usd}
        if not asset_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"order ${order_usd:.2f} > per-asset cap ${max_asset_usd:.2f}",
            )

        # 4. Max concurrent positions
        positions_ok = open_positions < s.effective_max_positions
        checks["max_positions"] = {"passed": positions_ok, "value": open_positions}
        if not positions_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"max positions {s.effective_max_positions} reached",
            )

        # 5. Liquidity
        liq = mint_entry.liquidity_usd or 0
        vol = mint_entry.volume_24h_usd or 0
        liq_ok = liq >= s.min_liquidity_usd
        checks["min_liquidity"] = {"passed": liq_ok, "value": liq}
        if not liq_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"liquidity ${liq:.0f} < min ${s.min_liquidity_usd:.0f}",
            )
        liq_cap = min(
            s.max_pct_of_pool * liq,
            s.max_pct_of_volume * vol if vol > 0 else s.max_pct_of_pool * liq,
        )
        liq_cap_ok = order_usd <= liq_cap
        checks["liquidity_cap"] = {"passed": liq_cap_ok, "value": order_usd, "cap": liq_cap}
        if not liq_cap_ok:
            return RiskCheckResult(
                passed=False, checks=checks,
                reason=f"order ${order_usd:.2f} > liquidity cap ${liq_cap:.2f}",
            )

        # 6. Price impact (from quote)
        if quote_result is not None:
            impact = getattr(quote_result, "price_impact_pct", 0.0)
            impact_ok = impact <= s.max_price_impact_pct
            checks["price_impact"] = {"passed": impact_ok, "value": round(impact, 3)}
            if not impact_ok:
                return RiskCheckResult(
                    passed=False, checks=checks,
                    reason=f"price impact {impact:.2f}% > max {s.max_price_impact_pct}%",
                )
            # 7. Honeypot (route_ok)
            route_ok = getattr(quote_result, "route_ok", False)
            checks["honeypot"] = {"passed": route_ok, "value": route_ok}
            if not route_ok:
                return RiskCheckResult(
                    passed=False, checks=checks,
                    reason="no sell route found (possible honeypot)",
                )

        # 8. Memecoin bucket cap
        if mint_entry.tier in (LiquidityTier.LOW, LiquidityTier.MEDIUM):
            bucket_cap_usd = equity_usd * s.memecoin_bucket_cap_pct / 100.0
            new_bucket = current_memecoin_exposure_usd + order_usd
            bucket_ok = new_bucket <= bucket_cap_usd
            checks["memecoin_bucket"] = {
                "passed": bucket_ok,
                "value": round(new_bucket, 2),
                "cap": round(bucket_cap_usd, 2),
            }
            if not bucket_ok:
                return RiskCheckResult(
                    passed=False, checks=checks,
                    reason=f"memecoin bucket ${new_bucket:.2f} > cap ${bucket_cap_usd:.2f}",
                )

        return RiskCheckResult(passed=True, checks=checks)

    def should_halt_on_errors(self, consecutive_errors: int) -> bool:
        return consecutive_errors >= self.s.max_consecutive_errors

    def should_halt_on_reconcile_drift(self, drift_pct: float) -> bool:
        return drift_pct > self.s.reconcile_drift_pct
