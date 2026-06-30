# SolanaBot

A live long-only spot trading bot that executes the Kijun-Sen Median strategy for **Solana SPL tokens** via the **Jupiter DEX aggregator**.

## Quick Start

```bash
# 1. Copy env
cp .env.example .env
# Edit .env — set BIRDEYE_API_KEY, ADMIN_PASSWORD, DISCORD_WEBHOOK_URL

# 2. Start bot + frontend (no database required)
docker-compose up -d
# Frontend: http://localhost:6501  API: http://localhost:6500

# 3. Or run locally
pip install -r requirements.txt
uvicorn app.main:app --reload --port 6500
# In another terminal:
cd frontend && npm install && npx vite --host --port 6501
```

## Modes

- **Paper** (`EXECUTION_MODE=paper`): simulated fills at real Jupiter quotes. No real swaps. Start here.
- **Live** (`EXECUTION_MODE=live`): real on-chain swaps via Jupiter. Requires funded Solana wallet. Not yet implemented (M3).

## Safety

- Start with `TRADING_ENABLED=false` and `EXECUTION_MODE=paper`
- Use a dedicated hot wallet with risk capital only
- Never commit `.env` or wallet keypairs to git
- The bot skips signals that fail risk gates rather than forcing bad fills

## Architecture

See `llmprojectcontext.md` for full project context, architecture, and build status.

## API Endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/health` | No | Bot health |
| GET | `/api/status` | No | Bot status (kill switch, equity, positions) |
| POST | `/api/login` | No | Get JWT token |
| GET | `/api/tokens` | No | List mint map |
| GET | `/api/positions` | No | List positions |
| GET | `/api/orders` | No | List orders |
| GET | `/api/run-ledger` | No | Daily run history |
| GET | `/api/reconcile` | No | Reconciliation events |
| POST | `/api/kill-switch` | Yes | Trip/rearm kill switch |
| POST | `/api/manual-close` | Yes | Manually close a position |

## Strategy

Kijun-Sen Median (Pine v6), `len=21`, `med_len=23`, daily timeframe.
- Entry: `symbol TPI == +1 AND BTC TPI == +1`
- Exit: `symbol TPI == -1` (BTC gate does not apply to exits)
- Long-only, no pyramiding, confirmed-bar-only execution

## Plan

See `../SolanaPlan.md` for the full staged plan with risk management, capital allocation, and go-live checklist.
