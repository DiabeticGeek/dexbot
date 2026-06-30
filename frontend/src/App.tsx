import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Lock,
  Loader2,
  LogOut,
  Power,
  PowerOff,
  RefreshCw,
  XCircle,
  Zap,
} from "lucide-react";
import {
  clearToken,
  getBotStatus,
  getHealth,
  getOrders,
  getPositions,
  getRunLedger,
  getTokens,
  getToken,
  login,
  manualClose,
  rearmKillSwitch,
  setToken,
  tripKillSwitch,
} from "./api/client";
import type { BotStatus, Health, Order, Position, RunLedger, TokenInfo } from "./types";
import { timeAgo, fmtUsd, fmtPct, fmtPrice } from "./lib/format";

function LoginScreen({ onLogin }: { onLogin: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState(false);

  const mut = useMutation({
    mutationFn: (pw: string) => login(pw),
    onSuccess: (data) => {
      setToken(data.access_token);
      onLogin();
    },
    onError: () => {
      setError(true);
      setPassword("");
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    mut.mutate(password);
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-ink-900 px-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-sm rounded-2xl border border-ink-400/50 bg-ink-700 p-8 shadow-2xl"
      >
        <div className="mb-6 flex flex-col items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-long/10">
            <Lock className="text-long" size={24} />
          </div>
          <h1 className="text-xl font-bold text-white">SolanaBot</h1>
          <p className="text-sm text-slate-500">Kijun-Sen DEX Trading Bot</p>
        </div>
        <input
          type="password"
          autoFocus
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            setError(false);
          }}
          placeholder="Admin password"
          className={`w-full rounded-lg border bg-ink-900 px-4 py-3 text-sm text-white placeholder-slate-600 outline-none transition ${
            error ? "border-short" : "border-ink-400/50 focus:border-long"
          }`}
        />
        {error && <p className="mt-2 text-xs text-short">Incorrect password</p>}
        <button
          type="submit"
          disabled={mut.isPending}
          className="mt-4 w-full rounded-lg bg-long px-4 py-3 text-sm font-semibold text-ink-900 hover:brightness-110 disabled:opacity-50"
        >
          {mut.isPending ? <Loader2 size={16} className="animate-spin mx-auto" /> : "Login"}
        </button>
      </form>
    </div>
  );
}

function Pill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok ? "bg-long/15 text-long" : "bg-ink-600 text-slate-500"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-long" : "bg-slate-500"}`} />
      {label}
    </span>
  );
}

function StatusCard({ status, health }: { status: BotStatus | undefined; health: Health | undefined }) {
  if (!status) return null;
  const halted = status.kill_switch;
  const statusColor = halted ? "text-short" : status.trading_enabled ? "text-long" : "text-flat";
  const statusText = halted ? "HALTED" : status.trading_enabled ? "ACTIVE" : "IDLE";

  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Status</p>
        <p className={`text-lg font-bold ${statusColor}`}>{statusText}</p>
      </div>
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Mode</p>
        <p className="text-lg font-bold text-white uppercase">{status.execution_mode}</p>
      </div>
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Equity</p>
        <p className="text-lg font-bold text-white">{fmtUsd(status.equity_usd)}</p>
      </div>
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Drawdown</p>
        <p className={`text-lg font-bold ${status.drawdown_pct && status.drawdown_pct > 10 ? "text-short" : "text-white"}`}>
          {fmtPct(status.drawdown_pct)}
        </p>
      </div>
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Open Positions</p>
        <p className="text-lg font-bold text-white">
          {status.open_positions}
          <span className="text-sm text-slate-500"> / {health?.max_positions ?? "?"}</span>
        </p>
      </div>
      <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-3">
        <p className="text-xs text-slate-500">Daily PnL</p>
        <p className={`text-lg font-bold ${
          status.daily_pnl_pct == null ? "text-slate-500" :
          status.daily_pnl_pct >= 0 ? "text-long" : "text-short"
        }`}>
          {fmtPct(status.daily_pnl_pct)}
        </p>
      </div>
    </div>
  );
}

