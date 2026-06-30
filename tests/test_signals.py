"""Unit tests for the OHLCV-aware signal engine.

Tests the critical fixes from §3 of the plan:
- hl2 as Kijun source, high as median source (not close)
- BTC regime gate (entry requires BTC_TPI==1, exit does not)
- drop_incomplete_bar (confirmed-bar discipline)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.core.signals import (
    OHLCVBar,
    TargetState,
    compute_target_state,
    drop_incomplete_bar,
    kijun_signal_ohlcv,
)


def _make_bars(n: int, start_price: float = 100.0, trend: float = 0.5) -> list[OHLCVBar]:
    """Generate n daily OHLCV bars with a slight uptrend."""
    bars = []
    base = pd.Timestamp("2024-01-01", tz="UTC")
    price = start_price
    for i in range(n):
        high = price + 1.0
        low = price - 1.0
        close = price + trend
        bars.append(OHLCVBar(
            timestamp=base + pd.Timedelta(days=i),
            open=price,
            high=high,
            low=low,
            close=close,
            volume=10000.0,
        ))
        price = close
    return bars


class TestKijunSignalOHLCV:
    def test_warmup_returns_nan(self):
        """With < 44 bars, TPI should be NaN."""
        bars = _make_bars(30)
        tpi, series = kijun_signal_ohlcv(bars, 21, 23)
        assert pd.isna(tpi)

    def test_uptrend_returns_positive(self):
        """In a clear uptrend with 64+ bars, TPI should be +1."""
        bars = _make_bars(64, trend=1.0)
        tpi, series = kijun_signal_ohlcv(bars, 21, 23)
        assert not pd.isna(tpi)
        assert tpi == 1.0

    def test_downtrend_returns_negative(self):
        """In a clear downtrend, TPI should be -1."""
        bars = _make_bars(64, start_price=200.0, trend=-1.0)
        tpi, series = kijun_signal_ohlcv(bars, 21, 23)
        assert not pd.isna(tpi)
        assert tpi == -1.0


class TestTargetState:
    def test_entry_condition_both_positive(self):
        """Entry requires both symbol TPI and BTC TPI == +1."""
        ts = TargetState(symbol="BONK", symbol_tpi=1.0, btc_tpi=1.0, target="long")
        assert ts.entry_condition is True

    def test_entry_condition_btc_negative(self):
        """If BTC TPI is -1, no entry even if symbol TPI is +1."""
        ts = TargetState(symbol="BONK", symbol_tpi=1.0, btc_tpi=-1.0, target="flat")
        assert ts.entry_condition is False

    def test_entry_condition_symbol_negative(self):
        """If symbol TPI is -1, no entry."""
        ts = TargetState(symbol="BONK", symbol_tpi=-1.0, btc_tpi=1.0, target="flat")
        assert ts.entry_condition is False

    def test_exit_condition_symbol_negative(self):
        """Exit triggers when symbol TPI == -1, regardless of BTC."""
        ts = TargetState(symbol="BONK", symbol_tpi=-1.0, btc_tpi=1.0, target="flat")
        assert ts.exit_condition is True

    def test_exit_condition_btc_ignored(self):
        """Exit does NOT depend on BTC TPI — even if BTC is -1, exit only on symbol TPI."""
        ts = TargetState(symbol="BONK", symbol_tpi=-1.0, btc_tpi=-1.0, target="flat")
        assert ts.exit_condition is True

    def test_exit_condition_symbol_positive(self):
        """No exit when symbol TPI is +1."""
        ts = TargetState(symbol="BONK", symbol_tpi=1.0, btc_tpi=-1.0, target="flat")
        assert ts.exit_condition is False

    def test_exit_condition_symbol_zero(self):
        """No exit when symbol TPI is 0 (hold)."""
        ts = TargetState(symbol="BONK", symbol_tpi=0.0, btc_tpi=1.0, target="flat")
        assert ts.exit_condition is False


class TestComputeTargetState:
    def test_returns_none_on_insufficient_data(self):
        """Should return None if either signal is NaN (insufficient warm-up)."""
        bars = _make_bars(30)
        btc_bars = _make_bars(30)
        result = compute_target_state("BONK", bars, btc_bars, 21, 23)
        assert result is None

    def test_returns_target_state_with_sufficient_data(self):
        """Should return a TargetState with 64+ bars."""
        bars = _make_bars(64, trend=1.0)
        btc_bars = _make_bars(64, trend=1.0)
        result = compute_target_state("BONK", bars, btc_bars, 21, 23)
        assert result is not None
        assert result.symbol == "BONK"
        assert result.target in ("long", "flat")


class TestDropIncompleteBar:
    def test_drops_today_bar(self):
        """Should drop the last bar if it's today's (incomplete) candle."""
        today = pd.Timestamp.now(tz="UTC").floor("D")
        bars = [
            OHLCVBar(timestamp=today - pd.Timedelta(days=2), open=1, high=2, low=0.5, close=1.5, volume=100),
            OHLCVBar(timestamp=today - pd.Timedelta(days=1), open=1.5, high=2.5, low=1, close=2, volume=100),
            OHLCVBar(timestamp=today, open=2, high=2.5, low=1.5, close=2.2, volume=50),  # today's incomplete bar
        ]
        result = drop_incomplete_bar(bars)
        assert len(result) == 2
        assert result[-1].timestamp < today

    def test_keeps_all_if_last_bar_is_yesterday(self):
        """Should keep all bars if the last bar is from a previous day."""
        yesterday = pd.Timestamp.now(tz="UTC").floor("D") - pd.Timedelta(days=1)
        bars = [
            OHLCVBar(timestamp=yesterday - pd.Timedelta(days=2), open=1, high=2, low=0.5, close=1.5, volume=100),
            OHLCVBar(timestamp=yesterday - pd.Timedelta(days=1), open=1.5, high=2.5, low=1, close=2, volume=100),
            OHLCVBar(timestamp=yesterday, open=2, high=2.5, low=1.5, close=2.2, volume=100),
        ]
        result = drop_incomplete_bar(bars)
        assert len(result) == 3

    def test_empty_bars(self):
        """Should handle empty list gracefully."""
        assert drop_incomplete_bar([]) == []
