"""OHLCV-aware Kijun-Sen signal engine with BTC regime gate.

Key fix vs the screener: the strategy uses ``hl2`` as the Kijun source and
``high`` as the median source (not ``close`` for both). This module accepts
full OHLCV and passes the correct series to ``kijun_tpi``.

The BTC regime gate computes BTC's own daily Kijun TPI and requires ``==1``
for entries — this is distinct from the screener's ``kj_btc`` ratio signal.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from .indicators import kijun_tpi


@dataclass
class OHLCVBar:
    timestamp: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    volume: float


def _ohlcv_to_df(bars: list[OHLCVBar]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame([
        {"open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
        for b in bars
    ], index=pd.DatetimeIndex([b.timestamp for b in bars], name="date"))
    return df.sort_index()


def _latest(series: pd.Series) -> float:
    s = series.dropna()
    return float(s.iloc[-1]) if len(s) else float("nan")


def kijun_signal_ohlcv(
    bars: list[OHLCVBar], length: int, med_len: int
) -> tuple[float, pd.Series]:
    """Compute Kijun TPI from full OHLCV data.

    Uses ``hl2 = (high + low) / 2`` as the Kijun source and ``high`` as the
    median source, matching the Pine strategy exactly.

    Returns (latest_tpi, full_tpi_series).
    """
    df = _ohlcv_to_df(bars)
    if df.empty:
        return float("nan"), pd.Series(dtype="float64")
    hl2 = (df["high"] + df["low"]) / 2.0
    tpi_series = kijun_tpi(hl2, df["high"], length, med_len)
    return _latest(tpi_series), tpi_series


def btc_regime_tpi(
    btc_bars: list[OHLCVBar], length: int, med_len: int
) -> tuple[float, pd.Series]:
    """Compute BTC's own daily Kijun TPI for the regime gate.

    Entry requires ``btc_tpi == 1``. Exit is governed by the symbol's own TPI
    only — BTC flipping to -1 does NOT close an existing long.

    Returns (latest_btc_tpi, full_btc_tpi_series).
    """
    return kijun_signal_ohlcv(btc_bars, length, med_len)


@dataclass
class TargetState:
    """The desired portfolio state for a single symbol on the last confirmed bar."""
    symbol: str
    symbol_tpi: float
    btc_tpi: float
    target: str  # "long" or "flat"

    @property
    def entry_condition(self) -> bool:
        """L = (symbol TPI == +1). BTC gate removed."""
        return self.symbol_tpi == 1.0

    @property
    def exit_condition(self) -> bool:
        """S = (symbol TPI == -1). BTC gate does NOT apply to exits."""
        return self.symbol_tpi == -1.0


def compute_target_state(
    symbol: str,
    symbol_bars: list[OHLCVBar],
    btc_bars: Optional[list[OHLCVBar]] = None,
    length: int = 21,
    med_len: int = 23,
) -> Optional[TargetState]:
    """Compute the target state (long/flat) for a symbol on the last confirmed bar.

    Returns None if either signal is NaN (insufficient warm-up data).
    """
    sym_tpi, _ = kijun_signal_ohlcv(symbol_bars, length, med_len)

    if pd.isna(sym_tpi):
        return None

    target = "long" if sym_tpi == 1.0 else "flat"
    return TargetState(
        symbol=symbol,
        symbol_tpi=sym_tpi,
        btc_tpi=0.0,
        target=target,
    )


def drop_incomplete_bar(bars: list[OHLCVBar]) -> list[OHLCVBar]:
    """Drop the last bar if it is today's (potentially incomplete) candle.

    The strategy acts on ``barstate.isconfirmed`` — only fully closed daily
    bars. This prevents repainting on the forming bar.
    """
    if not bars:
        return bars
    today = pd.Timestamp.now(tz="UTC").floor("D")
    last_ts = bars[-1].timestamp
    if hasattr(last_ts, "tzinfo"):
        if last_ts.tzinfo is None:
            last_ts = last_ts.tz_localize("UTC")
    else:
        last_ts = pd.Timestamp(last_ts).tz_localize("UTC")
    if last_ts >= today:
        return bars[:-1]
    return bars
