"""Normalize raw provider payloads into StockCrypto's shared asset shape."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from stockcrypto._lazy import lazy_module

np = lazy_module("numpy")
pd = lazy_module("pandas")

from stockcrypto.timeutils import local_now_str
from stockcrypto.utils import safe_float

try:
    from stockcrypto._rust import normalize_history as _rust_normalize_history
except ImportError:  # The optional accelerator is absent on unsupported builds.
    _rust_normalize_history = None

RUST_ACCELERATION_AVAILABLE = _rust_normalize_history is not None
RUST_NUMPY_INTERFACE = _rust_normalize_history is not None


def _datetime_index_from_epoch(values, reference: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Rebuild a DatetimeIndex with the reference's exact unit and timezone.

    The Rust core works in raw epoch integers. Pandas' default reconstruction
    assumes nanoseconds, which both changes the time unit and overflows for long
    daily histories, so pass the original unit explicitly through the index
    dtype. Timezone-aware inputs store UTC epoch values in ``asi8`` and need
    localizing to UTC before converting back to the original zone.
    """
    unit = getattr(reference, "unit", None)
    if unit not in ("s", "ms", "us", "ns"):
        unit = np.datetime_data(reference.dtype)[0]
    out = pd.DatetimeIndex(
        np.asarray(values, dtype=np.int64),
        dtype=f"datetime64[{unit}]",
        name="date",
    )
    tz = getattr(reference, "tz", None)
    if tz is not None:
        out = out.tz_localize("UTC").tz_convert(tz)
    return out


def _history_frame(index, closes, volumes) -> pd.DataFrame:
    """Build a clean, ordered history frame; use Rust when its extension is installed."""
    idx = pd.DatetimeIndex(index, name="date")
    close = pd.to_numeric(pd.Series(closes, dtype="float64"), errors="coerce")
    volume = pd.to_numeric(pd.Series(volumes, dtype="float64"), errors="coerce")
    if len(idx) != len(close):
        raise ValueError("History dates and closing prices must have the same length.")
    if len(volume) != len(close):
        volume = pd.Series(np.full(len(close), np.nan), dtype="float64")

    # Stock and spot-crypto prices must be positive. Invalid volume values
    # should not contaminate volume-based analysis.
    close_values = np.ascontiguousarray(close.to_numpy(dtype="float64"), dtype=np.float64)
    volume_values = np.ascontiguousarray(volume.to_numpy(dtype="float64"), dtype=np.float64)

    if _rust_normalize_history is not None:
        dates_out, closes_out, volumes_out = _rust_normalize_history(
            np.ascontiguousarray(idx.asi8, dtype=np.int64),
            close_values,
            volume_values,
        )
        return pd.DataFrame(
            {"close": closes_out, "volume": volumes_out},
            index=_datetime_index_from_epoch(dates_out, idx),
        )

    # Match the Rust core exactly: drop invalid closes before resolving
    # duplicate dates so a later bad row cannot erase an earlier valid row.
    close_ok = np.isfinite(close_values) & (close_values > 0.0)
    volume_ok = np.isfinite(volume_values) & (volume_values >= 0.0)
    frame = pd.DataFrame(
        {
            "close": np.where(close_ok, close_values, np.nan),
            "volume": np.where(volume_ok, volume_values, np.nan),
        },
        index=idx,
    )
    frame = frame[close_ok]
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    return frame


def _df_to_payload(df: pd.DataFrame) -> dict:
    return {
        "dates": [d.strftime("%Y-%m-%d") for d in df.index],
        "close": [safe_float(v) for v in df["close"].tolist()],
        "volume": [safe_float(v) for v in df["volume"].tolist()],
    }


def _df_from_payload(payload: dict) -> pd.DataFrame:
    dates = pd.to_datetime(payload.get("dates") or [])
    close = pd.to_numeric(pd.Series(payload.get("close") or [], dtype="float64"), errors="coerce")
    vol_raw = payload.get("volume") or []
    volume = pd.to_numeric(pd.Series(vol_raw, dtype="float64"), errors="coerce")
    return _history_frame(dates, close, volume)


# ---- crypto -----------------------------------------------------------------


