"""Stage A — Backtest-parity harness (signals must match Pine/TradingView).

Validates that the Python signal engine produces the same per-bar TPI values
as the TradingView Pine v6 strategy. This is the critical correctness gate
before any capital is at risk.

Usage:
    1. Export per-bar data from TradingView for a few tokens + BTC:
       - Open the Pine strategy on TradingView
       - Use "Export data" to get OHLCV + indicator values
       - Save as CSV in tests/parity_data/ (see format below)

    2. Run the harness:
       cd SolanaBot
       python -m app.scripts.parity_harness

    3. Check output — all bars must match within float rounding (1e-6).

CSV format (TradingView export):
    time,open,high,low,close,volume,kijunTPI,btcTPI
    2024-01-01,0.123,0.125,0.122,0.124,1000000,1,1
    ...

If kijunTPI/btcTPI columns are missing, the harness will compute them from
the OHLCV and compare against a manually exported indicator series.

Common mismatch culprits:
- Unconfirmed-bar usage (using today's forming candle)
- Daily-session/timezone of the close
- hl2/high vs close (the original screener bug)
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from app.config import get_settings
from app.core.indicators import kijun, kijun_tpi
from app.core.signals import OHLCVBar, kijun_signal_ohlcv

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("parity")

PARITY_DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "tests", "parity_data")
TOLERANCE = 1e-6


@dataclass
class ParityResult:
    symbol: str
    total_bars: int
    matched: int
    mismatched: int
    mismatches: list[dict]
    passed: bool


def load_tv_export(filepath: str) -> pd.DataFrame:
    """Load a TradingView data export CSV."""
    df = pd.read_csv(filepath)
    # Normalize column names (TradingView varies)
    col_map = {}
    for col in df.columns:
        lower = col.lower().strip()
        if lower in ("time", "date", "timestamp"):
            col_map[col] = "date"
        elif lower in ("open", "o"):
            col_map[col] = "open"
        elif lower in ("high", "h"):
            col_map[col] = "high"
        elif lower in ("low", "l"):
            col_map[col] = "low"
        elif lower in ("close", "c"):
            col_map[col] = "close"
        elif lower in ("volume", "v"):
            col_map[col] = "volume"
        elif lower in ("kijuntpi", "tpi", "signal"):
            col_map[col] = "tv_tpi"
        elif lower in ("btctpi", "btc_tpi"):
            col_map[col] = "tv_btc_tpi"
    df = df.rename(columns=col_map)

    # Parse date
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], utc=True).dt.floor("D")
        df = df.set_index("date").sort_index()

    return df


def compute_python_tpi(df: pd.DataFrame, length: int, med_len: int) -> pd.Series:
    """Compute TPI from OHLCV using the Python signal engine."""
    if not all(col in df.columns for col in ["high", "low"]):
        raise ValueError("CSV must have high and low columns for OHLCV parity")

    hl2 = (df["high"] + df["low"]) / 2.0
    tpi = kijun_tpi(hl2, df["high"], length, med_len)
    return tpi


def compare_series(
    symbol: str,
    tv_tpi: pd.Series,
    py_tpi: pd.Series,
) -> ParityResult:
    """Compare TradingView TPI vs Python TPI bar by bar."""
    # Align on common index
    common = tv_tpi.index.intersection(py_tpi.index)
    if len(common) == 0:
        logger.warning("%s: no overlapping dates between TV and Python", symbol)
        return ParityResult(
            symbol=symbol, total_bars=0, matched=0, mismatched=0,
            mismatches=[], passed=False,
        )

    tv = tv_tpi.loc[common]
    py = py_tpi.loc[common]

    mismatches: list[dict] = []
    matched = 0
    mismatched = 0

    for idx in common:
        tv_val = tv.loc[idx]
        py_val = py.loc[idx]

        # Handle NaN — both should be NaN during warm-up
        if pd.isna(tv_val) and pd.isna(py_val):
            matched += 1
            continue
        if pd.isna(tv_val) or pd.isna(py_val):
            mismatched += 1
            mismatches.append({
                "date": str(idx),
                "tv": None if pd.isna(tv_val) else float(tv_val),
                "python": None if pd.isna(py_val) else float(py_val),
                "reason": "NaN mismatch",
            })
            continue

        if abs(float(tv_val) - float(py_val)) > TOLERANCE:
            mismatched += 1
            mismatches.append({
                "date": str(idx),
                "tv": float(tv_val),
                "python": float(py_val),
                "diff": float(tv_val) - float(py_val),
            })
        else:
            matched += 1

    total = matched + mismatched
    passed = mismatched == 0
    return ParityResult(
        symbol=symbol,
        total_bars=total,
        matched=matched,
        mismatched=mismatched,
        mismatches=mismatches[:20],  # cap output
        passed=passed,
    )


def run_parity_check(filepath: str, symbol: str, length: int, med_len: int) -> ParityResult:
    """Run a single parity check for one symbol's TV export."""
    if not os.path.exists(filepath):
        logger.warning("file not found: %s — skipping %s", filepath, symbol)
        return ParityResult(
            symbol=symbol, total_bars=0, matched=0, mismatched=0,
            mismatches=[{"error": f"file not found: {filepath}"}],
            passed=False,
        )

    df = load_tv_export(filepath)
    logger.info("%s: loaded %d bars from %s", symbol, len(df), filepath)

    if "tv_tpi" not in df.columns:
        logger.warning(
            "%s: no tv_tpi column in export — skipping comparison. "
            "Add the kijunTPI indicator to your TradingView chart and re-export.",
            symbol,
        )
        return ParityResult(
            symbol=symbol, total_bars=len(df), matched=0, mismatched=0,
            mismatches=[{"error": "no tv_tpi column in export"}],
            passed=False,
        )

    py_tpi = compute_python_tpi(df, length, med_len)
    tv_tpi = df["tv_tpi"]

    return compare_series(symbol, tv_tpi, py_tpi)


