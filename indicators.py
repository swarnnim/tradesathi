"""Deterministic technical indicators for OHLCV series.

All functions return lists aligned to the input. Values before the required
warm-up period are None. The functions do not fetch market data or place trades.
"""
from __future__ import annotations

from math import isfinite, sqrt
from typing import Sequence

Number = float | int
Series = Sequence[Number]


def _validate_period(period: int) -> None:
    if not isinstance(period, int) or period < 1:
        raise ValueError("period must be a positive integer")


def _validate_values(values: Series) -> list[float]:
    result = [float(value) for value in values]
    if not all(isfinite(value) for value in result):
        raise ValueError("series values must be finite numbers")
    return result


def sma(values: Series, period: int) -> list[float | None]:
    _validate_period(period)
    data = _validate_values(values)
    out: list[float | None] = [None] * len(data)
    running = 0.0
    for i, value in enumerate(data):
        running += value
        if i >= period:
            running -= data[i - period]
        if i >= period - 1:
            out[i] = running / period
    return out


def ema(values: Series, period: int) -> list[float | None]:
    _validate_period(period)
    data = _validate_values(values)
    out: list[float | None] = [None] * len(data)
    if len(data) < period:
        return out

    alpha = 2.0 / (period + 1.0)
    current = sum(data[:period]) / period
    out[period - 1] = current
    for i in range(period, len(data)):
        current = alpha * data[i] + (1.0 - alpha) * current
        out[i] = current
    return out


def rsi(values: Series, period: int = 14) -> list[float | None]:
    """Wilder RSI, seeded with the arithmetic mean of the first period moves."""
    _validate_period(period)
    data = _validate_values(values)
    out: list[float | None] = [None] * len(data)
    if len(data) <= period:
        return out

    gains = [max(data[i] - data[i - 1], 0.0) for i in range(1, len(data))]
    losses = [max(data[i - 1] - data[i], 0.0) for i in range(1, len(data))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    def value(gain: float, loss: float) -> float:
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        rs = gain / loss
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(data)):
        move_index = i - 1
        avg_gain = ((avg_gain * (period - 1)) + gains[move_index]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[move_index]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def macd(values: Series, fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    if fast >= slow:
        raise ValueError("fast period must be less than slow period")
    fast_line = ema(values, fast)
    slow_line = ema(values, slow)
    line: list[float | None] = [
        (f - s) if f is not None and s is not None else None
        for f, s in zip(fast_line, slow_line)
    ]
    valid = [value for value in line if value is not None]
    signal_valid = ema(valid, signal)
    signal_line: list[float | None] = [None] * len(line)
    cursor = 0
    for i, value in enumerate(line):
        if value is not None:
            signal_line[i] = signal_valid[cursor]
            cursor += 1
    histogram = [
        (m - s) if m is not None and s is not None else None
        for m, s in zip(line, signal_line)
    ]
    return {"macd": line, "signal": signal_line, "histogram": histogram}


def bollinger_bands(values: Series, period: int = 20, deviations: float = 2.0) -> dict:
    _validate_period(period)
    if deviations <= 0 or not isfinite(deviations):
        raise ValueError("deviations must be a positive finite number")
    data = _validate_values(values)
    middle = sma(data, period)
    upper: list[float | None] = [None] * len(data)
    lower: list[float | None] = [None] * len(data)
    for i in range(period - 1, len(data)):
        window = data[i - period + 1:i + 1]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        sigma = sqrt(variance)
        upper[i] = mean + deviations * sigma
        lower[i] = mean - deviations * sigma
    return {"upper": upper, "middle": middle, "lower": lower}


def atr(high: Series, low: Series, close: Series, period: int = 14) -> list[float | None]:
    _validate_period(period)
    highs, lows, closes = map(_validate_values, (high, low, close))
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("high, low, and close series must have equal lengths")
    if any(h < l for h, l in zip(highs, lows)):
        raise ValueError("high cannot be below low")
    true_ranges: list[float] = []
    for i, (h, l) in enumerate(zip(highs, lows)):
        true_ranges.append(h - l if i == 0 else max(h - l, abs(h - closes[i - 1]), abs(l - closes[i - 1])))

    out: list[float | None] = [None] * len(true_ranges)
    if len(true_ranges) < period:
        return out
    current = sum(true_ranges[:period]) / period
    out[period - 1] = current
    for i in range(period, len(true_ranges)):
        current = ((current * (period - 1)) + true_ranges[i]) / period
        out[i] = current
    return out


def session_vwap(high: Series, low: Series, close: Series, volume: Series) -> list[float | None]:
    """Cumulative session VWAP; pass one session at a time to reset each day."""
    highs, lows, closes = map(_validate_values, (high, low, close))
    volumes = _validate_values(volume)
    if not (len(highs) == len(lows) == len(closes) == len(volumes)):
        raise ValueError("OHLCV series must have equal lengths")
    if any(v < 0 for v in volumes):
        raise ValueError("volume cannot be negative")

    cumulative_value = 0.0
    cumulative_volume = 0.0
    out: list[float | None] = []
    for h, l, c, v in zip(highs, lows, closes, volumes):
        typical = (h + l + c) / 3.0
        cumulative_value += typical * v
        cumulative_volume += v
        out.append(cumulative_value / cumulative_volume if cumulative_volume else None)
    return out