def _build_crypto_asset(cid: str, data: dict, stale_at: Optional[datetime] = None) -> dict:
    coin = data.get("coin") or {}
    chart = data.get("chart") or {}
    md = coin.get("market_data") or {}

    def cur(field: str) -> Optional[float]:
        val = md.get(field)
        if isinstance(val, dict):
            return safe_float(val.get("usd"))
        return safe_float(val)

    price = cur("current_price")
    chg_raw = safe_float(md.get("price_change_percentage_24h"))
    chg = chg_raw / 100.0 if chg_raw is not None else None

    prices = chart.get("prices") or []
    vols = chart.get("total_volumes") or []
    if prices:
        idx = pd.to_datetime([p[0] for p in prices], unit="ms").normalize()
        closes = [safe_float(p[1]) for p in prices]
        volume_values = [safe_float(x[1]) for x in vols] if len(vols) == len(prices) else []
        df = _history_frame(idx, closes, volume_values)
    else:
        df = pd.DataFrame({"close": pd.Series(dtype="float64"), "volume": pd.Series(dtype="float64")})
        df.index = pd.DatetimeIndex([], name="date")

    if price is None and len(df):
        price = float(df["close"].iloc[-1])
    prev_close: Optional[float] = None
    if price is not None and chg is not None and chg > -0.999:
        prev_close = price / (1.0 + chg)
    elif len(df) >= 2:
        prev_close = float(df["close"].iloc[-2])
    if price is not None and prev_close is not None and chg is None:
        chg = price / prev_close - 1.0 if prev_close else None

    year = df["close"].tail(365)
    w52h = float(year.max()) if len(year) else cur("ath")
    w52l = float(year.min()) if len(year) else None
    ath = cur("ath")
    ath_chg = safe_float((md.get("ath_change_percentage") or {}).get("usd")) if isinstance(md.get("ath_change_percentage"), dict) else None

    day_high = cur("high_24h")
    day_low = cur("low_24h")
    # Keep the displayed 24-hour range internally consistent with the quote.
    # Provider fields can briefly arrive out of sync during market updates.
    if price is not None:
        if day_high is not None:
            day_high = max(day_high, price)
        if day_low is not None:
            day_low = min(day_low, price)

    fundamentals = {
        "market_cap": cur("market_cap"),
        "rank": md.get("market_cap_rank"),
        "volume_24h": cur("total_volume"),
        "circulating": safe_float(md.get("circulating_supply")),
        "total_supply": safe_float(md.get("total_supply")),
        "max_supply": safe_float(md.get("max_supply")),
        "ath": ath,
        "ath_change_pct": ath_chg / 100.0 if ath_chg is not None else None,
        "high_24h": day_high,
        "low_24h": day_low,
    }
    return {
        "kind": "crypto",
        "id": cid,
        "symbol": (coin.get("symbol") or cid).upper(),
        "name": coin.get("name") or cid.title(),
        "price": price,
        "prev_close": prev_close,
        "change_pct": chg,
        "day_high": day_high,
        "day_low": day_low,
        "week52_high": w52h,
        "week52_low": w52l,
        "currency": "USD",
        "exchange": "CoinGecko",
        "source": "CoinGecko",
        "fetched_at": local_now_str(),
        "stale": stale_at is not None,
        "stale_at": stale_at.strftime("%Y-%m-%d %H:%M") if stale_at else None,
        "history": df,
        "fundamentals": fundamentals,
        "news": data.get("news") or [],
        "benchmark_kind": "crypto",
    }


def _build_stock_asset(payload: dict, stale_at: Optional[datetime] = None) -> dict:
    meta = payload.get("meta") or {}
    df = _df_from_payload(payload.get("history") or {})
    price = safe_float(meta.get("price"))
    prev_close = safe_float(meta.get("prev_close"))
    if price is None and len(df):
        price = float(df["close"].iloc[-1])
    if prev_close is None and len(df) >= 2:
        prev_close = float(df["close"].iloc[-2])
    chg = (price / prev_close - 1.0) if (price is not None and prev_close) else None
    year = df["close"].tail(365)
    w52h = safe_float(meta.get("week52_high")) or (float(year.max()) if len(year) else None)
    w52l = safe_float(meta.get("week52_low")) or (float(year.min()) if len(year) else None)
    day_high = safe_float(meta.get("day_high"))
    day_low = safe_float(meta.get("day_low"))
    if day_high is None and len(df):
        day_high = float(df["close"].iloc[-1])
    if day_low is None and len(df):
        day_low = float(df["close"].iloc[-1])
    return {
        "kind": "stock",
        "id": (meta.get("symbol") or "").upper(),
        "symbol": (meta.get("symbol") or "").upper(),
        "name": meta.get("name") or (meta.get("symbol") or "").upper(),
        "price": price,
        "prev_close": prev_close,
        "change_pct": chg,
        "day_high": day_high,
        "day_low": day_low,
        "week52_high": w52h,
        "week52_low": w52l,
        "currency": meta.get("currency") or "USD",
        "exchange": meta.get("exchange") or "—",
        "source": meta.get("source") or "Yahoo Finance",
        "fetched_at": local_now_str(),
        "stale": stale_at is not None,
        "stale_at": stale_at.strftime("%Y-%m-%d %H:%M") if stale_at else None,
        "history": df,
        "fundamentals": meta.get("fundamentals") or {},
        "news": meta.get("news") or [],
        "benchmark_kind": "stock",
    }