def run_btc_parity(filepath: str, length: int, med_len: int) -> ParityResult:
    """Run parity check for BTC regime signal."""
    return run_parity_check(filepath, "BTC", length, med_len)


def print_result(result: ParityResult) -> None:
    status = "✅ PASS" if result.passed else "❌ FAIL"
    print(f"\n{status} {result.symbol}: {result.matched}/{result.total_bars} bars matched")
    if result.mismatches:
        print(f"  First {min(len(result.mismatches), 10)} mismatches:")
        for m in result.mismatches[:10]:
            if "error" in m:
                print(f"    {m['error']}")
            else:
                print(f"    {m.get('date', '?')}: TV={m.get('tv')}, Py={m.get('python')}, diff={m.get('diff', 'N/A')}")


async def main() -> None:
    s = get_settings()
    data_dir = os.path.abspath(PARITY_DATA_DIR)

    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)
        print(f"Created parity data directory: {data_dir}")
        print("\nTo use the parity harness:")
        print("1. Open the Kijun-Sen Median strategy on TradingView")
        print("2. Add the kijunTPI indicator to the chart")
        print("3. Export data as CSV for each token you want to test")
        print("4. Save CSVs to: tests/parity_data/")
        print("   Expected filenames: bonk.csv, wif.csv, btc.csv, etc.")
        print("5. Re-run: python -m app.scripts.parity_harness")
        return

    # Look for CSV files
    csvs = [f for f in os.listdir(data_dir) if f.endswith(".csv")]
    if not csvs:
        print(f"No CSV files found in {data_dir}")
        print("Export TradingView data first (see instructions above).")
        return

    print(f"Found {len(csvs)} CSV files in {data_dir}")
    print(f"Strategy params: len={s.kijun_len}, med_len={s.med_len}")
    print(f"Tolerance: {TOLERANCE}")

    all_passed = True
    for csv_file in sorted(csvs):
        filepath = os.path.join(data_dir, csv_file)
        symbol = csv_file.replace(".csv", "").upper()
        result = run_parity_check(filepath, symbol, s.kijun_len, s.med_len)
        print_result(result)
        if not result.passed:
            all_passed = False

    print("\n" + "=" * 60)
    if all_passed:
        print("✅ ALL PARITY CHECKS PASSED — signals match TradingView")
    else:
        print("❌ SOME PARITY CHECKS FAILED — review mismatches above")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
