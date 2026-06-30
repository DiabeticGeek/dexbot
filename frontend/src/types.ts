export interface Health {
  status: string;
  execution_mode: string;
  quote_currency: string;
  canary_only: boolean;
  trading_enabled: boolean;
  birdeye_key: boolean;
  coingecko_key: boolean;
  discord_configured: boolean;
  timeframe: string;
  kijun_len: number;
  med_len: number;
  max_positions: number;
}

export interface BotStatus {
  status: string;
  execution_mode: string;
  trading_enabled: boolean;
  kill_switch: boolean;
  kill_reason: string | null;
  equity_usd: number | null;
  drawdown_pct: number | null;
  daily_pnl_pct: number | null;
  open_positions: number;
  consecutive_errors: number;
  last_trade_ts: string | null;
  last_reconcile_ts: string | null;
  last_bar_ts: string | null;
}

export interface TokenInfo {
  symbol: string;
  mint: string;
  tier: string;
  tradable: boolean;
  jupiter_verified: boolean;
  freeze_authority_revoked: boolean;
  liquidity_usd: number | null;
  volume_24h_usd: number | null;
}

export interface Position {
  id: number;
  symbol: string;
  mint: string;
  side: string;
  entry_price: number;
  entry_usd: number;
  current_price: number | null;
  current_usd: number | null;
  unrealized_pnl_usd: number | null;
  realized_pnl_usd: number;
  status: string;
  opened_at: string;
  closed_at: string | null;
  bar_ts: string | null;
}

export interface Order {
  id: number;
  client_order_id: string;
  symbol: string;
  mint: string;
  side: string;
  quote_currency: string;
  target_usd: number;
  status: string;
  tx_signature: string | null;
  slot: number | null;
  filled_usd: number | null;
  price: number | null;
  price_impact_pct: number | null;
  slippage_bps: number | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface RunLedger {
  id: number;
  bar_ts: string;
  status: string;
  symbols_evaluated: number;
  orders_placed: number;
  orders_filled: number;
  orders_skipped: number;
  errors: string[] | null;
  started_at: string;
  completed_at: string | null;
}

export interface ReconcileEvent {
  id: number;
  timestamp: string;
  drift_pct: number | null;
  discrepancies: Record<string, unknown>[] | null;
  halted: boolean;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}
