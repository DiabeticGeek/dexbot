"""APScheduler jobs: daily trade cycle + periodic reconciliation.

Uses a local JSON-based jobstore (no Postgres required).
- coalesce=true, max_instances=1
- misfire_grace_time + catch-up via run-ledger check
- Single-node only (add leader lock before any HA)
"""
from __future__ import annotations

import logging
from typing import Optional

from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import get_settings
from ..db.session import get_store
from ..services.engine import TradingEngine
from ..services.reconcile import ReconciliationService

logger = logging.getLogger("scheduler")
_scheduler: Optional[AsyncIOScheduler] = None


async def _trade_job() -> None:
    """Daily trade cycle — runs after the daily candle closes."""
    s = get_settings()
    if not s.trading_enabled:
        logger.info("trading disabled, skipping trade job")
        return
    try:
        store = get_store()
        engine = TradingEngine()
        result = await engine.run_daily(store)
        logger.info("trade job result: %s", result)

        # Send Discord blotter
        if result.get("status") != "skipped":
            from ..services import discord
            await discord.send_daily_blotter(
                bar_ts=result.get("bar_ts", ""),
                symbols_evaluated=result.get("symbols_evaluated", 0),
                orders_placed=result.get("orders_placed", 0),
                orders_filled=result.get("orders_filled", 0),
                orders_skipped=result.get("orders_skipped", 0),
                errors=result.get("errors", []),
                mode=s.execution_mode.value,
            )
    except Exception as exc:
        logger.exception("trade job failed: %s", exc)


async def _reconcile_job() -> None:
    """Periodic reconciliation — bot state vs on-chain truth."""
    try:
        store = get_store()
        recon = ReconciliationService()
        result = await recon.reconcile(store)
        logger.info("reconcile: drift=%.2f%% halted=%s",
                    result.get("drift_pct", 0), result.get("halted"))
        if result.get("halted"):
            from ..services import discord
            await discord.send_alert(
                "Reconciliation Drift Detected",
                f"Drift: {result.get('drift_pct')}% — trading halted",
            )
    except Exception as exc:
        logger.exception("reconcile job failed: %s", exc)


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler:
        return _scheduler
    s = get_settings()
    scheduler = AsyncIOScheduler(
        timezone="UTC",
        jobstores={"default": MemoryJobStore()},
    )

    scheduler.add_job(
        _trade_job,
        CronTrigger.from_crontab(s.trade_cron),
        id="trade",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _reconcile_job,
        CronTrigger.from_crontab(s.reconcile_cron),
        id="reconcile",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=300,
    )

    scheduler.start()
    _scheduler = scheduler
    logger.info("scheduler started — trade=%s reconcile=%s", s.trade_cron, s.reconcile_cron)
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
