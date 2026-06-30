"""OMS engine — the brain that turns signals into risk-managed swaps.

Flow per daily bar:
1. Fetch OHLCV for all symbols (last confirmed bar only)
2. Compute target state {symbol: long|flat} from Kijun-Sen TPI
3. Compute tournament scores for ranking
4. Compute exits (TPI==-1) → sell orders
5. Compute entries (TPI==1) → buy orders via allocator
6. Run pre-trade risk gates on each order
7. Execute via ExecutionRouter (paper or live)
8. Track lifecycle: PENDING → FILLED / FAILED
9. Update positions, equity, run-ledger
10. Idempotent: client_order_id = strategy-symbol-barTs-side
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

import pandas as pd

from ..config import ExecutionMode, QuoteCurrency, get_settings
from ..core.signals import (
    OHLCVBar,
    TargetState,
    compute_target_state,
    drop_incomplete_bar,
    kijun_signal_ohlcv,
)
from ..execution.router import ExecutionRouter
from ..models import RiskCheckResult
from .portfolio import PortfolioAllocator
from .risk import RiskEngine

logger = logging.getLogger("engine")


class TradingEngine:
    def __init__(self) -> None:
        self.s = get_settings()
        self.router = ExecutionRouter()
        self.risk = RiskEngine()
        self.allocator = PortfolioAllocator()

    def _client_order_id(
        self, symbol: str, bar_ts: str, side: str
    ) -> str:
        """Deterministic ID: strategy-symbol-barTs-side.

        The strategy fires at most once per symbol per day, so this is
        naturally unique. Used as a DB-level idempotency backstop.
        """
        return f"kijun-{symbol}-{bar_ts}-{side}"

    def _compute_tournament_scores(
        self,
        symbol_bars: Dict[str, List[OHLCVBar]],
        eligible_symbols: List[str],
    ) -> Dict[str, int]:
        """Pairwise Kijun ratio tournament among eligible longs.

        For each pair (A, B), compute Kijun TPI on ratio price_A / price_B.
        TPI = +1 means A outperforms B (A wins); TPI = -1 means B wins.
        Score = wins - losses.
        """
        from ..core.indicators import kijun_tpi

        symbols = sorted(eligible_symbols)
        records = {s: {"wins": 0, "losses": 0} for s in symbols}

        for i, sym_a in enumerate(symbols):
            for sym_b in symbols[i + 1:]:
                bars_a = symbol_bars.get(sym_a, [])
                bars_b = symbol_bars.get(sym_b, [])
                if not bars_a or not bars_b:
                    continue
                df_a = pd.DataFrame([
                    {"date": b.timestamp, "close": b.close} for b in bars_a
                ]).set_index("date")
                df_b = pd.DataFrame([
                    {"date": b.timestamp, "close": b.close} for b in bars_b
                ]).set_index("date")
                df = df_a.join(df_b, lsuffix="_a", rsuffix="_b", how="inner").dropna()
                if df.empty:
                    continue
                ratio = (df["close_a"] / df["close_b"]) * 1000.0
                tpi_series = kijun_tpi(ratio, ratio, self.s.kijun_len, self.s.med_len)
                latest_tpi = tpi_series.dropna()
                if len(latest_tpi) == 0:
                    continue
                val = float(latest_tpi.iloc[-1])
                if val == 1.0:
                    records[sym_a]["wins"] += 1
                    records[sym_b]["losses"] += 1
                elif val == -1.0:
                    records[sym_b]["wins"] += 1
                    records[sym_a]["losses"] += 1

        return {s: r["wins"] - r["losses"] for s, r in records.items()}

    async def run_daily(self, store: object) -> dict:
        """Execute the full daily trade cycle on the last confirmed bar.

        Returns a summary dict with counts and any errors.
        """
        from ..data.marketdata.ohlc import OHLCVFeed

        s = self.s
        now = datetime.now(timezone.utc)
        bar_ts = now.strftime("%Y-%m-%d")
        errors: List[str] = []
        feed = OHLCVFeed()

        try:
            # Check run-ledger for idempotency
            existing = await store.get_run_ledger(bar_ts)
            if existing and existing.status == "COMPLETED":
                logger.info("bar %s already completed, skipping", bar_ts)
                return {"status": "skipped", "bar_ts": bar_ts}

            ledger = await store.create_run_ledger(bar_ts)

            # 0. Determine quote currency: SOL if SOL Kijun-Sen is long, else USDC
            sol_bars = await feed.fetch_ohlcv(s.SOL_MINT, s.history_bars)
            sol_bars = drop_incomplete_bar(sol_bars)
            if len(sol_bars) >= 44:
                sol_tpi, _ = kijun_signal_ohlcv(sol_bars, s.kijun_len, s.med_len)
                if sol_tpi == 1.0:
                    s.quote_currency = QuoteCurrency.SOL
                    logger.info("SOL TPI=+1 → quote currency = SOL (long on SOL)")
                else:
                    s.quote_currency = QuoteCurrency.USDC
                    logger.info("SOL TPI=%.0f → quote currency = USDC", sol_tpi)
            else:
                s.quote_currency = QuoteCurrency.USDC
                logger.warning("insufficient SOL bars (%d), defaulting to USDC", len(sol_bars))

            # 1. Fetch all symbol OHLCV
            mint_map = s.get_mint_map()
            symbol_bars: Dict[str, List[OHLCVBar]] = {}
            for entry in mint_map:
                bars = await feed.fetch_ohlcv(entry.mint, s.history_bars)
                bars = drop_incomplete_bar(bars)
                if len(bars) >= 44:
                    symbol_bars[entry.symbol] = bars
                else:
                    logger.warning(
                        "%s: insufficient bars (%d), skipping", entry.symbol, len(bars)
                    )

            # 2. Compute target states
            target_states: Dict[str, TargetState] = {}
            for symbol, bars in symbol_bars.items():
                ts = compute_target_state(symbol, bars, s.kijun_len, s.med_len)
                if ts is not None:
                    target_states[symbol] = ts

            # 4. Get current open positions
            open_positions_db = await store.get_all_open_positions()
            open_symbols = [p.symbol for p in open_positions_db]

            # 5. Compute exits (TPI == -1, BTC gate does NOT apply)
            exits = self.allocator.compute_exits(target_states, open_symbols)

            # 6. Execute exits
            orders_placed = 0
            orders_filled = 0
            orders_skipped = 0

            for symbol in exits:
                pos = next((p for p in open_positions_db if p.symbol == symbol), None)
                if pos is None:
                    continue
                coid = self._client_order_id(symbol, bar_ts, "sell")
                existing_intent = await store.get_intent_by_coid(coid)
                if existing_intent:
                    logger.info("exit %s already has intent %s, skipping", symbol, coid)
                    continue

                # Create intent
                await store.create_intent(
                    client_order_id=coid,
                    symbol=symbol,
                    mint=pos.mint,
                    side="sell",
                    target_usd=pos.entry_usd,
                    bar_ts=bar_ts,
                    reason="TPI exit signal",
                )

                # Execute sell
                result = await self.router.swap(
                    input_mint=pos.mint,
                    output_mint=s.s.USDC_MINT if s.quote_currency.value == "USDC" else s.SOL_MINT,
                    amount_usd=pos.entry_usd,
                    side="sell",
                    client_order_id=coid,
                )
                orders_placed += 1

                if result.confirmed:
                    order = await store.create_order(
                        client_order_id=coid,
                        symbol=symbol,
                        mint=pos.mint,
                        side="sell",
                        quote_currency=s.quote_currency.value,
                        target_usd=pos.entry_usd,
                    )
                    await store.update_order(
                        order.id,
                        status="FILLED",
                        tx_signature=result.tx_signature,
                        slot=result.slot,
                        filled_usd=result.filled_usd,
                        price=result.price,
                        price_impact_pct=result.price_impact_pct,
                        slippage_bps=result.slippage_bps,
                    )
                    await store.create_fill(
                        order_id=order.id,
                        tx_signature=result.tx_signature,
                        slot=result.slot,
                        symbol=symbol,
                        side="sell",
                        amount_usd=result.filled_usd,
                        price=result.price,
                        price_impact_pct=result.price_impact_pct,
                    )
                    realized_pnl = result.filled_usd - pos.entry_usd
                    await store.close_position(
                        pos.id, result.price, result.filled_usd, realized_pnl
                    )
                    orders_filled += 1
                    logger.info("EXIT filled: %s, pnl=$%.2f", symbol, realized_pnl)
                else:
                    order = await store.create_order(
                        client_order_id=coid,
                        symbol=symbol,
                        mint=pos.mint,
                        side="sell",
                        quote_currency=s.quote_currency.value,
                        target_usd=pos.entry_usd,
                    )
                    await store.update_order(
                        order.id, status="FAILED", error=result.error
                    )
                    orders_skipped += 1
                    errors.append(f"exit {symbol} failed: {result.error}")

            # 7. Compute entries
            eligible = [
                sym for sym, ts in target_states.items()
                if ts.entry_condition and sym not in open_symbols
            ]
            tournament_scores = self._compute_tournament_scores(symbol_bars, eligible)

            # Fetch liquidity caps
            liquidity_caps: Dict[str, float] = {}
            for entry in mint_map:
                liq_data = await feed.fetch_liquidity(entry.mint)
                if liq_data:
                    liquidity_caps[entry.symbol] = min(
                        s.max_pct_of_pool * liq_data.get("liquidity_usd", 0),
                        s.max_pct_of_volume * liq_data.get("volume_24h_usd", 0)
                        if liq_data.get("volume_24h_usd", 0) > 0
                        else s.max_pct_of_pool * liq_data.get("liquidity_usd", 0),
                    )

            # Get equity
            status = await store.get_bot_status()
            equity_usd = status.equity_usd if status and status.equity_usd else 10_000.0

            allocations = self.allocator.allocate(
                target_states=target_states,
                tournament_scores=tournament_scores,
                equity_usd=equity_usd,
                open_positions=open_symbols,
                liquidity_caps=liquidity_caps,
            )

            # 8. Execute entries with risk gates
            current_memecoin_exposure = sum(
                p.current_usd or p.entry_usd
                for p in open_positions_db
                if s.get_mint_by_symbol(p.symbol)
                and s.get_mint_by_symbol(p.symbol).tier.value in ("low", "medium")
            )

            for alloc in allocations:
                coid = self._client_order_id(alloc.symbol, bar_ts, "buy")
                existing_intent = await store.get_intent_by_coid(coid)
                if existing_intent:
                    continue

                mint_entry = s.get_mint_by_symbol(alloc.symbol)
                if mint_entry is None:
                    continue

                # Get quote for pre-trade checks
                quote = await self.router.quote(
                    input_mint=s.USDC_MINT if s.quote_currency.value == "USDC" else s.SOL_MINT,
                    output_mint=alloc.mint,
                    amount_usd=alloc.target_usd,
                    side="buy",
                )

                # Run pre-trade risk gates
                risk_result = self.risk.check_pre_trade(
                    mint_entry=mint_entry,
                    order_usd=alloc.target_usd,
                    equity_usd=equity_usd,
                    open_positions=len(open_symbols),
                    current_memecoin_exposure_usd=current_memecoin_exposure,
                    quote_result=quote,
                )

                # Create intent (always, even if skipped)
                await store.create_intent(
                    client_order_id=coid,
                    symbol=alloc.symbol,
                    mint=alloc.mint,
                    side="buy",
                    target_usd=alloc.target_usd,
                    bar_ts=bar_ts,
                    reason="entry signal" if risk_result.passed else f"skipped: {risk_result.reason}",
                    risk_checks=risk_result.checks,
                )

                if not risk_result.passed:
                    orders_skipped += 1
                    logger.info("SKIP entry %s: %s", alloc.symbol, risk_result.reason)
                    continue

                # Execute buy
                result = await self.router.swap(
                    input_mint=s.USDC_MINT if s.quote_currency.value == "USDC" else s.SOL_MINT,
                    output_mint=alloc.mint,
                    amount_usd=alloc.target_usd,
                    side="buy",
                    client_order_id=coid,
                )
                orders_placed += 1

                if result.confirmed:
                    order = await store.create_order(
                        client_order_id=coid,
                        symbol=alloc.symbol,
                        mint=alloc.mint,
                        side="buy",
                        quote_currency=s.quote_currency.value,
                        target_usd=alloc.target_usd,
                    )
                    await store.update_order(
                        order.id,
                        status="FILLED",
                        tx_signature=result.tx_signature,
                        slot=result.slot,
                        filled_usd=result.filled_usd,
                        price=result.price,
                        price_impact_pct=result.price_impact_pct,
                        slippage_bps=result.slippage_bps,
                    )
                    await store.create_fill(
                        order_id=order.id,
                        tx_signature=result.tx_signature,
                        slot=result.slot,
                        symbol=alloc.symbol,
                        side="buy",
                        amount_usd=result.filled_usd,
                        price=result.price,
                        price_impact_pct=result.price_impact_pct,
                    )
                    await store.open_position(
                        symbol=alloc.symbol,
                        mint=alloc.mint,
                        entry_price=result.price,
                        entry_usd=result.filled_usd,
                        bar_ts=bar_ts,
                    )
                    orders_filled += 1
                    open_symbols.append(alloc.symbol)
                    current_memecoin_exposure += alloc.target_usd
                    logger.info("ENTRY filled: %s $%.2f", alloc.symbol, result.filled_usd)
                else:
                    order = await store.create_order(
                        client_order_id=coid,
                        symbol=alloc.symbol,
                        mint=alloc.mint,
                        side="buy",
                        quote_currency=s.quote_currency.value,
                        target_usd=alloc.target_usd,
                    )
                    await store.update_order(
                        order.id, status="FAILED", error=result.error
                    )
                    orders_skipped += 1
                    errors.append(f"entry {alloc.symbol} failed: {result.error}")

            # 9. Update bot status
            await store.upsert_bot_status(
                execution_mode=s.execution_mode.value,
                trading_enabled=s.trading_enabled,
                open_positions=len(open_symbols),
                last_trade_ts=now.isoformat(),
                last_bar_ts=bar_ts,
                consecutive_errors=0,
            )

            # 10. Complete run ledger
            status_str = "COMPLETED" if not errors else "COMPLETED_WITH_ERRORS"
            await store.complete_run_ledger(
                ledger.id,
                status_str,
                symbols_evaluated=len(target_states),
                orders_placed=orders_placed,
                orders_filled=orders_filled,
                orders_skipped=orders_skipped,
                errors=errors if errors else None,
            )

            await store.commit()

            return {
                "status": status_str,
                "bar_ts": bar_ts,
                "symbols_evaluated": len(target_states),
                "orders_placed": orders_placed,
                "orders_filled": orders_filled,
                "orders_skipped": orders_skipped,
                "errors": errors,
            }

        except Exception as exc:
            logger.exception("daily run failed")
            errors.append(str(exc))
            try:
                # Update error count
                status = await store.get_bot_status()
                err_count = (status.consecutive_errors + 1) if status else 1
                await store.upsert_bot_status(consecutive_errors=err_count)
                if self.risk.should_halt_on_errors(err_count):
                    await store.upsert_bot_status(
                        kill_switch=True,
                        kill_reason=f"consecutive errors: {err_count}",
                    )
                await store.commit()
            except Exception:
                pass
            return {"status": "failed", "errors": errors}
        finally:
            await feed.aclose()
