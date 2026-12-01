"""Normalized historical OHLCV adapter for TradeSathi.

Yahoo Finance data can be delayed, incomplete, or rate-limited. This adapter
is intended for charting prototypes and paper analysis, not exchange-grade
execution. Check provider terms before redistribution or commercial use.
"""
from __future__ import annotations

import math
import re
from typing import Any

import pandas as pd
import yfinance as yf

EXCHANGE_TIMEZONE = "Asia/Kolkata"
SOURCE = "Yahoo Finance via yfinance"
INTERVALS = {
    "1m": "1m",
    "2m": "2m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "60m": "60m",
    "1h": "60m",
    "90m": "90m",
    "1d": "1d",
    "5d": "5d",
    "1wk": "1wk",
    "1mo": "1mo",
    "3mo": "3mo",
}
PERIODS = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}
_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&._-]{0,24}$")


def normalize_symbol(symbol: str) -> str:
    """Normalize an NSE symbol while rejecting URL/query injection."""
    value = str(symbol).strip().upper()
    if value.endswith(".NS"):
        value = value[:-3]
    if not _SYMBOL_RE.fullmatch(value):
        raise ValueError("Invalid symbol. Use an NSE ticker such as RELIANCE or TCS.")
    return value


def _as_utc_seconds(value: Any) -> int:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        # yfinance normally returns a timezone-aware index. Treat a naive
        # timestamp as exchange-local rather than silently as machine-local.
        ts = ts.tz_localize(EXCHANGE_TIMEZONE)
    return int(ts.tz_convert("UTC").timestamp())


def normalize_history_frame(frame: pd.DataFrame, symbol: str, interval: str) -> list[dict]:
    """Convert a yfinance history frame to sorted, unique chart bars."""
    if frame is None or frame.empty:
        return []

    required = ("Open", "High", "Low", "Close", "Volume")
    missing = [name for name in required if name not in frame.columns]
    if missing:
        raise ValueError(f"Market-data response is missing columns: {', '.join(missing)}")

    bars_by_time: dict[int, dict] = {}
    for index, row in frame.iterrows():
        try:
            time_value = _as_utc_seconds(index)
            open_price = float(row["Open"])
            high_price = float(row["High"])
            low_price = float(row["Low"])
            close_price = float(row["Close"])
            volume_value = float(row["Volume"])
        except (TypeError, ValueError, OverflowError):
            continue

        numbers = (open_price, high_price, low_price, close_price, volume_value)
        if not all(math.isfinite(v) for v in numbers):
            continue
        if volume_value < 0 or high_price < max(open_price, close_price, low_price):
            continue
        if low_price > min(open_price, close_price, high_price):
            continue

        bars_by_time[time_value] = {
            "time": time_value,
            "timestamp": pd.Timestamp(index).isoformat(),
            "open": round(open_price, 6),
            "high": round(high_price, 6),
            "low": round(low_price, 6),
            "close": round(close_price, 6),
            "volume": int(volume_value),
        }

    return [bars_by_time[key] for key in sorted(bars_by_time)]


def fetch_candles(symbol: str, interval: str = "5m", period: str = "1d") -> dict:
    """Fetch normalized OHLCV candles for an NSE ticker.

    yfinance limits the amount of intraday history available. The provider's
    own limits and data freshness apply; failures are returned as clear errors.
    """
    normalized_symbol = normalize_symbol(symbol)
    if interval not in INTERVALS:
        raise ValueError(f"Unsupported interval '{interval}'. Choose from: {', '.join(INTERVALS)}.")
    if period not in PERIODS:
        raise ValueError(f"Unsupported period '{period}'. Choose from: {', '.join(sorted(PERIODS))}.")
    if interval in {"1m", "2m", "5m", "15m", "30m", "60m", "1h", "90m"}:
        intraday_periods = {"1d", "5d", "1mo", "3mo"}
        if period not in intraday_periods:
            raise ValueError(
                "Yahoo Finance intraday history is limited. Choose a range of 1d, 5d, 1mo, or 3mo."
            )
        if interval == "1m" and period not in {"1d", "5d"}:
            raise ValueError("Yahoo Finance 1-minute history is very limited; choose 1d or 5d.")

    try:
        history = yf.Ticker(f"{normalized_symbol}.NS").history(
            period=period,
            interval=INTERVALS[interval],
            auto_adjust=False,
            actions=False,
            prepost=False,
        )
    except Exception as exc:
        raise RuntimeError(f"Market-data provider request failed: {exc}") from exc

    candles = normalize_history_frame(history, normalized_symbol, interval)
    if not candles:
        raise RuntimeError(
            f"No candle data returned for {normalized_symbol} ({interval}, {period}). "
            "Check the symbol, provider availability, and intraday history limits."
        )

    return {
        "symbol": normalized_symbol,
        "exchange": "NSE",
        "interval": interval,
        "period": period,
        "timezone": EXCHANGE_TIMEZONE,
        "source": SOURCE,
        "delayed": True,
        "candles": candles,
    }
