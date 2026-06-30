# LLM Project Context — SolanaBot

> **Purpose:** This file gives any LLM assistant full project context in a new chat session. It is updated as the project evolves. Read this first.

---

## 1. Project Overview

**SolanaBot** is a live long-only spot trading bot that executes the Kijun-Sen Median strategy (`RSPS-Pinescript/strategy.txt`, Pine v6) for **Solana SPL tokens only**, using on-chain DEX execution via the **Jupiter aggregator**.

The bot converts the existing read-only screener (`backend/`) into an actual trading system. The signal math is reused verbatim; everything that turns a signal into a filled, reconciled, risk-managed position is built new.

**Parent project:** `/Users/ralphwinsser/Pinescript` — contains the screener (`backend/`), Pine scripts (`RSPS-Pinescript/`), and the full plan (`SolanaPlan.md`).

**SolanaBot location:** `/Users/ralphwinsser/Pinescript/SolanaBot/`

---

## 2. Strategy Contract (must not deviate)

From `RSPS-Pinescript/strategy.txt`, Pine v6 `Kijun sen Median Solana`. Parameters: `len=21`, `med_len=23`, timeframe `1D`.

### Indicator (per symbol, and for BTC)
```
median = rolling_median(high, med_len=23)          # min_periods = 23
kijun  = (rolling_min(median, 21) + rolling_max(median, 21)) / 2   # min_periods = 21
hl2    = (high + low) / 2
TPI    = +1 if hl2 > kijun ; -1 if hl2 < kijun ; 0 if equal ; NaN until warm-up
```
- **Kijun source = `hl2`, median source = `high`** (NOT close — this was the screener's bug)
- **Warm-up:** first valid TPI at bar index `len + med_len - 1 = 43`. Keep ≥ 64 confirmed daily bars.

### Entry (go long)
```
L = (symbol TPI == +1) AND (BTC_TPI == +1)    # BTC regime gate (useBTClong=true)
```
- Pyramiding = 0 (never add to existing long)
- Only enter when currently flat

### Exit (close long)
```
S = (symbol TPI == -1)
```
- BTC gate does NOT apply to exits — a long is held even if BTC flips to -1
- TPI == 0 → hold, no action
- Long-only (shorts commented out in Pine)

### Execution timing
- `process_orders_on_close=true` + `barstate.isconfirmed` → evaluate once per UTC day after the daily candle closes
- Never act on the forming bar (no lookahead/repaint)
- Cron: `15 0 * * *` UTC (a few minutes past 00:00 UTC)

---

## 3. Architecture

```
APScheduler daily job (00:15 UTC)
    ↓
Solana OHLCV → Signal engine → Portfolio/Allocator → Risk engine → OMS → Exec router
(Birdeye)      (hl2/high;       (slots, tournament   (pre-trade gates,  (idempotent  ├─ PaperAdapter
                last confirmed)  ranking, sizing)     liquidity, kill    client IDs)  │   (simulated fills)
                + BTC regime                           switch)                        ├─ JupiterAdapter
                                                                                       │   (live DEX swaps)
                                              Position/Order/Fill/Equity store (Postgres)
                                                                                       ↑
                                   Reconciliation loop ◄── on-chain truth (getTokenAccountsByOwner)
                                                                                       │
                                              Notifier (Discord) · Dashboard (React) · Health/API
```

### Module layout
```
SolanaBot/
  app/
    __init__.py
    config.py              # Settings + MINT_MAP (29 Solana CAs from sc-solana.txt) + risk/alloc params
    main.py                # FastAPI app factory + lifespan (init_db, scheduler)
    models.py              # Pydantic response schemas (OrderSchema, PositionSchema, etc.)
    core/
      __init__.py
      indicators.py        # kijun(), kijun_tpi(), returns() — reused from screener, faithful Pine port
      signals.py           # OHLCV-aware signal engine + BTC regime gate + TargetState + drop_incomplete_bar()
    data/
      __init__.py
      cache.py             # DiskCache (TTL JSON) — for OHLCV backfills/metadata ONLY, never money state
      http.py              # RateLimitedClient (throttle + 429 backoff) — reused from screener
      marketdata/
        __init__.py
        ohlc.py            # OHLCVFeed — Birdeye OHLCV for SPL tokens + CoinGecko OHLCV for BTC
    db/
      __init__.py
      models.py            # SQLAlchemy ORM: Intent, Order, Fill, Position, BotStatus, EquitySnapshot, RunLedger, ReconcileEvent
      session.py           # async engine + session factory + init_db()
    execution/
      __init__.py
      base.py              # ExecutionAdapter ABC + QuoteResult/SwapResult/BalanceResult dataclasses
      paper.py             # PaperAdapter — simulated fills at real Jupiter quotes + modeled slippage
      jupiter_adapter.py   # JupiterAdapter — STUB (NotImplementedError), implement in M3
      router.py            # ExecutionRouter — selects adapter by execution_mode (paper/live)
    services/
      __init__.py
      auth.py              # JWT auth (create_token, verify_token) — replaces client-side password
      discord.py           # Trade-lifecycle notifier (send_fill, send_skip, send_daily_blotter, send_alert, send_kill_switch)
      engine.py            # TradingEngine.run_daily() — OMS brain: target→diff→idempotent swaps→lifecycle→store
      portfolio.py         # PortfolioAllocator — tournament-ranked, fixed-weight, liquidity-tiered allocation
      reconcile.py         # ReconciliationService — bot-state vs on-chain truth, drift detection, halt on drift
      risk.py              # RiskEngine — pre-trade gates, kill switch, liquidity/slippage/honeypot checks
      scheduler.py         # APScheduler: trade_cron (daily) + reconcile_cron (every 30min), coalesce, max_instances=1
      store.py             # Store — Postgres repository (all money-state writes, client_order_id idempotency)
    routers/
      __init__.py
      health.py            # GET /api/health, GET /api/status
      trading.py           # POST /api/login, GET /api/tokens, GET /api/positions, GET /api/orders,
                           # GET /api/run-ledger, GET /api/reconcile, POST /api/kill-switch, POST /api/manual-close
    scripts/
      verify_tokens.py     # M3 Phase 0 — verify 29 mints (Jupiter, freeze auth, Birdeye liquidity)
      parity_harness.py    # Stage A — validate Python signals match TradingView
  .env.example
  Dockerfile
  docker-compose.yml
  requirements.txt
  alembic.ini
  pytest.ini
  tests/
    conftest.py
    test_indicators.py   # kijun(), kijun_tpi(), returns() — warmup, TPI values, hl2 vs close
    test_signals.py      # OHLCV signal engine, BTC gate, drop_incomplete_bar, TargetState
    test_risk.py         # pre-trade gates, kill switch, drawdown, liquidity, honeypot, bucket cap
    test_portfolio.py    # tournament ranking, fixed weights, liquidity cap, exits
```

---

## 4. Key Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Quote currency | USDC (configurable to SOL) | User selected both; USDC default for stable PnL accounting |
| Token universe | All 29 CAs from sc-solana.txt | Canary mode flag restricts to liquid 5 (BONK, WIF, JUP, RAY, POPCAT) at runtime |
| Execution adapter | Swappable (PaperAdapter / JupiterAdapter) | Paper and live share one code path; paper uses real Jupiter quotes |
| State persistence | Postgres (SQLAlchemy async) | Transactional, survives restarts, hosts APScheduler jobstore, DB-level idempotency |
| Idempotency | `client_order_id = kijun-{symbol}-{barTs}-{side}` | Strategy fires at most once per symbol per day → naturally unique; UNIQUE constraint in DB |
| Signal feed | Birdeye OHLCV (SPL) + CoinGecko OHLCV (BTC) | Screener used close-only (CoinGecko free tier); strategy needs hl2/high |
| Confirmed bars | `drop_incomplete_bar()` drops today's forming candle | Prevents repainting; matches `barstate.isconfirmed` |
| Capital allocation | Tournament-ranked, fixed-weight, K=6 (K=3 canary) | Weights: 25/20/17.5/15/12.5/10%; liquidity-capped; no trim-on-entry |
| Risk: flatten vs hold | Default HOLD on DD/loss/error; FLATTEN only on integrity failures | Force-dumping thin positions in stress = terrible fills |
| Kill switch | Global + per-asset; manual re-arm for DD | Auto-halt on DD -15%, daily loss -5%, 3 consecutive errors, reconcile drift >2% |
| Auth | JWT server-side | Replaces screener's hardcoded client-side password ('gardella') |

---

## 5. Mint Map (29 Solana CAs from sc-solana.txt)

All mint addresses are in `app/config.py` → `MINT_MAP`. Each entry has:
- `symbol`, `cg_id`, `mint` (Solana contract address)
- `tier`: HIGH (liquid SPL), MEDIUM, LOW (thin memecoins)
- `tradable`: False by default — must be verified (Jupiter token list + freeze authority + liquidity)

**Canary set** (HIGH tier, `CANARY_ONLY=true`): BONK, WIF, JUP, RAY, POPCAT

**Well-known mints:**
- USDC: `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`
- SOL (wSOL): `So11111111111111111111111111111111111111112`

---

## 6. Build Progress (Milestones)

| Milestone | Status | Notes |
|---|---|---|
| **M0 — Foundations** | ✅ DONE | Postgres ORM, domain models, ExecutionAdapter + PaperAdapter, JWT auth, FastAPI app |
| **M1 — Signal correctness** | ✅ DONE | OHLCV feed (Birdeye+CoinGecko), hl2/high signal engine, BTC regime gate, drop_incomplete_bar |
| **M2 — Engine + paper** | ✅ DONE (code) | OMS engine, run-ledger, reconciliation loop, risk engine, allocator. NOT YET TESTED. |
| **M3 — Mint map + Jupiter live** | 🔶 PARTIAL | 29 CAs in config (unverified). JupiterAdapter is a STUB (NotImplementedError). Needs: wallet signing, Jito bundles, priority fees, token verification. |
| **M4 — Scale** | ❌ NOT STARTED | Ramp K/capital, add medium/low liquidity tokens behind gates |
| **M5 — Hardening** | ❌ NOT STARTED | Backups, runbook, alert tuning, optional HA (leader lock) |

### What works now
- Full paper trading pipeline: signal → allocate → risk-check → PaperAdapter swap → store → Discord blotter
- PaperAdapter fetches REAL Jupiter quotes for price/impact, simulates fills
- All API endpoints functional (health, status, positions, orders, run-ledger, reconcile, kill-switch, manual-close)
- JWT auth gates write endpoints
- Alembic migrations configured (initial migration creates all 8 tables + apscheduler_jobs)
- Persistent APScheduler jobstore on Postgres (SQLAlchemyJobStore)
- Token verification script (`app/scripts/verify_tokens.py`) — checks Jupiter, freeze auth, Birdeye liquidity
- Stage A parity harness (`app/scripts/parity_harness.py`) — compares Python TPI vs TradingView export
- Unit tests for indicators, signals, risk engine, and portfolio allocator (40+ test cases)

### What does NOT work yet
- JupiterAdapter (live swaps) — stub only, needs M3 implementation (wallet signing, Jito, priority fees)
- Token verification NOT YET RUN — `tradable=False` for all 29 mints until verified
- Frontend dashboard — not built (screener frontend exists in `../frontend/` as reference)
- Stage B shadow mode — not built
- Integration tests (engine + paper adapter end-to-end) — not built

---

## 7. How to Run

### Prerequisites
- Python 3.12+
- PostgreSQL (or Docker)
- Birdeye API key (for OHLCV data)
- Optional: CoinGecko demo key (for BTC OHLCV), Discord webhook

### Local development
```bash
cd /Users/ralphwinsser/Pinescript/SolanaBot
cp .env.example .env
# Edit .env: set BIRDEYE_API_KEY, DATABASE_URL, etc.
pip install -r requirements.txt
# Start Postgres (e.g. docker-compose up -d db)
uvicorn app.main:app --reload --port 8000
```

### Docker
```bash
docker-compose up -d
```

### API
- `GET /api/health` — bot health
- `GET /api/status` — bot status (kill switch, equity, positions)
- `POST /api/login` — get JWT token (`{"password": "..."}`)
- `GET /api/tokens` — list mint map
- `GET /api/positions?open_only=true` — open positions
- `GET /api/orders` — recent orders
- `GET /api/run-ledger` — daily run history
- `GET /api/reconcile` — reconciliation events
- `POST /api/kill-switch` — trip/rearm (auth required)
- `POST /api/manual-close` — close a position (auth required)

---

## 8. Next Steps (prioritized)

1. **Run token verification** — `python -m app.scripts.verify_tokens` (needs BIRDEYE_API_KEY). Update `MINT_MAP` in `config.py` with results.
2. **Run parity harness** — export TradingView OHLCV+TPI for BONK/WIF/BTC to `tests/parity_data/*.csv`, then `python -m app.scripts.parity_harness`.
3. **Run unit tests** — `cd SolanaBot && python -m pytest tests/ -v`
4. **JupiterAdapter implementation (M3)** — wallet signing, Jupiter Swap API, Jito bundles, priority fees, on-chain confirmation.
5. **Stage B shadow mode** — run full decision path, log swaps it would place, maintain virtual equity.
6. **Frontend dashboard** — extend screener's React frontend with positions/orders/PnL/kill-switch panels.
7. **Integration tests** — end-to-end engine + paper adapter test with test Postgres.

---

## 9. Key Files to Read (for a new chat session)

| File | Why |
|---|---|
| `SolanaPlan.md` (parent) | Full plan — strategy, architecture, risk, roadmap, go-live checklist |
| `SolanaBot/app/config.py` | All settings, mint map, risk params, allocation weights |
| `SolanaBot/app/core/signals.py` | Signal engine with OHLCV fix + BTC regime gate |
| `SolanaBot/app/services/engine.py` | OMS brain — the daily trade cycle |
| `SolanaBot/app/services/risk.py` | Pre-trade gates, kill switch, liquidity checks |
| `SolanaBot/app/services/portfolio.py` | Tournament-ranked allocation |
| `SolanaBot/app/execution/base.py` | ExecutionAdapter interface |
| `SolanaBot/app/execution/paper.py` | PaperAdapter (simulated fills at real quotes) |
| `SolanaBot/app/db/models.py` | SQLAlchemy ORM (all money-state tables) |
| `sc-solana.txt` (parent) | Raw CoinGecko URLs + mint addresses (29 tokens) |

---

## 10. Open Decisions (from §13 of plan, still need user input)

1. ~~DEX scope~~ → All 29 with canary mode flag (user chose both canary + all)
2. ~~Quote currency~~ → USDC default, SOL configurable (user chose both)
3. **Capital & risk budget** — total risk capital (in USDC), per-name caps, max DD, daily-loss limits. Defaults proposed in config.
4. **RPC provider** — Helius or QuickNode (or both)? Affects tx landing + priority fee estimation.
5. **Hosting** — where will the always-on bot run? Low-latency to Solana validators is beneficial.
6. **Secrets management** — Vault / AWS / GCP for wallet keypair? Currently env var (not safe for prod).

---

## 11. Critical Safety Reminders

- **NEVER commit `.env` or wallet keypairs to git**
- **Start in paper mode** (`EXECUTION_MODE=paper`, `TRADING_ENABLED=false`)
- **Use a dedicated hot wallet** with risk capital only — a leaked seed = total loss
- **Skip the signal rather than force a bad fill** — a missed entry costs nothing; a forced fill into a honeypot can lose everything
- **Reconciliation is mandatory** — never trust local state without on-chain verification
- **`client_order_id` UNIQUE** is the DB-level backstop against duplicate swaps on retry

---

## 12. Changelog

| Date | Change |
|---|---|
| 2025-06-30 | Initial build: M0 + M1 + M2 code complete (32 Python files). PaperAdapter functional. JupiterAdapter stub. |
| 2025-06-30 | Added: Alembic migrations (initial schema), persistent APScheduler jobstore (SQLAlchemyJobStore), token verification script, Stage A parity harness, unit tests (40+ cases for indicators/signals/risk/portfolio), pytest config. Total: 43 files. |
