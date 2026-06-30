"""Discord notifier for trade-lifecycle events and alerts.

Reuses the webhook transport pattern from the screener. Splits into:
- Info channel: daily blotter, fills, status updates
- Alert channel: kill switches, reconciliation drifts, errors
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx

from ..config import get_settings

logger = logging.getLogger("discord")

_GREEN = 0x26A69A
_RED = 0xEF5350
_AMBER = 0xFFB300
_BLUE = 0x2196F3


async def _send_webhook(url: str, payload: dict, timeout: float = 10.0) -> bool:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(url, json=payload)
        return r.status_code in (200, 204)
    except Exception as exc:
        logger.warning("discord webhook failed: %s", exc)
        return False


async def send_fill(
    symbol: str,
    side: str,
    amount_usd: float,
    price: float,
    price_impact: float,
    tx_signature: str,
    mode: str,
) -> None:
    s = get_settings()
    if not s.discord_webhook_url:
        return
    color = _GREEN if side == "buy" else _RED
    emoji = "🟢 ENTRY" if side == "buy" else "🔴 EXIT"
    embed = {
        "title": f"{emoji} {symbol} — {side.upper()}",
        "color": color,
        "fields": [
            {"name": "Amount", "value": f"${amount_usd:.2f}", "inline": True},
            {"name": "Price", "value": f"${price:.6f}", "inline": True},
            {"name": "Price Impact", "value": f"{price_impact:.2f}%", "inline": True},
            {"name": "Mode", "value": mode.upper(), "inline": True},
            {"name": "Tx", "value": f"`{tx_signature[:20]}...`" if len(tx_signature) > 20 else f"`{tx_signature}`", "inline": False},
        ],
        "footer": {"text": f"Kijun-Sen SolanaBot · {side}"},
    }
    await _send_webhook(s.discord_webhook_url, {"embeds": [embed]})


async def send_skip(symbol: str, reason: str, mode: str) -> None:
    s = get_settings()
    if not s.discord_webhook_url:
        return
    embed = {
        "title": f"⏭️ SKIP {symbol}",
        "color": _AMBER,
        "fields": [
            {"name": "Reason", "value": reason, "inline": False},
            {"name": "Mode", "value": mode.upper(), "inline": True},
        ],
        "footer": {"text": "Kijun-Sen SolanaBot · risk gate skip"},
    }
    await _send_webhook(s.discord_webhook_url, {"embeds": [embed]})


async def send_daily_blotter(
    bar_ts: str,
    symbols_evaluated: int,
    orders_placed: int,
    orders_filled: int,
    orders_skipped: int,
    errors: List[str],
    mode: str,
) -> None:
    s = get_settings()
    if not s.discord_webhook_url:
        return
    status_emoji = "✅" if not errors else "⚠️"
    embed = {
        "title": f"{status_emoji} Daily Blotter — {bar_ts}",
        "color": _BLUE if not errors else _AMBER,
        "fields": [
            {"name": "Symbols Evaluated", "value": str(symbols_evaluated), "inline": True},
            {"name": "Orders Placed", "value": str(orders_placed), "inline": True},
            {"name": "Filled", "value": str(orders_filled), "inline": True},
            {"name": "Skipped", "value": str(orders_skipped), "inline": True},
            {"name": "Mode", "value": mode.upper(), "inline": True},
        ],
        "footer": {"text": "Kijun-Sen SolanaBot · daily blotter"},
    }
    if errors:
        embed["fields"].append({
            "name": "Errors",
            "value": "\n".join(errors[:5]),
            "inline": False,
        })
    await _send_webhook(s.discord_webhook_url, {"embeds": [embed]})


async def send_alert(title: str, message: str) -> None:
    """Send a high-priority alert to the alert channel (or info channel as fallback)."""
    s = get_settings()
    url = s.discord_alert_webhook_url or s.discord_webhook_url
    if not url:
        return
    embed = {
        "title": f"🚨 {title}",
        "color": _RED,
        "description": message,
        "footer": {"text": "Kijun-Sen SolanaBot · ALERT"},
    }
    await _send_webhook(url, {"embeds": [embed]})


async def send_kill_switch(reason: str) -> None:
    await send_alert("KILL SWITCH TRIPPED", reason)
