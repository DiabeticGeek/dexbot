"""Health and status endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import get_settings
from ..db.session import get_store_dep

router = APIRouter()


@router.get("/health")
async def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "execution_mode": s.execution_mode.value,
        "quote_currency": s.quote_currency.value,
        "canary_only": s.canary_only,
        "trading_enabled": s.trading_enabled,
        "birdeye_key": bool(s.birdeye_api_key),
        "coingecko_key": bool(s.coingecko_demo_key),
        "discord_configured": bool(s.discord_webhook_url),
        "timeframe": s.timeframe,
        "kijun_len": s.kijun_len,
        "med_len": s.med_len,
        "max_positions": s.effective_max_positions,
    }


@router.get("/status")
async def bot_status(store=Depends(get_store_dep)) -> dict:
    status = await store.get_bot_status()
    if status is None:
        return {
            "status": "not_initialized",
            "execution_mode": get_settings().execution_mode.value,
            "trading_enabled": False,
            "kill_switch": False,
        }
    return {
        "status": "halted" if status.kill_switch else "active" if status.trading_enabled else "idle",
        "execution_mode": status.execution_mode,
        "trading_enabled": status.trading_enabled,
        "kill_switch": status.kill_switch,
        "kill_reason": status.kill_reason,
        "equity_usd": status.equity_usd,
        "drawdown_pct": status.drawdown_pct,
        "daily_pnl_pct": status.daily_pnl_pct,
        "open_positions": status.open_positions,
        "consecutive_errors": status.consecutive_errors,
        "last_trade_ts": status.last_trade_ts,
        "last_reconcile_ts": status.last_reconcile_ts,
        "last_bar_ts": status.last_bar_ts,
    }
