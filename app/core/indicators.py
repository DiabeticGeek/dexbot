"""Kijun-Sen indicator and return helpers, ported from Pine ``WQLib.kijunSen``.

Pine reference::

    med   = ta.median(med_src, med_len)
    kijun = (ta.lowest(med, len) + ta.highest(med, len)) / 2
    tpi   = src > kijun ? 1 : src < kijun ? -1 : 0

Reused verbatim from the screener codebase — the math is already a faithful port.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def returns(close: pd.Series) -> pd.Series:
    """Simple bar-to-bar returns: ``close / close[1] - 1`` (matches Pine)."""
    return close / close.shift(1) - 1.0


def kijun(src: pd.Series, med_src: pd.Series, length: int, med_len: int) -> pd.Series:
    med = med_src.rolling(med_len, min_periods=med_len).median()
    lowest = med.rolling(length, min_periods=length).min()
    highest = med.rolling(length, min_periods=length).max()
    return (lowest + highest) / 2.0


def kijun_tpi(src: pd.Series, med_src: pd.Series, length: int, med_len: int) -> pd.Series:
    """Trend Phase Indicator series: +1 above Kijun, -1 below, 0 equal."""
    kj = kijun(src, med_src, length, med_len)
    tpi = pd.Series(
        np.where(src > kj, 1.0, np.where(src < kj, -1.0, 0.0)),
        index=src.index,
        dtype="float64",
    )
    tpi[kj.isna()] = np.nan
    return tpi