function KillSwitchPanel({ status }: { status: BotStatus | undefined }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [showReason, setShowReason] = useState(false);

  const tripMut = useMutation({
    mutationFn: (r: string) => tripKillSwitch(r || undefined),
    onSuccess: () => qc.invalidateQueries(),
  });
  const rearmMut = useMutation({
    mutationFn: () => rearmKillSwitch(),
    onSuccess: () => qc.invalidateQueries(),
  });

  const halted = status?.kill_switch ?? false;

  return (
    <div className={`rounded-xl border p-4 ${halted ? "border-short/40 bg-short/5" : "border-ink-400/50 bg-ink-700"}`}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          {halted ? <AlertTriangle className="text-short" size={20} /> : <Zap className="text-long" size={20} />}
          <h3 className="font-bold text-white">Kill Switch</h3>
        </div>
        {halted ? (
          <button
            onClick={() => rearmMut.mutate()}
            disabled={rearmMut.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-long px-3 py-2 text-sm font-semibold text-ink-900 hover:brightness-110 disabled:opacity-50"
          >
            {rearmMut.isPending ? <Loader2 size={16} className="animate-spin" /> : <Power size={16} />}
            Rearm
          </button>
        ) : (
          <button
            onClick={() => setShowReason(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-short/80 px-3 py-2 text-sm font-semibold text-white hover:brightness-110"
          >
            <PowerOff size={16} />
            Trip
          </button>
        )}
      </div>
      {halted && status?.kill_reason && (
        <p className="mt-2 text-xs text-short/80">Reason: {status.kill_reason}</p>
      )}
      {showReason && !halted && (
        <div className="mt-3 flex gap-2">
          <input
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (optional)"
            className="flex-1 rounded-lg border border-ink-400/50 bg-ink-900 px-3 py-2 text-sm text-white placeholder-slate-600 outline-none focus:border-short"
          />
          <button
            onClick={() => { tripMut.mutate(reason); setShowReason(false); }}
            disabled={tripMut.isPending}
            className="rounded-lg bg-short px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            Confirm
          </button>
          <button
            onClick={() => setShowReason(false)}
            className="rounded-lg bg-ink-600 px-3 py-2 text-sm text-slate-300"
          >
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

function PositionsTable({ positions }: { positions: Position[] }) {
  const qc = useQueryClient();
  const closeMut = useMutation({
    mutationFn: (symbol: string) => manualClose(symbol),
    onSuccess: () => qc.invalidateQueries(),
  });

  if (positions.length === 0) {
    return <p className="py-8 text-center text-sm text-slate-500">No open positions</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-400/50 text-xs text-slate-400">
            <th className="px-3 py-2 text-left font-medium">Symbol</th>
            <th className="px-3 py-2 text-right font-medium">Entry $</th>
            <th className="px-3 py-2 text-right font-medium">Current $</th>
            <th className="px-3 py-2 text-right font-medium">Unrealized PnL</th>
            <th className="px-3 py-2 text-right font-medium">Opened</th>
            <th className="px-3 py-2 text-right font-medium">Action</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((p) => (
            <tr key={p.id} className="border-b border-ink-600/30">
              <td className="px-3 py-2.5 font-medium text-white">{p.symbol}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtPrice(p.entry_price)}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtPrice(p.current_price)}</td>
              <td className={`px-3 py-2.5 text-right font-medium ${
                p.unrealized_pnl_usd == null ? "text-slate-500" :
                p.unrealized_pnl_usd >= 0 ? "text-long" : "text-short"
              }`}>
                {fmtUsd(p.unrealized_pnl_usd)}
              </td>
              <td className="px-3 py-2.5 text-right text-xs text-slate-500">{timeAgo(p.opened_at)}</td>
              <td className="px-3 py-2.5 text-right">
                {p.status === "open" && (
                  <button
                    onClick={() => closeMut.mutate(p.symbol)}
                    disabled={closeMut.isPending}
                    className="rounded bg-short/20 px-2 py-1 text-xs text-short hover:bg-short/30 disabled:opacity-50"
                  >
                    Close
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OrdersTable({ orders }: { orders: Order[] }) {
  if (orders.length === 0) {
    return <p className="py-8 text-center text-sm text-slate-500">No orders yet</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-400/50 text-xs text-slate-400">
            <th className="px-3 py-2 text-left font-medium">Time</th>
            <th className="px-3 py-2 text-left font-medium">Symbol</th>
            <th className="px-3 py-2 text-left font-medium">Side</th>
            <th className="px-3 py-2 text-right font-medium">Target $</th>
            <th className="px-3 py-2 text-right font-medium">Filled $</th>
            <th className="px-3 py-2 text-right font-medium">Price</th>
            <th className="px-3 py-2 text-right font-medium">Impact</th>
            <th className="px-3 py-2 text-left font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
            <tr key={o.id} className="border-b border-ink-600/30">
              <td className="px-3 py-2.5 text-xs text-slate-500">{timeAgo(o.created_at)}</td>
              <td className="px-3 py-2.5 font-medium text-white">{o.symbol}</td>
              <td className={`px-3 py-2.5 ${o.side === "buy" ? "text-long" : "text-short"}`}>
                {o.side.toUpperCase()}
              </td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtUsd(o.target_usd)}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtUsd(o.filled_usd)}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtPrice(o.price)}</td>
              <td className="px-3 py-2.5 text-right text-slate-400">
                {o.price_impact_pct != null ? `${o.price_impact_pct.toFixed(2)}%` : "—"}
              </td>
              <td className="px-3 py-2.5">
                <span className={`rounded px-2 py-0.5 text-xs font-medium ${
                  o.status === "FILLED" ? "bg-long/15 text-long" :
                  o.status === "FAILED" ? "bg-short/15 text-short" :
                  o.status === "PENDING" ? "bg-amber/15 text-amber" :
                  "bg-ink-600 text-slate-400"
                }`}>
                  {o.status}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RunLedgerTable({ runs }: { runs: RunLedger[] }) {
  if (runs.length === 0) {
    return <p className="py-8 text-center text-sm text-slate-500">No runs yet</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-400/50 text-xs text-slate-400">
            <th className="px-3 py-2 text-left font-medium">Bar Date</th>
            <th className="px-3 py-2 text-left font-medium">Status</th>
            <th className="px-3 py-2 text-right font-medium">Evaluated</th>
            <th className="px-3 py-2 text-right font-medium">Placed</th>
            <th className="px-3 py-2 text-right font-medium">Filled</th>
            <th className="px-3 py-2 text-right font-medium">Skipped</th>
            <th className="px-3 py-2 text-left font-medium">Errors</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id} className="border-b border-ink-600/30">
              <td className="px-3 py-2.5 text-slate-300">{r.bar_ts}</td>
              <td className="px-3 py-2.5">
                <span className={`rounded px-2 py-0.5 text-xs font-medium ${
                  r.status === "COMPLETED" ? "bg-long/15 text-long" :
                  r.status === "COMPLETED_WITH_ERRORS" ? "bg-amber/15 text-amber" :
                  r.status === "FAILED" ? "bg-short/15 text-short" :
                  "bg-ink-600 text-slate-400"
                }`}>
                  {r.status}
                </span>
              </td>
              <td className="px-3 py-2.5 text-right text-slate-300">{r.symbols_evaluated}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{r.orders_placed}</td>
              <td className="px-3 py-2.5 text-right text-long">{r.orders_filled}</td>
              <td className="px-3 py-2.5 text-right text-amber">{r.orders_skipped}</td>
              <td className="px-3 py-2.5 text-xs text-short">
                {r.errors && r.errors.length > 0 ? r.errors[0] : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TokenList({ tokens }: { tokens: TokenInfo[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-ink-400/50 text-xs text-slate-400">
            <th className="px-3 py-2 text-left font-medium">Symbol</th>
            <th className="px-3 py-2 text-left font-medium">Tier</th>
            <th className="px-3 py-2 text-left font-medium">Tradable</th>
            <th className="px-3 py-2 text-left font-medium">Jupiter</th>
            <th className="px-3 py-2 text-left font-medium">Freeze Revoked</th>
            <th className="px-3 py-2 text-right font-medium">Liquidity</th>
            <th className="px-3 py-2 text-right font-medium">Volume 24h</th>
            <th className="px-3 py-2 text-left font-medium">Mint</th>
          </tr>
        </thead>
        <tbody>
          {tokens.map((t) => (
            <tr key={t.mint} className="border-b border-ink-600/30">
              <td className="px-3 py-2.5 font-medium text-white">{t.symbol}</td>
              <td className="px-3 py-2.5">
                <span className={`rounded px-2 py-0.5 text-xs ${
                  t.tier === "high" ? "bg-long/15 text-long" :
                  t.tier === "medium" ? "bg-amber/15 text-amber" :
                  "bg-short/15 text-short"
                }`}>
                  {t.tier}
                </span>
              </td>
              <td className="px-3 py-2.5">{t.tradable ? "✅" : "❌"}</td>
              <td className="px-3 py-2.5">{t.jupiter_verified ? "✅" : "❌"}</td>
              <td className="px-3 py-2.5">{t.freeze_authority_revoked ? "✅" : "❌"}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtUsd(t.liquidity_usd)}</td>
              <td className="px-3 py-2.5 text-right text-slate-300">{fmtUsd(t.volume_24h_usd)}</td>
              <td className="px-3 py-2.5 text-xs text-slate-500 font-mono">
                {t.mint.slice(0, 8)}…{t.mint.slice(-4)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(() => !!getToken());
  const [tab, setTab] = useState<"positions" | "orders" | "runs" | "tokens">("positions");
  const [toast, setToast] = useState<{ ok: boolean; msg: string } | null>(null);

  const health = useQuery({ queryKey: ["health"], queryFn: getHealth, enabled: authed });
  const status = useQuery({ queryKey: ["status"], queryFn: getBotStatus, enabled: authed });
  const positions = useQuery({ queryKey: ["positions"], queryFn: () => getPositions(true), enabled: authed });
  const orders = useQuery({ queryKey: ["orders"], queryFn: () => getOrders(50), enabled: authed });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => getRunLedger(20), enabled: authed });
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: getTokens, enabled: authed });

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  if (!authed) {
    return <LoginScreen onLogin={() => setAuthed(true)} />;
  }

  const halted = status.data?.kill_switch ?? false;

  return (
    <div className="mx-auto max-w-[1400px] px-4 py-6">
      {/* Header */}
      <header className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Activity className="text-long" size={24} /> SolanaBot
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Kijun-Sen DEX Trading · {health.data?.execution_mode?.toUpperCase() ?? "—"} ·{" "}
            {health.data?.quote_currency ?? "—"} ·{" "}
            {health.data?.canary_only ? "Canary" : "Full universe"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {health.data && (
            <div className="mr-1 hidden gap-2 sm:flex">
              <Pill ok={health.data.birdeye_key} label="Birdeye" />
              <Pill ok={health.data.discord_configured} label="Discord" />
              <Pill ok={health.data.trading_enabled} label="Trading" />
            </div>
          )}
          <button
            onClick={() => { clearToken(); setAuthed(false); }}
            className="inline-flex items-center gap-2 rounded-lg bg-ink-600 px-3 py-2 text-sm font-medium text-slate-200 hover:bg-ink-500"
          >
            <LogOut size={16} /> Logout
          </button>
        </div>
      </header>

      {/* Kill switch banner */}
      {halted && (
        <div className="mb-4 flex items-center gap-3 rounded-lg border border-short/30 bg-short/10 px-4 py-3">
          <AlertTriangle className="text-short" size={20} />
          <div>
            <p className="font-bold text-short">KILL SWITCH ACTIVE</p>
            <p className="text-xs text-short/70">{status.data?.kill_reason || "No reason provided"}</p>
          </div>
        </div>
      )}

      {/* Status cards */}
      <div className="mb-4">
        <StatusCard status={status.data} health={health.data} />
      </div>

      {/* Kill switch + last activity */}
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <KillSwitchPanel status={status.data} />
        <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-4">
          <h3 className="mb-2 text-sm font-bold text-white">Last Activity</h3>
          <div className="space-y-1 text-xs text-slate-400">
            <div>Last trade: <span className="text-slate-300">{status.data?.last_trade_ts ? timeAgo(status.data.last_trade_ts) : "—"}</span></div>
            <div>Last bar: <span className="text-slate-300">{status.data?.last_bar_ts ?? "—"}</span></div>
            <div>Last reconcile: <span className="text-slate-300">{status.data?.last_reconcile_ts ? timeAgo(status.data.last_reconcile_ts) : "—"}</span></div>
            <div>Errors: <span className={status.data && status.data.consecutive_errors > 0 ? "text-short" : "text-slate-300"}>{status.data?.consecutive_errors ?? 0}</span></div>
          </div>
        </div>
        <div className="rounded-xl border border-ink-400/50 bg-ink-700 p-4">
          <h3 className="mb-2 text-sm font-bold text-white">Strategy</h3>
          <div className="space-y-1 text-xs text-slate-400">
            <div>Kijun length: <span className="text-slate-300">{health.data?.kijun_len ?? "?"}</span></div>
            <div>Median length: <span className="text-slate-300">{health.data?.med_len ?? "?"}</span></div>
            <div>Max positions: <span className="text-slate-300">{health.data?.max_positions ?? "?"}</span></div>
            <div>Timeframe: <span className="text-slate-300">{health.data?.timeframe ?? "?"}</span></div>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="mb-3 flex gap-1 border-b border-ink-400/50">
        {(["positions", "orders", "runs", "tokens"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium capitalize transition ${
              tab === t
                ? "border-b-2 border-long text-long"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="rounded-xl border border-ink-400/50 bg-ink-700/50">
        {tab === "positions" && (
          positions.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-slate-500">
              <Loader2 className="animate-spin" /> Loading positions…
            </div>
          ) : positions.data ? (
            <PositionsTable positions={positions.data} />
          ) : null
        )}
        {tab === "orders" && (
          orders.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-slate-500">
              <Loader2 className="animate-spin" /> Loading orders…
            </div>
          ) : orders.data ? (
            <OrdersTable orders={orders.data} />
          ) : null
        )}
        {tab === "runs" && (
          runs.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-slate-500">
              <Loader2 className="animate-spin" /> Loading runs…
            </div>
          ) : runs.data ? (
            <RunLedgerTable runs={runs.data} />
          ) : null
        )}
        {tab === "tokens" && (
          tokens.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-slate-500">
              <Loader2 className="animate-spin" /> Loading tokens…
            </div>
          ) : tokens.data ? (
            <TokenList tokens={tokens.data} />
          ) : null
        )}
      </div>

      {/* Toast */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-40 flex items-center gap-2 rounded-lg px-4 py-3 text-sm shadow-2xl ${
            toast.ok ? "bg-long/90 text-ink-900" : "bg-short/90 text-white"
          }`}
        >
          {toast.ok ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
          {toast.msg}
        </div>
      )}
    </div>
  );
}
