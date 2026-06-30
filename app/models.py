"""Pydantic response schemas for the trading API."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, field_validator


class OrderSchema(BaseModel):
    id: int
    client_order_id: str
    symbol: str
    mint: str
    side: str  # "buy" or "sell"
    quote_currency: str
    target_usd: float
    status: str
    tx_signature: Optional[str] = None
    slot: Optional[int] = None
    filled_usd: Optional[float] = None
    price: Optional[float] = None
    price_impact_pct: Optional[float] = None
    slippage_bps: Optional[float] = None
    error: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class PositionSchema(BaseModel):
    id: int
    symbol: str
    mint: str
    side: str
    entry_price: float
    entry_usd: float
    current_price: Optional[float] = None
    current_usd: Optional[float] = None
    unrealized_pnl_usd: Optional[float] = None
    realized_pnl_usd: float = 0.0
    status: str  # "open", "closed"
    opened_at: datetime
    closed_at: Optional[datetime] = None
    bar_ts: Optional[str] = None

    class Config:
        from_attributes = True


class FillSchema(BaseModel):
    id: int
    order_id: int
    tx_signature: str
    slot: int
    symbol: str
    side: str
    amount_usd: float
    price: float
    price_impact_pct: Optional[float] = None
    confirmed: bool
    created_at: datetime

    class Config:
        from_attributes = True


class IntentSchema(BaseModel):
    id: int
    client_order_id: str
    symbol: str
    mint: str
    side: str
    target_usd: float
    bar_ts: str
    status: str
    reason: Optional[str] = None
    risk_checks: Optional[Dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True


class BotStatusSchema(BaseModel):
    id: int
    execution_mode: str
    trading_enabled: bool
    kill_switch: bool
    kill_reason: Optional[str] = None
    equity_usd: Optional[float] = None
    high_water_mark: Optional[float] = None
    drawdown_pct: Optional[float] = None
    daily_pnl_pct: Optional[float] = None
    open_positions: int
    last_trade_ts: Optional[str] = None
    last_reconcile_ts: Optional[str] = None
    last_bar_ts: Optional[str] = None
    consecutive_errors: int
    updated_at: datetime

    class Config:
        from_attributes = True


class RiskCheckResult(BaseModel):
    passed: bool
    checks: Dict[str, Dict[str, Any]] = {}
    reason: Optional[str] = None


class EquitySnapshotSchema(BaseModel):
    id: int
    timestamp: datetime
    equity_usd: float
    cash_usd: float
    positions_usd: float
    realized_pnl_usd: float
    unrealized_pnl_usd: float

    class Config:
        from_attributes = True


class RunLedgerSchema(BaseModel):
    id: int
    bar_ts: str
    status: str
    symbols_evaluated: int
    orders_placed: int
    orders_filled: int
    orders_skipped: int
    errors: List[str] = []
    started_at: datetime
    completed_at: Optional[datetime] = None

    class Config:
        from_attributes = True

    @field_validator("errors", mode="before")
    @classmethod
    def parse_errors(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            import json
            return json.loads(v)
        return v


class ReconcileEventSchema(BaseModel):
    id: int
    timestamp: datetime
    drift_pct: Optional[float] = None
    discrepancies: List[Dict[str, Any]] = []
    halted: bool

    class Config:
        from_attributes = True

    @field_validator("discrepancies", mode="before")
    @classmethod
    def parse_discrepancies(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            import json
            return json.loads(v)
        return v


class TokenInfo(BaseModel):
    symbol: str
    mint: str
    tier: str
    tradable: bool
    jupiter_verified: bool = False
    freeze_authority_revoked: bool = False
    liquidity_usd: Optional[float] = None
    volume_24h_usd: Optional[float] = None


class LoginRequest(BaseModel):
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class KillSwitchRequest(BaseModel):
    action: str  # "trip" or "rearm"
    reason: Optional[str] = None


class ManualCloseRequest(BaseModel):
    symbol: str
