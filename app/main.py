"""FastAPI entrypoint for the Solana DEX trading bot."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db.session import close_store, init_store
from .routers import health, trading
from .services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    logger.info("starting SolanaBot — mode=%s quote=%s canary=%s",
                s.execution_mode.value, s.quote_currency.value, s.canary_only)
    await init_store()
    start_scheduler()
    yield
    stop_scheduler()
    await close_store()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="Kijun-Sen Solana DEX Trading Bot",
        version="0.1.0",
        lifespan=lifespan,
    )
    origins = (
        ["*"]
        if s.cors_origins.strip() == "*"
        else [o.strip() for o in s.cors_origins.split(",") if o.strip()]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(trading.router, prefix="/api")
    return app


app = create_app()
