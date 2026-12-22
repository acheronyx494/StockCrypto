"""Shared formatting and small value-normalization helpers."""

from __future__ import annotations

import math
import re
from typing import Any, Optional

from rich.text import Text

from stockcrypto.config import (
    ANSI_ITALIC, ANSI_RESET, ANSI_BOLD, ANSI_DIM,
)


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def visible_len(text: str) -> int:
    return len(strip_ansi(text))


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def safe_float(value: Any) -> Optional[float]:
    """Best-effort conversion to a finite float; None when impossible."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "asset"


from stockcrypto.storage import load_json as _load_json_file, save_json as _save_json_file


def fmt_money(x: Optional[float], decimals: int = 2) -> str:
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.{decimals}f}"


def fmt_price(x: Optional[float]) -> str:
    """Prices with sensible decimals for tiny coins and big stocks."""
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else ""
    ax = abs(x)
    if ax == 0:
        return "$0.00"
    if ax >= 1:
        return f"{sign}${ax:,.2f}"
    if ax >= 0.01:
        return f"{sign}${ax:,.4f}"
    if ax >= 0.0001:
        return f"{sign}${ax:.6f}".rstrip("0").rstrip(".")
    return f"{sign}${ax:.8f}".rstrip("0").rstrip(".")


def fmt_big(x: Optional[float]) -> str:
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else ""
    ax = abs(x)
    if ax >= 1e12:
        return f"{sign}${ax / 1e12:,.2f}T"
    if ax >= 1e9:
        return f"{sign}${ax / 1e9:,.2f}B"
    if ax >= 1e6:
        return f"{sign}${ax / 1e6:,.2f}M"
    if ax >= 1e3:
        return f"{sign}${ax / 1e3:,.1f}K"
    return f"{sign}${ax:,.0f}"


def fmt_pct(frac: Optional[float], signed: bool = True, digits: int = 2) -> str:
    """Format a fraction (0.0123) as a percent string (+1.23%)."""
    if frac is None:
        return "n/a"
    val = frac * 100.0
    if signed:
        return f"{val:+.{digits}f}%"
    return f"{val:.{digits}f}%"


def fmt_pts(frac: Optional[float]) -> str:
    if frac is None:
        return "n/a"
    return f"{frac * 100:+.1f} pts"


def fmt_num(x: Optional[float], digits: int = 2) -> str:
    if x is None:
        return "n/a"
    return f"{x:,.{digits}f}"


def fmt_qty(x: float) -> str:
    if x == int(x):
        return f"{int(x):,}"
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def fmt_supply(x: Optional[float]) -> str:
    if x is None:
        return "n/a"
    if x >= 1e12:
        return f"{x / 1e12:,.2f}T"
    if x >= 1e9:
        return f"{x / 1e9:,.2f}B"
    if x >= 1e6:
        return f"{x / 1e6:,.2f}M"
    return f"{x:,.0f}"


def arrow_for(frac: Optional[float]) -> str:
    if frac is None:
        return "►"
    if frac > 0.0005:
        return "▲"
    if frac < -0.0005:
        return "▼"
    return "►"


def change_style(frac: Optional[float]) -> str:
    if frac is None:
        return "dim"
    if frac > 0.0005:
        return "bold green"
    if frac < -0.0005:
        return "bold red"
    return "dim"


def change_text(frac: Optional[float], signed: bool = True, digits: int = 2, arrow: bool = False) -> Text:
    label = fmt_pct(frac, signed=signed, digits=digits)
    if arrow:
        label = f"{arrow_for(frac)} {label}"
    return Text(label, style=change_style(frac))
