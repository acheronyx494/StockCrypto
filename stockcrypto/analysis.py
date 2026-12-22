"""Pure time-series and risk calculations for StockCrypto."""

from __future__ import annotations

import math
from typing import Iterable, Optional

import numpy as np
import pandas as pd


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def safe_float(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def period_return(closes: Optional[pd.Series], days: int) -> Optional[float]:
    """Return over roughly the last `days` calendar days, or None if history is too short."""
    if closes is None or days < 1 or len(closes) < 2:
        return None
    last = float(closes.iloc[-1])
    idx = closes.index
    if isinstance(idx, pd.DatetimeIndex):
        cutoff = idx[-1] - pd.Timedelta(days=days)
        if idx[0] > cutoff:
            # History starts after the cutoff. A one-year window gets a few
            # days of slack (weekends, holidays, the 1y fetch boundary); any
            # other period means we simply don't have enough history yet.
            if days < 360 or idx[0] > cutoff + pd.Timedelta(days=7):
                return None
            base = float(closes.iloc[0])
        else:
            right = int(idx.searchsorted(cutoff, side="left"))
            candidates = [i for i in (right - 1, right) if 0 <= i < len(closes) - 1]
            if not candidates:
                candidates = [len(closes) - 2]
            pos = min(candidates, key=lambda i: abs((idx[i] - cutoff).total_seconds()))
            base = float(closes.iloc[pos])
    else:
        if len(closes) <= days:
            return None
        base = float(closes.iloc[-days - 1])
    if base <= 0:
        return None
    return last / base - 1.0


def ytd_return(closes: Optional[pd.Series], year: Optional[int] = None) -> Optional[float]:
    """Return since the first trading day of the year (defaults to the data's last year)."""
    if closes is None or len(closes) < 2:
        return None
    idx = closes.index
    if not isinstance(idx, pd.DatetimeIndex):
        return None
    target_year = year if year is not None else int(idx[-1].year)
    in_year = closes[idx.year == target_year]
    if len(in_year) < 2:
        return None
    base = float(in_year.iloc[0])
    last = float(in_year.iloc[-1])
    if base <= 0:
        return None
    return last / base - 1.0


def compute_rsi(closes: pd.Series, period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    delta = closes.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    ag = safe_float(avg_gain.iloc[-1])
    al = safe_float(avg_loss.iloc[-1])
    if ag is None or al is None:
        return None
    if al == 0:
        return 50.0 if ag == 0 else 100.0
    rs = ag / al
    return float(100.0 - 100.0 / (1.0 + rs))


def compute_macd(closes: pd.Series) -> Optional[tuple[float, float, float]]:
    if len(closes) < 30:
        return None
    ema12 = closes.ewm(span=12, adjust=False).mean()
    ema26 = closes.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    hist = macd - signal
    m, s, h = safe_float(macd.iloc[-1]), safe_float(signal.iloc[-1]), safe_float(hist.iloc[-1])
    if m is None or s is None or h is None:
        return None
    return m, s, h


def compute_bollinger(closes: pd.Series, price: Optional[float], period: int = 20) -> Optional[dict]:
    if len(closes) < period:
        return None
    mid = safe_float(closes.rolling(period).mean().iloc[-1])
    sd = safe_float(closes.rolling(period).std().iloc[-1])
    if mid is None or sd is None or sd == 0:
        return None
    upper, lower = mid + 2 * sd, mid - 2 * sd
    p = price if price is not None else float(closes.iloc[-1])
    pctb = (p - lower) / (upper - lower) if upper > lower else 0.5
    return {"upper": upper, "mid": mid, "lower": lower, "pctb": float(clamp(pctb, -0.5, 1.5))}


def sparkline(values: Iterable[float]) -> str:
    vals = np.asarray(list(values), dtype=float)
    vals = vals[~np.isnan(vals)]
    if vals.size == 0:
        return ""
    lo, hi = float(vals.min()), float(vals.max())
    blocks = "▁▂▃▄▅▆▇█"
    if hi - lo < 1e-12:
        return blocks[3] * vals.size
    idx = np.round((vals - lo) / (hi - lo) * (len(blocks) - 1)).astype(int)
    return "".join(blocks[int(i)] for i in idx)

def slope_stats(closes: pd.Series, lookback: int = 30) -> tuple[Optional[float], Optional[float], str]:
    """Returns (daily_log_slope, 30-day % pace, plain-English label)."""
    if len(closes) < 10:
        return None, None, "not enough history"
    tail = closes.tail(lookback).to_numpy(dtype=float)
    if len(tail) < 10 or np.any(tail <= 0):
        return None, None, "not enough history"
    x = np.arange(len(tail), dtype=float)
    slope = float(np.polyfit(x, np.log(tail), 1)[0])
    pace = (math.exp(slope * 30) - 1.0) * 100.0
    if pace >= 3.0:
        label = "rising steadily"
    elif pace >= 0.5:
        label = "rising gently"
    elif pace > -0.5:
        label = "moving sideways"
    elif pace > -3.0:
        label = "falling gently"
    else:
        label = "falling steadily"
    return slope, pace, label


def vol_bucket(ann_vol: Optional[float], kind: str) -> str:
    if ann_vol is None:
        return "unknown"
    if kind == "crypto":
        if ann_vol < 0.35:
            return "calm"
        if ann_vol < 0.60:
            return "moderate"
        if ann_vol < 0.90:
            return "choppy"
        return "wild"
    if ann_vol < 0.20:
        return "calm"
    if ann_vol < 0.40:
        return "moderate"
    if ann_vol < 0.70:
        return "choppy"
    return "wild"


def rsi_zone(rsi: Optional[float]) -> tuple[str, str]:
    if rsi is None:
        return "unknown", "not enough history yet"
    if rsi <= 30:
        return "oversold", "oversold — it has fallen fast and could bounce"
    if rsi >= 70:
        return "overbought", "overbought — it has run up fast and could cool off"
    return "neutral", "neutral — neither too hot nor too cold"


def monte_carlo(closes: pd.Series, price: Optional[float], horizon: int = 30, sims: int = 1000) -> Optional[dict]:
    if price is None or len(closes) < 20:
        return None
    logret = np.log(closes / closes.shift(1)).dropna().to_numpy(dtype=float)
    if logret.size < 15:
        return None
    mu = float(np.mean(logret))
    sigma = float(np.std(logret, ddof=1))
    if not math.isfinite(mu) or not math.isfinite(sigma) or sigma <= 0:
        return None
    rng = np.random.default_rng(42)
    draws = rng.normal(mu, sigma, size=(horizon, sims))
    ends = price * np.exp(draws.sum(axis=0))
    p10, p50, p90 = np.percentile(ends, [10, 50, 90])
    return {
        "p10": float(p10), "p50": float(p50), "p90": float(p90),
        "pct10": float(p10 / price - 1.0), "pct50": float(p50 / price - 1.0), "pct90": float(p90 / price - 1.0),
        "horizon": horizon, "sims": sims,
    }


def compute_beta(closes: pd.Series, bench: Optional[pd.Series]) -> Optional[float]:
    if bench is None or len(bench) < 30 or len(closes) < 30:
        return None
    try:
        df = pd.DataFrame({"a": closes.pct_change(), "b": bench.pct_change()}).dropna()
        if len(df) < 20 or float(df["b"].var()) == 0:
            return None
        return float(df["a"].cov(df["b"]) / df["b"].var())
    except Exception:
        return None
