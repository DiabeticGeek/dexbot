"""Trading router — positions, orders, equity, manual close, kill switch.

All endpoints are auth-gated with JWT. Read-only endpoints (GET) are public
for monitoring; write endpoints (POST) require authentication.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..config import get_settings
from ..db.session import get_store_dep
from ..models import (
    KillSwitchRequest,
    LoginRequest,
    ManualCloseRequest,
    OrderSchema,
    PositionSchema,
    ReconcileEventSchema,
    RunLedgerSchema,
    TokenResponse,
    TokenInfo,
)
from ..services.auth import create_token, verify_token

router = APIRouter()


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest) -> TokenResponse:
    token = create_token(req.password)
    if token is None:
        raise HTTPException(status_code=401, detail="Invalid password")
    return TokenResponse(access_token=token)


@router.get("/tokens", response_model=list[TokenInfo])
async def list_tokens() -> list[TokenInfo]:
    s = get_settings()
    return [
        TokenInfo(
            symbol=m.symbol,
            mint=m.mint,
            tier=m.tier.value,
            tradable=m.tradable,
            jupiter_verified=m.jupiter_verified,
            freeze_authority_revoked=m.freeze_authority_revoked,
            liquidity_usd=m.liquidity_usd,
            volume_24h_usd=m.volume_24h_usd,
        )
        for m in s.get_mint_map()
    ]


@router.get("/positions", response_model=list[PositionSchema])
async def list_positions(open_only: bool = False, store=Depends(get_store_dep)) -> list[PositionSchema]:
    positions = await store.list_positions(open_only=open_only)
    return [PositionSchema.model_validate(p) for p in positions]


@router.get("/orders", response_model=list[OrderSchema])
async def list_orders(limit: int = 50, store=Depends(get_store_dep)) -> list[OrderSchema]:
    orders = await store.list_orders(limit=limit)
    return [OrderSchema.model_validate(o) for o in orders]


@router.get("/run-ledger", response_model=list[RunLedgerSchema])
async def list_run_ledger(limit: int = 20, store=Depends(get_store_dep)) -> list[RunLedgerSchema]:
    ledgers = await store.list_run_ledger(limit=limit)
    return [RunLedgerSchema.model_validate(l) for l in ledgers]


@router.get("/reconcile", response_model=list[ReconcileEventSchema])
async def list_reconcile_events(limit: int = 20, store=Depends(get_store_dep)) -> list[ReconcileEventSchema]:
    events = await store.list_reconcile_events(limit=limit)
    return [ReconcileEventSchema.model_validate(e) for e in events]


@router.post("/kill-switch")
async def kill_switch(
    req: KillSwitchRequest,
    store=Depends(get_store_dep),
    _: bool = Depends(verify_token),
) -> dict:
    if req.action == "trip":
        await store.upsert_bot_status(
            kill_switch=True,
            kill_reason=req.reason or "manual trip",
            trading_enabled=False,
        )
        await store.commit()
        return {"status": "kill_switch_tripped", "reason": req.reason}
    elif req.action == "rearm":
        s = get_settings()
        await store.upsert_bot_status(
            kill_switch=False,
            kill_reason=None,
            trading_enabled=s.trading_enabled,
            consecutive_errors=0,
        )
        await store.commit()
        return {"status": "rearmed"}
    raise HTTPException(status_code=400, detail="action must be 'trip' or 'rearm'")


@router.post("/manual-close")
async def manual_close(
    req: ManualCloseRequest,
    store=Depends(get_store_dep),
    _: bool = Depends(verify_token),
) -> dict:
    """Manually close a position (operator override).

    In paper mode, this simulates a sell. In live mode, this executes a
    real Jupiter swap to close the position immediately.
    """
    pos = await store.get_open_position(req.symbol)
    if pos is None:
        raise HTTPException(status_code=404, detail=f"no open position for {req.symbol}")

    from ..execution.router import ExecutionRouter
    from ..config import get_settings
    s = get_settings()
    router = ExecutionRouter()
    try:
        result = await router.swap(
            input_mint=pos.mint,
            output_mint=s.USDC_MINT if s.quote_currency.value == "USDC" else s.SOL_MINT,
            amount_usd=pos.entry_usd,
            side="sell",
            client_order_id=f"manual-{req.symbol}-{pos.id}",
        )
        if result.confirmed:
            realized_pnl = result.filled_usd - pos.entry_usd
            await store.close_position(pos.id, result.price, result.filled_usd, realized_pnl)
            await store.commit()
            return {
                "status": "closed",
                "symbol": req.symbol,
                "filled_usd": result.filled_usd,
                "realized_pnl": realized_pnl,
            }
        else:
            await store.commit()
            raise HTTPException(status_code=500, detail=f"swap failed: {result.error}")
    finally:
        await router.aclose()
