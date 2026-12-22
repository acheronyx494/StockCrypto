#!/usr/bin/env python3
"""
StockCrypto — a friendly terminal app for looking up any cryptocurrency or stock.

Type `StockCrypto` in a terminal, pick Crypto or Stock, pick an asset, and get a
plain-English report: price, direction, trend, risk, fundamentals, news, charts,
a Monte Carlo "possible range", plus Market overview, Compare, Watchlist,
Paper portfolio, Live ticker, Glossary and exports (TXT / HTML / CSV).

Data sources (no API keys needed):
  * Crypto   — CoinGecko public API, Fear & Greed from alternative.me
  * Stocks   — Yahoo Finance via yfinance, with Yahoo chart API + Stooq fallbacks

Not financial advice. Prices can be delayed or wrong.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import importlib.metadata as importlib_metadata
import json
import math
import os
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

# ---------------------------------------------------------------------------
# Third-party imports (fail with a friendly message if missing)
# ---------------------------------------------------------------------------
try:
    import numpy as np
    import pandas as pd
    import requests
    from scipy import stats as sps
    from rich import box
    from rich.cells import cell_len
    from rich.columns import Columns
    from rich.console import Console
    from rich.panel import Panel
    from rich.rule import Rule
    from rich.table import Table
    from rich.text import Text
except ImportError as _exc:  # pragma: no cover
    sys.stderr.write(
        "\nStockCrypto needs an update. Run the installer again:\n"
        "  Windows: install.ps1\n"
        "  macOS/Linux: ./install.sh\n\n"
    )
    raise SystemExit(1)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
APP_NAME = "StockCrypto"
VERSION = "1.2.2"
BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports"
CACHE_DIR = BASE_DIR / "cache"
DATA_FILE = BASE_DIR / "data.json"

CACHE_TTL = 600          # seconds a cached asset stays "fresh"
OVERVIEW_TTL = 300
CACHE_MAX_AGE_DAYS = 30  # cached files not used for this long get cleaned up
CACHE_MAX_FILES = 200
MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # refuse absurdly large JSON payloads
PORTFOLIO_HISTORY_DAYS = 366
ALERT_DIRECTIONS = ("above", "below", "up", "down")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

CG_BASE = "https://api.coingecko.com/api/v3"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
YAHOO_SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"
STOOQ_CSV = "https://stooq.com/q/d/l/?s={ticker}.us&i=d"
FNG_URL = "https://api.alternative.me/fng/?limit=1"
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"

DISCLAIMER = "Not financial advice — prices can be delayed or wrong."
OFFLINE = False          # set by --offline

# Yahoo keeps exchange suffixes like 7203.T or VOD.L, but US share classes use
# a dash instead of a dot (BRK.B -> BRK-B). Anything in this set is a real
# exchange suffix and must keep its dot.
EXCHANGE_SUFFIXES = {
    "T", "L", "TO", "V", "HK", "DE", "F", "SG", "MU", "BE", "DU", "HM", "HA",
    "AX", "NS", "BO", "KS", "KQ", "TW", "TWO", "SS", "SZ", "SW", "PA", "AS",
    "BR", "LS", "MC", "MI", "ST", "OL", "CO", "HE", "VI", "WA", "IS", "SN",
    "SA", "MX", "BA", "SI", "JK", "BK", "KL", "PS", "NZ", "AT", "TA", "PR",
    "BD", "CA", "SR", "AE", "QA", "RO", "TL", "IC", "IR",
}

# ANSI 256-colour palette (matches Ollama's lipgloss dark theme)
ANSI_RESET = "\x1b[0m"
ANSI_BOLD = "\x1b[1m"
ANSI_DIM = "\x1b[2m"
ANSI_ITALIC = "\x1b[3m"
ANSI_REVERSE = "\x1b[7m"


def fg(n: int) -> str:
    return f"\x1b[38;5;{n}m"


def bg(n: int) -> str:
    return f"\x1b[48;5;{n}m"


TITLE_STYLE = ANSI_BOLD
VERSION_STYLE = fg(250)
DESC_STYLE = fg(246)
HELP_STYLE = fg(244)
SECTION_STYLE = ANSI_BOLD + fg(249)
SELECTED_STYLE = ANSI_BOLD + bg(236) + fg(255)
BADGE_STYLE = fg(246)
MORE_STYLE = ANSI_ITALIC + fg(246)


def _menu_styles() -> dict[str, str]:
    """Styles for the menu engine, dropping all colour codes when NO_COLOR is set."""
    if os.environ.get("NO_COLOR"):
        return {
            "title": ANSI_BOLD,
            "desc": "",
            "help": "",
            "section": ANSI_BOLD,
            "selected": ANSI_BOLD + ANSI_REVERSE,
            "badge": "",
            "more": ANSI_ITALIC,
            "hint": ANSI_ITALIC,
        }
    return {
        "title": TITLE_STYLE,
        "desc": DESC_STYLE,
        "help": HELP_STYLE,
        "section": SECTION_STYLE,
        "selected": SELECTED_STYLE,
        "badge": BADGE_STYLE,
        "more": MORE_STYLE,
        "hint": ANSI_ITALIC,
    }


# ---------------------------------------------------------------------------
# Console / encoding helpers
# ---------------------------------------------------------------------------
def _configure_stdio() -> None:
    """Make sure unicode arrows/blocks survive Windows consoles and pipes."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def enable_windows_ansi() -> None:
    """Turn on virtual-terminal processing so ANSI colours work on Windows."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):  # stdout, stderr
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def term_width(default: int = 88) -> int:
    try:
        cols = shutil.get_terminal_size((default, 24)).columns
    except Exception:
        cols = default
    return max(60, min(cols, 110))


def make_console(**kwargs) -> Console:
    opts = dict(highlight=False, soft_wrap=False, no_color=bool(os.environ.get("NO_COLOR")))
    opts.update(kwargs)
    return Console(**opts)


def make_text_console() -> Console:
    """Console that records plain text (no colours) for saving reports."""
    return Console(
        file=io.StringIO(),
        record=True,
        width=100,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        highlight=False,
        soft_wrap=False,
    )


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------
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


def load_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def save_json(path: Path, data: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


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


def local_now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone()
    except Exception:
        return None


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _us_eastern(dt: datetime) -> datetime:
    """Convert a UTC datetime to US Eastern, handling daylight saving without tzdata."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc)
    y = utc.year
    dst_start_day = _nth_weekday_of_month(y, 3, 6, 2)   # second Sunday in March
    dst_end_day = _nth_weekday_of_month(y, 11, 6, 1)    # first Sunday in November
    dst_start = datetime(dst_start_day.year, dst_start_day.month, dst_start_day.day, 7, 0, tzinfo=timezone.utc)
    dst_end = datetime(dst_end_day.year, dst_end_day.month, dst_end_day.day, 6, 0, tzinfo=timezone.utc)
    offset = -4 if dst_start <= utc < dst_end else -5
    return utc.astimezone(timezone(timedelta(hours=offset)))


def market_status(now: Optional[datetime] = None) -> dict:
    """Regular US stock-market hours (weekdays, holidays not included)."""
    utc = now or datetime.now(timezone.utc)
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=timezone.utc)
    et = _us_eastern(utc)
    weekday = et.weekday()
    minutes = et.hour * 60 + et.minute
    open_m, close_m, pre_m, after_m = 9 * 60 + 30, 16 * 60, 4 * 60, 20 * 60
    if weekday < 5 and pre_m <= minutes < open_m:
        label, detail = "pre-market", "US pre-market · regular open 9:30 AM ET"
    elif weekday < 5 and open_m <= minutes < close_m:
        label, detail = "open", "US market open · closes 4:00 PM ET"
    elif weekday < 5 and close_m <= minutes < after_m:
        label, detail = "after-hours", "US after-hours · regular close was 4:00 PM ET"
    else:
        label = "closed"
        if weekday < 5 and minutes < pre_m:
            when = "today"
        else:
            nxt = et.date() + timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            when = nxt.strftime("%A")
        detail = f"US market closed · opens {when} 9:30 AM ET"
    return {"label": label, "short": f"US market {label}", "detail": detail, "et_time": et.strftime("%H:%M ET")}


# ---------------------------------------------------------------------------
# Key reading + TUI engine (Ollama-style menus)
# ---------------------------------------------------------------------------
def _decode_posix_key(seq: bytes) -> str:
    """Turn raw bytes from a POSIX terminal into a key name."""
    if not seq:
        return ""
    if seq.startswith(b"\x1b"):
        s = seq.decode("ascii", "ignore")
        if len(s) == 1:
            return "esc"
        if s.startswith("\x1b[") or s.startswith("\x1bO"):
            final = s[-1]
            mapped = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
            if final in mapped:
                return mapped[final]
        if s in ("\x1b[1~", "\x1b[7~"):
            return "home"
        if s in ("\x1b[4~", "\x1b[8~"):
            return "end"
        if s == "\x1b[5~":
            return "pgup"
        if s == "\x1b[6~":
            return "pgdn"
        if s == "\x1b[3~":
            return "delete"
        return ""
    try:
        ch = seq.decode("utf-8")
    except UnicodeDecodeError:
        ch = seq.decode("latin-1", "ignore")
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        return "ctrl_c"
    if ch in ("\x7f", "\x08"):
        return "backspace"
    if ch == "\t":
        return "tab"
    if ch == " ":
        return "space"
    return ch


@contextlib.contextmanager
def _cbreak_stdin(raw: bool = False):
    """Put a POSIX terminal into cbreak/raw mode for the duration of the block."""
    if os.name == "nt":
        yield
        return
    try:
        import termios
        import tty
    except ImportError:
        yield
        return
    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except Exception:
        yield
        return
    try:
        if raw:
            tty.setraw(fd)
        else:
            tty.setcbreak(fd)
        yield
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except Exception:
            pass


def _read_key_posix() -> str:
    import select

    fd = sys.stdin.fileno()
    try:
        first = os.read(fd, 1)
    except OSError:
        return "ctrl_c"
    if not first:
        return "ctrl_c"
    if first == b"\x1b":
        seq = first
        # Give the rest of an escape sequence (arrow keys etc.) a moment to arrive.
        for _ in range(6):
            ready, _, _ = select.select([fd], [], [], 0.03)
            if not ready:
                break
            try:
                chunk = os.read(fd, 1)
            except OSError:
                break
            if not chunk:
                break
            seq += chunk
            if len(seq) >= 3 and (seq.endswith(b"~") or seq[-1:].isalpha()):
                break
        return _decode_posix_key(seq)
    if first[0] >= 0xC0:  # multi-byte UTF-8 character
        need = 1 if first[0] < 0xE0 else (2 if first[0] < 0xF0 else 3)
        seq = first
        for _ in range(need):
            ready, _, _ = select.select([fd], [], [], 0.02)
            if not ready:
                break
            seq += os.read(fd, 1)
        return _decode_posix_key(seq)
    return _decode_posix_key(first)


def read_key() -> str:
    """Read one keypress (msvcrt on Windows, termios on macOS/Linux)."""
    if os.name != "nt":
        if not sys.stdin.isatty():
            try:
                line = sys.stdin.readline()
            except Exception:
                return "ctrl_c"
            if line == "":
                return "ctrl_c"
            line = line.rstrip("\r\n")
            return "enter" if line == "" else line
        with _cbreak_stdin(raw=True):
            return _read_key_posix()

    import msvcrt

    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        code = msvcrt.getwch()
        return {
            "H": "up", "P": "down", "K": "left", "M": "right",
            "G": "home", "O": "end", "I": "pgup", "Q": "pgdn",
        }.get(code, "")
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x1b":
        return "esc"
    if ch == "\x08":
        return "backspace"
    if ch == "\x03":
        return "ctrl_c"
    if ch == "\t":
        return "tab"
    if ch == " ":
        return "space"
    return ch


class MenuItem:
    __slots__ = ("name", "description", "value", "section", "badge", "custom")

    def __init__(
        self,
        name: str,
        description: str = "",
        value: Any = None,
        section: str = "",
        badge: str = "",
        custom: bool = False,
    ) -> None:
        self.name = name
        self.description = description
        self.value = value
        self.section = section
        self.badge = badge
        self.custom = custom


class Menu:
    """Ollama-styled selector: ▸ cursor bar, grey descriptions, type-to-filter,
    pinned sections, scrolling window and an inline-expanding 'More...' item."""

    WINDOW = 10

    def __init__(
        self,
        title: str,
        items: list[MenuItem],
        *,
        filterable: bool = False,
        filter_hint: str = "Type to filter...",
        help_text: str = "↑/↓ navigate • enter select • esc quit",
        expanded_items: Optional[list[MenuItem]] = None,
        custom_item_factory: Optional[Callable[[str], Optional[MenuItem]]] = None,
        hotkeys: Optional[dict[str, str]] = None,
        inline: bool = True,
        keys: Optional[Iterable[str]] = None,
        out: Optional[Any] = None,
    ) -> None:
        self.title = title
        self.inline = inline
        self._drawn_lines = 0
        self.hotkeys = dict(hotkeys) if hotkeys else {}
        self.last_value: Any = None
        self.base_items = list(items)
        self.expanded_items = list(expanded_items) if expanded_items else None
        self.filterable = filterable
        self.filter_hint = filter_hint
        self.help_text = help_text
        self.custom_item_factory = custom_item_factory
        self.keys = iter(keys) if keys is not None else None
        self.out = out
        self.filter = ""
        self.cursor = 0
        self.expanded = False
        self._more_index = next(
            (i for i, it in enumerate(self.base_items) if it.value == "__more__"), None
        )

    # -- item selection helpers ------------------------------------------------
    def _all_items(self) -> list[MenuItem]:
        if self.expanded and self.expanded_items:
            return self.expanded_items
        return self.base_items

    def _filtered_items(self) -> list[MenuItem]:
        items = self._all_items()
        if not self.filterable or not self.filter:
            return items
        q = self.filter.lower()
        matches = [
            it for it in items
            if q in it.name.lower() or q in it.badge.lower() or q in it.description.lower()
        ]
        if self.custom_item_factory:
            exact = any(f"({self.filter.upper()})" in it.name.upper() for it in matches)
            if not exact:
                custom = self.custom_item_factory(self.filter)
                if custom is not None:
                    matches = matches + [custom]
        return matches

    def _window(self, items: list[MenuItem]) -> tuple[int, int, int]:
        n = len(items)
        if n == 0:
            return 0, 0, 0
        start = max(0, min(self.cursor - self.WINDOW + 1, n - self.WINDOW))
        start = min(start, self.cursor)
        start = max(0, start)
        end = min(n, start + self.WINDOW)
        return start, end, n - end

    # -- rendering -------------------------------------------------------------
    def render(self) -> str:
        st = _menu_styles()
        lines: list[str] = []
        if self.filterable:
            shown = self.filter if self.filter else f"{st['hint']}{self.filter_hint}{ANSI_RESET}"
            lines.append(f"{st['title']}{self.title}{ANSI_RESET} {shown}")
        else:
            lines.append(f"{st['title']}{self.title}{ANSI_RESET}")
        lines.append("")

        items = self._filtered_items()
        if self.filter and items:
            lines.append(f"  {st['section']}Top Results{ANSI_RESET}")
        elif self.filter and not items:
            lines.append(f"      {st['desc']}(no matches){ANSI_RESET}")

        start, end, remaining = self._window(items)
        bar_width = 0
        for it in items[start:end]:
            w = 6 + len(it.name) + (len(it.badge) + 3 if it.badge else 0)
            bar_width = max(bar_width, w)
        bar_width = max(40, min(bar_width + 2, term_width() - 1))
        last_section = None
        for idx in range(start, end):
            it = items[idx]
            if not self.filter and it.section and it.section != last_section:
                if last_section is not None:
                    lines.append("")
                lines.append(f"  {st['section']}{it.section}{ANSI_RESET}")
                last_section = it.section
            badge_txt = f" ({it.badge})" if it.badge else ""
            if idx == self.cursor:
                content = f"  ▸ {it.name}{badge_txt}"
                pad = " " * max(0, bar_width - len(content))
                lines.append(f"{st['selected']}{content}{pad}{ANSI_RESET}")
            else:
                badge = f" {st['badge']}({it.badge}){ANSI_RESET}" if it.badge else ""
                lines.append(f"    {it.name}{badge}")
            if it.description:
                lines.append(f"      {st['desc']}{it.description}{ANSI_RESET}")

        if remaining > 0:
            lines.append(f"      {st['more']}... and {remaining} more{ANSI_RESET}")

        lines.append("")
        lines.append(f"{st['help']}{self.help_text}{ANSI_RESET}")
        return "\n".join(lines)

    def _visual_lines(self, text: str) -> int:
        width = max(20, term_width() - 1)
        total = 0
        for ln in text.split("\n"):
            total += max(1, math.ceil(cell_len(strip_ansi(ln)) / width))
        return total

    def _clear_inline(self, out: Any) -> None:
        if self._drawn_lines <= 0:
            return
        if self._drawn_lines > 1:
            out.write(f"\x1b[{self._drawn_lines - 1}A")
        out.write("\r\x1b[J")
        self._drawn_lines = 0

    def _draw(self, out: Any) -> None:
        if self.inline:
            self._clear_inline(out)
            text = self.render()
            out.write(text)
            out.flush()
            self._drawn_lines = self._visual_lines(text)
            return
        out.write("\x1b[2J\x1b[H" + self.render())
        out.flush()

    # -- movement --------------------------------------------------------------
    def _move(self, delta: int) -> None:
        items = self._filtered_items()
        if not items:
            return
        if self.filter:
            self.cursor = int(clamp(self.cursor + delta, 0, len(items) - 1))
            return
        if delta > 0:
            if (
                self.expanded_items
                and not self.expanded
                and self._more_index is not None
                and self.cursor == self._more_index - 1
            ):
                self.expanded = True
                self.cursor = self._more_index
                return
            self.cursor = min(len(items) - 1, self.cursor + delta)
        else:
            if (
                self.expanded
                and self._more_index is not None
                and self.cursor == self._more_index
            ):
                self.expanded = False
                self.cursor = self._more_index - 1
                return
            self.cursor = max(0, self.cursor + delta)

    def _select_current(self) -> tuple[bool, Any]:
        items = self._filtered_items()
        if not (0 <= self.cursor < len(items)):
            return False, None
        it = items[self.cursor]
        if it.value == "__more__" and self.expanded_items:
            self.expanded = True
            self.cursor = self._more_index or 0
            return False, None
        return True, it.value

    # -- main loop -------------------------------------------------------------
    def run(self) -> Any:
        if self.keys is None and not sys.stdin.isatty():
            return self._run_numbered()
        out = self.out or sys.stdout
        interactive = self.keys is None
        if interactive:
            if self.inline:
                out.write("\x1b[?25l")
            else:
                out.write("\x1b[?1049h\x1b[?25l")
            out.flush()
        try:
            while True:
                self._draw(out)
                key = next(self.keys, "ctrl_c") if self.keys is not None else read_key()
                if key in ("ctrl_c", "esc"):
                    return None
                if key == "up" or (key == "k" and not self.filterable):
                    self._move(-1)
                elif key == "down" or (key == "j" and not self.filterable):
                    self._move(1)
                elif key == "enter":
                    ok, value = self._select_current()
                    if ok:
                        self.last_value = value
                        return value
                elif key == "left":
                    if self.filterable and self.filter:
                        self.filter = ""
                        self.cursor = 0
                    elif self.filterable:
                        return None
                elif key == "backspace":
                    if self.filterable and self.filter:
                        self.filter = self.filter[:-1]
                        self.cursor = 0
                elif key == "space":
                    if self.filterable:
                        self.filter += " "
                        self.cursor = 0
                elif not self.filterable and len(key) == 1 and key.lower() in self.hotkeys:
                    items_now = self._filtered_items()
                    self.last_value = (
                        items_now[self.cursor].value if 0 <= self.cursor < len(items_now) else None
                    )
                    return self.hotkeys[key.lower()]
                elif len(key) == 1 and key.isprintable():
                    if self.filterable:
                        self.filter += key
                        self.cursor = 0
        finally:
            if interactive:
                if self.inline:
                    self._clear_inline(out)
                    out.write("\x1b[?25h")
                else:
                    out.write("\x1b[?25h\x1b[?1049l")
                out.flush()

    # -- numbered fallback for non-TTY stdin ------------------------------------
    def _run_numbered(self) -> Any:
        items = [it for it in self.base_items if it.value != "__more__"]
        if self.expanded_items:
            seen = {id(it) for it in items}
            for it in self.expanded_items:
                if it.value != "__more__" and id(it) not in seen:
                    items.append(it)
        stream = self.out or sys.stdout

        def show(rows: list[MenuItem], header: str = "") -> None:
            if header:
                stream.write(header + "\n")
            for i, it in enumerate(rows, 1):
                desc = f" — {it.description}" if it.description else ""
                badge = f" ({it.badge})" if it.badge else ""
                stream.write(f"  {i:>2}. {it.name}{badge}{desc}\n")
            stream.flush()

        stream.write(f"\n{self.title}\n")
        show(items)
        while True:
            prompt = "Enter number"
            if self.filterable:
                prompt += " (or type a name/symbol)"
            prompt += " [q = cancel]: "
            try:
                stream.write(prompt)
                stream.flush()
                raw = sys.stdin.readline()
            except KeyboardInterrupt:
                return None
            if raw == "":
                return None
            text = raw.strip()
            if text.lower() in ("q", "quit", "exit"):
                return None
            if text == "":
                if not self.filterable:
                    return None
                continue
            if text.isdigit():
                idx = int(text) - 1
                if 0 <= idx < len(items):
                    self.last_value = items[idx].value
                    return items[idx].value
                stream.write("  Not a valid number, try again.\n")
                continue
            if self.filterable:
                q = text.lower()
                primary = [
                    it for it in items
                    if q in it.name.lower() or q in it.badge.lower()
                ]
                matches = primary or [it for it in items if q in it.description.lower()]
                if len(matches) == 1:
                    self.last_value = matches[0].value
                    return matches[0].value
                if len(matches) > 1:
                    items = matches
                    show(items, f"\n  Matches for '{text}':")
                    continue
                if self.custom_item_factory:
                    custom = self.custom_item_factory(text)
                    if custom is not None:
                        self.last_value = custom.value
                        return custom.value
            stream.write("  No match — try a number, or a name/ticker.\n")


def pause(message: str = "Press Enter to continue…") -> None:
    """Wait for a keypress in a real terminal; no-op for piped input."""
    if not sys.stdin.isatty():
        return
    help_style = "" if os.environ.get("NO_COLOR") else HELP_STYLE
    sys.stdout.write(f"\n{help_style}{message}{ANSI_RESET}")
    sys.stdout.flush()
    while True:
        k = read_key()
        if k in ("enter", "esc", "space", "ctrl_c"):
            break
    sys.stdout.write("\n")
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# Catalog of assets (ids/tickers verified live against CoinGecko & Yahoo)
# ---------------------------------------------------------------------------
def _c(cid: str, symbol: str, name: str, desc: str, rec: bool = False) -> dict:
    return {"id": cid, "symbol": symbol, "name": name, "desc": desc, "rec": rec}


def _s(ticker: str, name: str, desc: str, rec: bool = False) -> dict:
    return {"id": ticker, "symbol": ticker, "name": name, "desc": desc, "rec": rec}


CRYPTO_CATALOG: list[dict] = [
    _c("bitcoin", "BTC", "Bitcoin", "The original cryptocurrency — biggest by market cap", True),
    _c("ethereum", "ETH", "Ethereum", "Smart-contract platform behind most crypto apps — #2 by market cap", True),
    _c("solana", "SOL", "Solana", "Fast, low-fee blockchain popular for trading and apps", True),
    _c("dogecoin", "DOGE", "Dogecoin", "The original meme coin, started as a joke in 2013", True),
    _c("ripple", "XRP", "XRP", "Digital coin built for fast cross-border payments", True),
    _c("binancecoin", "BNB", "BNB", "Coin of the Binance exchange and BNB Chain", True),
    _c("tether", "USDT", "Tether", "Stablecoin pegged 1:1 to the US dollar"),
    _c("usd-coin", "USDC", "USD Coin", "Dollar-backed stablecoin from Circle"),
    _c("cardano", "ADA", "Cardano", "Research-driven proof-of-stake blockchain"),
    _c("tron", "TRX", "TRON", "High-throughput chain used for stablecoin transfers"),
    _c("hyperliquid", "HYPE", "Hyperliquid", "Fast perpetual-futures exchange chain and token"),
    _c("chainlink", "LINK", "Chainlink", "Oracle network feeding real-world data to blockchains"),
    _c("avalanche-2", "AVAX", "Avalanche", "Fast proof-of-stake platform made of subnets"),
    _c("sui", "SUI", "Sui", "High-speed blockchain built by ex-Meta engineers"),
    _c("stellar", "XLM", "Stellar", "Low-cost payments network for cross-border transfers"),
    _c("litecoin", "LTC", "Litecoin", "Early Bitcoin spinoff — 'silver to Bitcoin's gold'"),
    _c("shiba-inu", "SHIB", "Shiba Inu", "Dog-themed meme coin and ecosystem"),
    _c("the-open-network", "TON", "Toncoin", "The Open Network — Telegram-linked blockchain"),
    _c("polkadot", "DOT", "Polkadot", "Network connecting many specialised blockchains"),
    _c("bitcoin-cash", "BCH", "Bitcoin Cash", "Bitcoin fork with bigger blocks for cheaper payments"),
    _c("uniswap", "UNI", "Uniswap", "Governance token of the biggest decentralised exchange"),
    _c("pepe", "PEPE", "Pepe", "Frog-themed meme coin"),
    _c("aave", "AAVE", "Aave", "Decentralised lending and borrowing protocol"),
    _c("near", "NEAR", "NEAR Protocol", "User-friendly proof-of-stake smart-contract chain"),
    _c("internet-computer", "ICP", "Internet Computer", "DFINITY's chain for hosting web services on-chain"),
    _c("aptos", "APT", "Aptos", "Fast layer-1 built with the Move language"),
    _c("ethereum-classic", "ETC", "Ethereum Classic", "Original Ethereum chain that kept proof-of-work"),
    _c("monero", "XMR", "Monero", "Privacy-focused coin with untraceable transactions"),
    _c("cronos", "CRO", "Cronos", "Crypto.com's chain and token"),
    _c("mantle", "MNT", "Mantle", "Layer-2 scaling network for Ethereum"),
    _c("render-token", "RENDER", "Render", "Decentralised GPU rendering and AI compute network"),
    _c("arbitrum", "ARB", "Arbitrum", "Popular layer-2 rollup that speeds up Ethereum"),
    _c("optimism", "OP", "Optimism", "Optimistic-rollup layer-2 for Ethereum"),
    _c("filecoin", "FIL", "Filecoin", "Decentralised storage market for files"),
    _c("cosmos", "ATOM", "Cosmos", "Interoperable network of independent blockchains"),
    _c("hedera-hashgraph", "HBAR", "Hedera", "Enterprise-grade hashgraph ledger"),
    _c("vechain", "VET", "VeChain", "Supply-chain tracking blockchain"),
    _c("injective-protocol", "INJ", "Injective", "Layer-1 built for finance and trading apps"),
    _c("algorand", "ALGO", "Algorand", "Pure proof-of-stake chain focused on speed and finality"),
    _c("kaspa", "KAS", "Kaspa", "Proof-of-work coin with very fast block times"),
    _c("bonk", "BONK", "Bonk", "Solana's dog-themed meme coin"),
    _c("dogwifcoin", "WIF", "dogwifhat", "Solana meme coin starring a dog in a knitted hat"),
    _c("floki", "FLOKI", "Floki", "Doge-inspired meme coin with a gaming ecosystem"),
    _c("celestia", "TEL", "Celestia", "Modular data-availability network for rollups"),
    _c("sei-network", "SEI", "Sei", "Trading-focused layer-1 blockchain"),
    _c("thorchain", "RUNE", "THORChain", "Decentralised cross-chain swaps"),
    _c("ondo-finance", "ONDO", "Ondo Finance", "Tokenised real-world assets and yield products"),
    _c("bittensor", "TAO", "Bittensor", "Decentralised machine-learning marketplace"),
    _c("worldcoin-wld", "WLD", "Worldcoin", "World ID / eyeball-scanning identity project"),
    _c("jupiter-exchange-solana", "JUP", "Jupiter", "Biggest DEX aggregator on Solana"),
    _c("ethena", "ENA", "Ethena", "Synthetic dollar protocol (USDe)"),
    _c("official-trump", "TRUMP", "OFFICIAL TRUMP", "Solana meme coin tied to Donald Trump"),
    _c("pengu", "PENGU", "Pudgy Penguins", "NFT-collection-turned-meme coin"),
    _c("lido-dao", "LDO", "Lido DAO", "Liquid staking for Ethereum"),
    _c("quant-network", "QNT", "Quant", "Enterprise interoperability network (Overledger)"),
    _c("starknet", "STRK", "Starknet", "Zero-knowledge layer-2 for Ethereum"),
    _c("ethereum-name-service", "ENS", "Ethereum Name Service", "Human-readable .eth names for wallets"),
    _c("the-graph", "GRT", "The Graph", "Indexing network for blockchain data"),
    _c("theta-token", "THETA", "Theta Network", "Decentralised video streaming network"),
    _c("tezos", "XTZ", "Tezos", "Self-amending proof-of-stake chain"),
    _c("eos", "EOS", "EOS", "Early high-throughput smart-contract chain"),
    _c("neo", "NEO", "NEO", "Smart-economy blockchain from China"),
    _c("iota", "IOTA", "IOTA", "Distributed ledger for IoT and feeless data"),
    _c("zcash", "ZEC", "Zcash", "Privacy coin with optional shielded transactions"),
    _c("dash", "DASH", "Dash", "Payments-focused Bitcoin fork"),
    _c("sonic-3", "S", "Sonic", "Sonic (formerly Fantom) — fast EVM chain"),
    _c("story", "IP", "Story", "Layer-1 for registering and monetising IP"),
    _c("spx6900", "SPX", "SPX6900", "Meme coin parodying the S&P 500"),
    _c("fartcoin", "FARTCOIN", "Fartcoin", "Solana meme coin (yes, really)"),
    _c("virtual-protocol", "VIRTUAL", "Virtuals Protocol", "Platform for launching AI-agent tokens"),
]

STOCK_CATALOG: list[dict] = [
    _s("AAPL", "Apple", "iPhone, Mac and services — the world's most valuable brand", True),
    _s("MSFT", "Microsoft", "Windows, Office and Azure cloud computing", True),
    _s("NVDA", "Nvidia", "The chips powering the AI boom", True),
    _s("TSLA", "Tesla", "Electric cars, batteries and self-driving bets", True),
    _s("AMZN", "Amazon", "Online shopping giant and AWS cloud", True),
    _s("GOOGL", "Alphabet (Google)", "Google Search, YouTube and Android", True),
    _s("META", "Meta Platforms", "Facebook, Instagram, WhatsApp and AI"),
    _s("NFLX", "Netflix", "The world's biggest streaming service"),
    _s("AMD", "AMD", "CPUs and GPUs — Nvidia's main rival"),
    _s("INTC", "Intel", "Legacy chipmaker betting on foundries"),
    _s("PLTR", "Palantir", "Data analytics software for governments and companies"),
    _s("WMT", "Walmart", "The world's biggest retailer by revenue"),
    _s("JPM", "JPMorgan Chase", "America's largest bank"),
    _s("KO", "Coca-Cola", "Soft drinks, water, coffee and snacks"),
    _s("DIS", "Disney", "Theme parks, movies and streaming"),
    _s("BA", "Boeing", "Commercial jets and defence aerospace"),
    _s("AVGO", "Broadcom", "Networking chips, broadband and enterprise software"),
    _s("TSM", "TSMC", "The world's biggest contract chip manufacturer"),
    _s("ORCL", "Oracle", "Databases and cloud infrastructure"),
    _s("CRM", "Salesforce", "Cloud software for sales and customer service"),
    _s("ADBE", "Adobe", "Photoshop, Acrobat and creative software"),
    _s("QCOM", "Qualcomm", "Smartphone modems and chips"),
    _s("MU", "Micron", "Memory chips (DRAM and NAND)"),
    _s("ASML", "ASML", "The Dutch maker of chip-making lithography machines"),
    _s("BRK-B", "Berkshire Hathaway", "Warren Buffett's conglomerate"),
    _s("V", "Visa", "The world's biggest card payments network"),
    _s("MA", "Mastercard", "Card payments network #2"),
    _s("MCD", "McDonald's", "The world's biggest burger chain"),
    _s("NKE", "Nike", "Sneakers and sportswear"),
    _s("SBUX", "Starbucks", "Global coffee chain"),
    _s("COST", "Costco", "Membership warehouse stores"),
    _s("HD", "Home Depot", "Home improvement retail"),
    _s("XOM", "Exxon Mobil", "Oil and gas giant"),
    _s("CVX", "Chevron", "Oil and gas major"),
    _s("PFE", "Pfizer", "Pharmaceuticals and vaccines"),
    _s("JNJ", "Johnson & Johnson", "Pharma and medical devices"),
    _s("LLY", "Eli Lilly", "Pharma — weight-loss and diabetes drugs"),
    _s("UNH", "UnitedHealth", "Health insurance and services"),
    _s("F", "Ford", "Cars and electric trucks"),
    _s("GM", "General Motors", "Chevrolet, Cadillac and GMC"),
    _s("UBER", "Uber", "Ride-hailing and food delivery"),
    _s("ABNB", "Airbnb", "Short-term home rentals"),
    _s("SPOT", "Spotify", "Music and podcast streaming"),
    _s("SHOP", "Shopify", "E-commerce software for merchants"),
    _s("COIN", "Coinbase", "America's biggest crypto exchange"),
    _s("HOOD", "Robinhood", "Commission-free trading app"),
    _s("CRWD", "CrowdStrike", "Cloud endpoint cybersecurity"),
    _s("SNOW", "Snowflake", "Cloud data warehouse"),
    _s("DELL", "Dell", "PCs, servers and storage"),
    _s("IBM", "IBM", "Enterprise tech, consulting and AI"),
    _s("GS", "Goldman Sachs", "Investment bank and trading house"),
    _s("BAC", "Bank of America", "Big US retail and investment bank"),
    _s("AXP", "American Express", "Premium credit cards and travel"),
    _s("TGT", "Target", "Big-box discount retail"),
    _s("PEP", "PepsiCo", "Pepsi, Lay's and snacks"),
    _s("PG", "Procter & Gamble", "Tide, Pampers and household brands"),
    _s("LMT", "Lockheed Martin", "Fighter jets and defence systems"),
    _s("RTX", "RTX (Raytheon)", "Missiles, radars and aerospace"),
    _s("CAT", "Caterpillar", "Heavy construction and mining machines"),
    _s("DE", "Deere", "John Deere tractors and farm equipment"),
    _s("GE", "GE Aerospace", "Jet engines and aircraft systems"),
    _s("MMM", "3M", "Industrial and consumer products"),
    _s("T", "AT&T", "US telecom and fibre"),
    _s("VZ", "Verizon", "US wireless carrier"),
    _s("CMCSA", "Comcast", "Xfinity broadband and NBCUniversal"),
    _s("TMUS", "T-Mobile US", "US wireless carrier"),
    _s("BABA", "Alibaba", "Chinese e-commerce and cloud"),
    _s("JD", "JD.com", "Chinese online retailer"),
    _s("BIDU", "Baidu", "Chinese search and AI"),
    _s("TM", "Toyota", "The world's biggest carmaker"),
    _s("SONY", "Sony", "PlayStation, cameras, music and movies"),
    _s("SHEL", "Shell", "Global energy company"),
    _s("BP", "BP", "Oil and gas major"),
    _s("AZN", "AstraZeneca", "UK-Swedish pharma"),
    _s("NVS", "Novartis", "Swiss pharma giant"),
    _s("NVO", "Novo Nordisk", "Ozempic maker"),
    _s("RACE", "Ferrari", "Luxury sports cars"),
    _s("RIVN", "Rivian", "Electric trucks and SUVs"),
    _s("LCID", "Lucid", "Luxury electric cars"),
    _s("RKLB", "Rocket Lab", "Small rockets and spacecraft"),
    _s("SOFI", "SoFi", "Digital bank and lending"),
    _s("SNAP", "Snap", "Snapchat"),
    _s("PINS", "Pinterest", "Visual discovery app"),
    _s("RDDT", "Reddit", "Social forums and ads"),
    _s("RBLX", "Roblox", "User-made games platform"),
    _s("ZM", "Zoom", "Video meetings"),
    _s("PYPL", "PayPal", "Online payments"),
    _s("INTU", "Intuit", "TurboTax and QuickBooks"),
    _s("NOW", "ServiceNow", "IT workflow software"),
    _s("WDAY", "Workday", "HR and finance cloud software"),
    _s("TEAM", "Atlassian", "Jira and Confluence"),
    _s("MDB", "MongoDB", "NoSQL database"),
    _s("DDOG", "Datadog", "Cloud monitoring"),
    _s("NET", "Cloudflare", "Internet security and CDN"),
    _s("PANW", "Palo Alto Networks", "Cybersecurity platform"),
    _s("FTNT", "Fortinet", "Network security"),
    _s("CSCO", "Cisco", "Networking gear and software"),
    _s("TXN", "Texas Instruments", "Analog chips"),
    _s("AMAT", "Applied Materials", "Chip-making equipment"),
    _s("LRCX", "Lam Research", "Chip etching equipment"),
    _s("KLAC", "KLA", "Chip inspection equipment"),
    _s("ARM", "Arm Holdings", "Chip designs licensed to everyone"),
    _s("SMCI", "Super Micro", "AI servers"),
    _s("MARA", "MARA Holdings", "Bitcoin miner"),
    _s("RIOT", "Riot Platforms", "Bitcoin miner and data centers"),
    _s("MSTR", "Strategy (MicroStrategy)", "Software company holding lots of Bitcoin"),
    _s("GME", "GameStop", "Video games retailer and meme stock"),
    _s("DAL", "Delta Air Lines", "US airline"),
    _s("UAL", "United Airlines", "US airline"),
    _s("FDX", "FedEx", "Parcels and freight"),
    _s("UPS", "UPS", "Parcel delivery"),
    _s("LULU", "Lululemon", "Athletic apparel"),
    _s("CMG", "Chipotle", "Fast-casual burritos"),
    _s("DPZ", "Domino's", "Pizza delivery chain"),
    _s("BKNG", "Booking Holdings", "Booking.com and travel sites"),
    _s("EXPE", "Expedia", "Online travel agency"),
    _s("MAR", "Marriott", "World's biggest hotel chain"),
    _s("HLT", "Hilton", "Global hotel chain"),
    _s("DASH", "DoorDash", "Food and grocery delivery"),
    _s("DKNG", "DraftKings", "Sports betting and fantasy"),
    _s("XYZ", "Block (Square)", "Square payments and Cash App"),
    _s("FLUT", "Flutter", "FanDuel and Paddy Power betting"),
    _s("WBD", "Warner Bros. Discovery", "HBO, CNN and Warner Bros studio"),
    _s("NYT", "New York Times", "News and games subscriptions"),
    _s("CVNA", "Carvana", "Online used-car retailer"),
    _s("APP", "AppLovin", "Mobile app advertising"),
    _s("VST", "Vistra", "Power generation for data centers"),
    _s("CEG", "Constellation Energy", "Nuclear power utility"),
    _s("NEE", "NextEra Energy", "Renewable energy utility"),
    _s("DUK", "Duke Energy", "US electric utility"),
    _s("SO", "Southern Company", "US electric and gas utility"),
    _s("O", "Realty Income", "Monthly dividend REIT"),
    _s("SPG", "Simon Property", "Shopping mall REIT"),
    _s("AMT", "American Tower", "Cell tower REIT"),
    _s("PLD", "Prologis", "Logistics warehouse REIT"),
    _s("LIN", "Linde", "Industrial gases"),
    _s("SHW", "Sherwin-Williams", "Paints and coatings"),
    _s("UNP", "Union Pacific", "US railroad"),
    _s("CSX", "CSX", "US railroad"),
    _s("NSC", "Norfolk Southern", "US railroad"),
    _s("ETN", "Eaton", "Power management equipment"),
    _s("HON", "Honeywell", "Industrial conglomerate"),
    _s("GEV", "GE Vernova", "Power turbines and grid gear"),
    _s("PH", "Parker Hannifin", "Motion and control tech"),
    _s("ITW", "Illinois Tool Works", "Industrial tools and products"),
    _s("EMR", "Emerson Electric", "Automation equipment"),
    _s("MDT", "Medtronic", "Medical devices"),
    _s("ABT", "Abbott", "Medical devices and nutrition"),
    _s("TMO", "Thermo Fisher", "Lab equipment and science"),
    _s("DHR", "Danaher", "Life sciences and diagnostics"),
    _s("ABBV", "AbbVie", "Pharma — Humira and Botox"),
    _s("AMGN", "Amgen", "Biotech medicines"),
    _s("GILD", "Gilead", "HIV and antiviral drugs"),
    _s("VRTX", "Vertex Pharma", "Cystic fibrosis and gene therapies"),
    _s("REGN", "Regeneron", "Biotech — eye and eczema drugs"),
    _s("MRNA", "Moderna", "mRNA vaccines and medicines"),
]

CRYPTO_BY_ID = {c["id"]: c for c in CRYPTO_CATALOG}
CRYPTO_BY_SYMBOL = {c["symbol"].upper(): c for c in CRYPTO_CATALOG}
STOCK_BY_ID = {s["id"].upper(): s for s in STOCK_CATALOG}

EXCHANGE_NAMES = {
    "NMS": "NasdaqGS", "NGM": "NasdaqGM", "NCM": "NasdaqCM", "NYQ": "NYSE",
    "PCX": "NYSE Arca", "ASE": "NYSE American", "BTS": "BATS", "PNK": "OTC",
    "GER": "XETRA", "LSE": "London", "TOR": "Toronto", "HKG": "Hong Kong",
    "JPX": "Tokyo", "ASX": "Sydney", "PAR": "Paris", "AMS": "Amsterdam",
    "SWX": "Swiss", "STO": "Stockholm", "KSC": "Korea", "TAI": "Taiwan",
    "SNP": "S&P Index", "NMS Index": "Nasdaq Index", "DJI": "Dow Jones",
}

INDEXES = [
    ("^GSPC", "S&P 500", "The 500 biggest US companies"),
    ("^IXIC", "Nasdaq Composite", "Tech-heavy US index"),
    ("^DJI", "Dow Jones", "30 big US blue-chip companies"),
    ("^VIX", "VIX", "The market's 'fear gauge' — how jumpy investors feel"),
]


# ---------------------------------------------------------------------------
# Data layer: errors, cache, HTTP, crypto + stock fetchers
# ---------------------------------------------------------------------------
class NetworkError(RuntimeError):
    """Couldn't reach the internet / provider failed."""


class UnknownAsset(LookupError):
    """Symbol / coin doesn't exist."""


class RateLimited(NetworkError):
    """Provider asked us to slow down (HTTP 429)."""


def _cache_file(key: str) -> Path:
    return CACHE_DIR / f"{slugify(key)}.json"


def _read_cache(key: str) -> Optional[dict]:
    path = _cache_file(key)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "fetched_at" in payload and "data" in payload:
            try:
                os.utime(path, None)  # mark as recently used so cleanup keeps it
            except OSError:
                pass
            return payload
    except Exception:
        pass
    return None


def _prune_cache() -> None:
    """Remove cache files that haven't been used in a while and cap the total count."""
    if not CACHE_DIR.exists():
        return
    now = time.time()
    max_age = CACHE_MAX_AGE_DAYS * 86400
    entries: list[tuple[float, Path]] = []
    try:
        files = list(CACHE_DIR.iterdir())
    except OSError:
        return
    for path in files:
        try:
            if not path.is_file():
                continue
            mtime = path.stat().st_mtime
            if path.suffix == ".tmp":
                if now - mtime > 3600:
                    path.unlink(missing_ok=True)
                continue
            if path.suffix != ".json":
                continue
            if now - mtime > max_age:
                path.unlink(missing_ok=True)
                continue
            entries.append((mtime, path))
        except OSError:
            continue
    if len(entries) > CACHE_MAX_FILES:
        entries.sort(key=lambda item: item[0])
        for _mtime, path in entries[: len(entries) - CACHE_MAX_FILES]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def _write_cache(key: str, data: Any) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {"fetched_at": datetime.now(timezone.utc).isoformat(), "data": data}
        tmp = _cache_file(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_cache_file(key))
        _prune_cache()
    except Exception:
        pass


def _cache_age(payload: dict) -> float:
    ts = parse_iso(payload.get("fetched_at"))
    if ts is None:
        return 1e12
    return max(0.0, (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds())


def _cache_ts(payload: dict) -> Optional[datetime]:
    return parse_iso(payload.get("fetched_at"))


def _get_json(url: str, params: Optional[dict] = None, timeout: int = 15) -> Any:
    """GET a JSON document with polite retries on 429/5xx/connection errors."""
    if OFFLINE:
        raise NetworkError("Offline mode is on — no internet requests.")
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    last_error: Optional[Exception] = None
    attempts = 3
    for attempt in range(attempts):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(0.7 * (2 ** attempt))
                continue
            raise NetworkError(f"Couldn't reach the internet ({exc.__class__.__name__}).") from exc
        if resp.status_code == 404:
            raise UnknownAsset("not found")
        if resp.status_code == 429:
            if attempt < attempts - 1:
                wait = 1.2 * (2 ** attempt)
                try:
                    retry_after = float(resp.headers.get("Retry-After") or 0)
                    if 0 < retry_after <= 5:
                        wait = retry_after
                except (TypeError, ValueError, AttributeError):
                    pass
                time.sleep(wait)
                continue
            raise RateLimited("The data provider is rate-limiting us — try again in a minute.")
        if resp.status_code >= 500:
            last_error = NetworkError(f"The data provider had a hiccup (HTTP {resp.status_code}).")
            if attempt < attempts - 1:
                time.sleep(0.7 * (2 ** attempt))
                continue
            raise last_error
        if resp.status_code >= 400:
            raise NetworkError(f"The data provider refused the request (HTTP {resp.status_code}).")
        try:
            declared = resp.headers.get("Content-Length")
            if declared is not None and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                raise NetworkError(
                    f"The data provider sent more than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB of data."
                )
            body = resp.text
            if len(body) > MAX_RESPONSE_BYTES:
                raise NetworkError(
                    f"The data provider sent more than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB of data."
                )
            return json.loads(body)
        except ValueError as exc:
            raise NetworkError("The data provider sent something unreadable.") from exc
    raise NetworkError("Network request failed.") from last_error


def _cached_call(key: str, fetcher: Callable[[], Any], ttl: int = CACHE_TTL, force: bool = False) -> tuple[Any, Optional[datetime]]:
    """Run fetcher with a TTL cache; fall back to stale cache when offline."""
    cached = _read_cache(key)
    if OFFLINE:
        if cached is not None:
            return cached["data"], _cache_ts(cached)
        raise NetworkError("Offline mode is on and this isn't saved yet.")
    if not force and cached is not None and _cache_age(cached) < ttl:
        return cached["data"], None
    try:
        data = fetcher()
        _write_cache(key, data)
        return data, None
    except UnknownAsset:
        raise
    except NetworkError:
        if cached is not None:
            return cached["data"], _cache_ts(cached)
        raise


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
    if len(volume) != len(close):
        volume = pd.Series([np.nan] * len(close), dtype="float64")
    df = pd.DataFrame({"close": close.values, "volume": volume.values}, index=pd.DatetimeIndex(dates, name="date"))
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df.dropna(subset=["close"])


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
        closes = pd.to_numeric(pd.Series([safe_float(p[1]) for p in prices], dtype="float64"), errors="coerce")
        df = pd.DataFrame({"close": closes.values}, index=pd.DatetimeIndex(idx, name="date"))
        if len(vols) == len(prices):
            v = pd.to_numeric(pd.Series([safe_float(x[1]) for x in vols], dtype="float64"), errors="coerce")
            df["volume"] = v.values
        else:
            df["volume"] = np.nan
        df = df[~df.index.duplicated(keep="last")].sort_index().dropna(subset=["close"])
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


def fetch_crypto(cid: str, force: bool = False) -> dict:
    cid = (cid or "").strip().lower()
    if not cid:
        raise UnknownAsset("No coin given.")
    key = f"crypto_{cid}"
    cached = _read_cache(key)
    if OFFLINE:
        if cached is not None:
            return _build_crypto_asset(cid, cached["data"], _cache_ts(cached))
        raise NetworkError("Offline mode is on and this coin isn't saved yet.")
    if not force and cached is not None and _cache_age(cached) < CACHE_TTL:
        return _build_crypto_asset(cid, cached["data"], None)
    try:
        coin = _get_json(
            f"{CG_BASE}/coins/{cid}",
            {
                "localization": "false", "tickers": "false", "community_data": "false",
                "developer_data": "false", "sparkline": "false",
            },
        )
        chart = _get_json(
            f"{CG_BASE}/coins/{cid}/market_chart",
            {"vs_currency": "usd", "days": "365", "interval": "daily"},
        )
        coin_name = coin.get("name") or cid.title()
        coin_symbol = (coin.get("symbol") or cid).upper()
        data = {"coin": coin, "chart": chart, "news": _crypto_news(coin_name, coin_symbol)}
        _write_cache(key, data)
        return _build_crypto_asset(cid, data, None)
    except UnknownAsset:
        raise
    except NetworkError:
        if cached is not None:
            return _build_crypto_asset(cid, cached["data"], _cache_ts(cached))
        raise


def _fetch_rss_news(query: str, limit: int = 5) -> list[dict]:
    """Grab headlines from Google News RSS (no API key). Returns [] on any failure."""
    if OFFLINE:
        return []
    try:
        resp = requests.get(
            GOOGLE_NEWS_RSS,
            params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
            headers={"User-Agent": USER_AGENT},
            timeout=10,
        )
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
    except Exception:
        return []
    out: list[dict] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        source_el = item.find("source")
        publisher = (source_el.text or "").strip() if source_el is not None else ""
        if publisher and title.endswith(" - " + publisher):
            title = title[: -(len(publisher) + 3)].strip()
        pub = (item.findtext("pubDate") or "").strip()
        date_iso = pub
        try:
            date_iso = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
        except Exception:
            pass
        out.append({
            "title": title,
            "publisher": publisher,
            "date": date_iso,
            "url": (item.findtext("link") or "").strip(),
        })
        if len(out) >= limit:
            break
    return out


_CRYPTO_NEWS_JUNK = re.compile(
    r"price today|live price|price & chart|price prediction|price charts|price range|"
    r"crypto prediction|to usd live|price, news|forecast|price target|how to buy",
    re.I,
)


def _crypto_news(name: str, symbol: str = "") -> list[dict]:
    """Recent headlines for a coin, filtered to skip auto-generated price pages."""
    queries = [f'"{name}" crypto', f"{name} {symbol} crypto".strip(), f"{name} {symbol}".strip()]
    seen: set[str] = set()
    for query in queries:
        items = _fetch_rss_news(query, limit=10)
        good = [it for it in items if not _CRYPTO_NEWS_JUNK.search(it["title"])]
        if good:
            out: list[dict] = []
            for it in good:
                if it["title"] in seen:
                    continue
                seen.add(it["title"])
                out.append(it)
                if len(out) >= 5:
                    break
            if out:
                return out
    return []


def search_crypto(text: str) -> tuple[str, str, str]:
    """Resolve a typed name/symbol to a CoinGecko id. Returns (id, name, symbol)."""
    q = (text or "").strip()
    if not q:
        raise UnknownAsset("Nothing to search for.")
    ql = q.lower()
    for c in CRYPTO_CATALOG:
        if ql in (c["id"].lower(), c["symbol"].lower(), c["name"].lower()):
            return c["id"], c["name"], c["symbol"]
    for c in CRYPTO_CATALOG:
        if ql == c["symbol"].lower() or c["name"].lower().startswith(ql):
            return c["id"], c["name"], c["symbol"]
    data = _get_json(f"{CG_BASE}/search", {"query": q})
    coins = data.get("coins") or []
    coins = sorted(
        [c for c in coins if c.get("id")],
        key=lambda c: (c.get("market_cap_rank") is None, c.get("market_cap_rank") or 10**9),
    )
    if not coins:
        raise UnknownAsset(f"No coin matches '{q}'.")
    best = coins[0]
    return best["id"], best.get("name") or best["id"], (best.get("symbol") or "").upper()


# ---- stocks -----------------------------------------------------------------
def _normalize_ticker(raw: str) -> str:
    t = (raw or "").strip().upper()
    t = re.sub(r"\s+", "", t)
    t = t.replace("$", "")
    if "." in t:
        base, _, suffix = t.rpartition(".")
        if base and (suffix in EXCHANGE_SUFFIXES or base.isdigit()):
            return f"{base}.{suffix}"  # 7203.T, VOD.L, 0700.HK keep their dot
        return f"{base}-{suffix}"      # BRK.B -> BRK-B (Yahoo's share-class style)
    return t


def search_stock(text: str) -> list[dict]:
    """Search Yahoo Finance by company name or partial ticker. No API key needed."""
    q = (text or "").strip()
    if not q:
        raise UnknownAsset("Nothing to search for.")
    data = _get_json(YAHOO_SEARCH, {"q": q, "quotesCount": "10", "newsCount": "0", "listsCount": "0"})
    preferred = {"EQUITY": 0, "ETF": 1, "INDEX": 2, "MUTUALFUND": 3}
    out: list[dict] = []
    for item in data.get("quotes") or []:
        if not isinstance(item, dict):
            continue
        symbol = (item.get("symbol") or "").strip().upper()
        qtype = (item.get("quoteType") or "").upper()
        if not symbol or qtype not in preferred:
            continue
        out.append({
            "symbol": symbol,
            "name": item.get("longname") or item.get("shortname") or symbol,
            "exchange": _exchange_name(item.get("exchange") or item.get("exchDisp")),
            "type": qtype,
            "rank": preferred[qtype],
        })
    out.sort(key=lambda x: x["rank"])
    return out[:6]


def resolve_stock_query(text: str) -> tuple[str, str]:
    """Company name or partial ticker -> (Yahoo symbol, company name)."""
    q = (text or "").strip()
    if not q:
        raise UnknownAsset("No ticker given.")
    try:
        results = search_stock(q)
    except NetworkError:
        if OFFLINE:
            raise
        results = []
    if results:
        return results[0]["symbol"], results[0]["name"]
    ticker = _normalize_ticker(q)
    if re.search(r"\s", q) or not re.fullmatch(r"[A-Z0-9^][A-Z0-9.\-^=]{0,14}", ticker):
        raise UnknownAsset(f"Couldn't find '{q}'.")
    return ticker, ticker


def _exchange_name(code: Any) -> str:
    if not code:
        return "—"
    code = str(code)
    return EXCHANGE_NAMES.get(code, code)


def _parse_yf_news(raw: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if isinstance(content, dict):
            title = content.get("title") or ""
            provider = (content.get("provider") or {}).get("displayName") or content.get("publisher") or ""
            pub = content.get("pubDate") or content.get("displayTime") or ""
            url = ((content.get("canonicalUrl") or {}).get("url")) or ""
        else:
            title = item.get("title") or ""
            provider = item.get("publisher") or (item.get("provider") or {}).get("displayName") or ""
            pub = item.get("providerPublishTime")
            if isinstance(pub, (int, float)):
                pub = datetime.fromtimestamp(pub, tz=timezone.utc).isoformat()
            url = item.get("link") or ""
        if title:
            out.append({"title": title, "publisher": provider, "date": str(pub or ""), "url": url})
        if len(out) >= 5:
            break
    return out


def _stock_yfinance(ticker: str) -> dict:
    try:
        import logging

        for _name in ("yfinance", "peewee", "urllib3"):
            logging.getLogger(_name).setLevel(logging.CRITICAL)
        import yfinance as yf
    except Exception as exc:  # pragma: no cover
        raise NetworkError("yfinance isn't installed.") from exc
    try:
        t = yf.Ticker(ticker)
        with contextlib.redirect_stderr(io.StringIO()):
            hist = t.history(period="1y", interval="1d", auto_adjust=False)
    except Exception as exc:
        raise NetworkError(f"Yahoo Finance unavailable ({exc.__class__.__name__}).") from exc
    if hist is None or hist.empty or "Close" not in getattr(hist, "columns", []):
        raise UnknownAsset(ticker)
    idx = pd.to_datetime(hist.index)
    try:
        if idx.tz is not None:
            idx = idx.tz_localize(None)
    except Exception:
        idx = pd.to_datetime(hist.index).tz_localize(None)
    idx = idx.normalize()
    raw_close = pd.to_numeric(hist["Close"], errors="coerce")
    # Use split/dividend-adjusted closes for history (returns, RSI, drawdown,
    # charts), but keep raw closes around for the latest price fallback.
    if "Adj Close" in hist.columns:
        hist_close = pd.to_numeric(hist["Adj Close"], errors="coerce")
        if hist_close.notna().sum() == 0:
            hist_close = raw_close
    else:
        hist_close = raw_close
    vol = pd.to_numeric(hist["Volume"], errors="coerce") if "Volume" in hist.columns else pd.Series(np.nan, index=hist.index)
    df = pd.DataFrame({"close": hist_close.values, "volume": vol.values}, index=pd.DatetimeIndex(idx, name="date")).dropna(subset=["close"])
    raw_df = pd.DataFrame({"close": raw_close.values}, index=pd.DatetimeIndex(idx, name="date")).dropna(subset=["close"])
    if df.empty:
        raise UnknownAsset(ticker)
    info: dict = {}
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            info = t.info or {}
    except Exception:
        info = {}
    news: list[dict] = []
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            news = _parse_yf_news(t.news or [])
    except Exception:
        news = []

    price = safe_float(info.get("currentPrice")) or safe_float(info.get("regularMarketPrice"))
    prev_close = safe_float(info.get("previousClose")) or safe_float(info.get("regularMarketPreviousClose"))
    if price is None:
        price = float(raw_df["close"].iloc[-1]) if len(raw_df) else float(df["close"].iloc[-1])
    if prev_close is None and len(raw_df) >= 2:
        prev_close = float(raw_df["close"].iloc[-2])
    dividend_yield = None
    div_rate = safe_float(info.get("dividendRate"))
    if div_rate and price:
        dividend_yield = div_rate / price
    else:
        raw_dy = safe_float(info.get("dividendYield"))
        if raw_dy is not None:
            dividend_yield = raw_dy / 100.0 if raw_dy > 0.25 else raw_dy

    meta = {
        "name": info.get("longName") or info.get("shortName") or ticker,
        "symbol": (info.get("symbol") or ticker).upper(),
        "currency": info.get("currency") or "USD",
        "exchange": _exchange_name(info.get("exchange") or info.get("fullExchangeName")),
        "price": price,
        "prev_close": prev_close,
        "day_high": safe_float(info.get("regularMarketDayHigh")),
        "day_low": safe_float(info.get("regularMarketDayLow")),
        "week52_high": safe_float(info.get("fiftyTwoWeekHigh")),
        "week52_low": safe_float(info.get("fiftyTwoWeekLow")),
        "source": "Yahoo Finance",
        "fundamentals": {
            "market_cap": safe_float(info.get("marketCap")),
            "trailing_pe": safe_float(info.get("trailingPE")),
            "forward_pe": safe_float(info.get("forwardPE")),
            "dividend_yield": dividend_yield,
            "beta": safe_float(info.get("beta")),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "target_mean": safe_float(info.get("targetMeanPrice")),
            "recommendation": info.get("recommendationKey"),
            "avg_volume": safe_float(info.get("averageVolume")),
        },
        "news": news,
    }
    return {"meta": meta, "history": _df_to_payload(df)}


def _stock_yahoo_chart(ticker: str) -> dict:
    if OFFLINE:
        raise NetworkError("Offline mode is on — no internet requests.")
    url = YAHOO_CHART.format(ticker=requests.utils.quote(ticker, safe="=-."))
    try:
        resp = requests.get(url, params={"range": "1y", "interval": "1d", "events": "split"},
                            headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=15)
    except requests.RequestException as exc:
        raise NetworkError(f"Couldn't reach Yahoo Finance ({exc.__class__.__name__}).") from exc
    if resp.status_code == 404:
        raise UnknownAsset(ticker)
    if resp.status_code == 429:
        raise RateLimited("Yahoo Finance is rate-limiting us — try again in a minute.")
    if resp.status_code >= 400:
        raise NetworkError(f"Yahoo Finance returned HTTP {resp.status_code}.")
    try:
        data = resp.json()
        result = data["chart"]["result"][0]
    except Exception as exc:
        raise UnknownAsset(ticker) from exc
    meta_raw = result.get("meta") or {}
    ts = result.get("timestamp") or []
    indicators = result.get("indicators") or {}
    quote = (indicators.get("quote") or [{}])[0]
    closes = quote.get("close") or []
    vols = quote.get("volume") or []
    adj_raw = ((indicators.get("adjclose") or [{}])[0] or {}).get("adjclose") or []
    rows = []
    for i, t in enumerate(ts):
        c = safe_float(closes[i]) if i < len(closes) else None
        if c is None:
            continue
        a = safe_float(adj_raw[i]) if i < len(adj_raw) else None
        v = safe_float(vols[i]) if i < len(vols) else None
        rows.append((pd.Timestamp(t, unit="s").normalize(), a if a is not None else c, c, v))
    if not rows:
        raise UnknownAsset(ticker)
    idx = pd.DatetimeIndex([r[0] for r in rows], name="date")
    df = pd.DataFrame(
        {"close": [r[1] for r in rows], "volume": [r[3] if r[3] is not None else np.nan for r in rows]},
        index=idx,
    ).sort_index()
    df = df[~df.index.duplicated(keep="last")].dropna(subset=["close"])
    raw_df = pd.DataFrame({"close": [r[2] for r in rows]}, index=idx).sort_index()
    raw_df = raw_df[~raw_df.index.duplicated(keep="last")].dropna(subset=["close"])
    price = safe_float(meta_raw.get("regularMarketPrice")) or float(raw_df["close"].iloc[-1])
    # NOTE: for range=1y, Yahoo's chartPreviousClose is the close a YEAR ago, not
    # yesterday's close — so take the previous day from the raw history itself.
    if len(raw_df) >= 2:
        prev_close = float(raw_df["close"].iloc[-2])
    else:
        prev_close = safe_float(meta_raw.get("previousClose")) or safe_float(meta_raw.get("chartPreviousClose"))
    year = raw_df["close"].tail(365)
    meta = {
        "name": meta_raw.get("longName") or meta_raw.get("shortName") or ticker,
        "symbol": (meta_raw.get("symbol") or ticker).upper(),
        "currency": meta_raw.get("currency") or "USD",
        "exchange": _exchange_name(meta_raw.get("fullExchangeName") or meta_raw.get("exchangeName")),
        "price": price,
        "prev_close": prev_close,
        "day_high": safe_float(meta_raw.get("regularMarketDayHigh")),
        "day_low": safe_float(meta_raw.get("regularMarketDayLow")),
        "week52_high": safe_float(meta_raw.get("fiftyTwoWeekHigh")) or float(year.max()),
        "week52_low": safe_float(meta_raw.get("fiftyTwoWeekLow")) or float(year.min()),
        "source": "Yahoo Finance (chart API)",
        "fundamentals": {"avg_volume": safe_float(meta_raw.get("regularMarketVolume"))},
        "news": [],
    }
    return {"meta": meta, "history": _df_to_payload(df)}


def _stock_stooq(ticker: str) -> dict:
    if OFFLINE:
        raise NetworkError("Offline mode is on — no internet requests.")
    if any(ch in ticker for ch in "^=$"):
        raise UnknownAsset(ticker)
    url = STOOQ_CSV.format(ticker=ticker.lower())
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15)
    except requests.RequestException as exc:
        raise NetworkError(f"Couldn't reach Stooq ({exc.__class__.__name__}).") from exc
    if resp.status_code != 200 or "Date," not in resp.text[:80]:
        raise UnknownAsset(ticker)
    try:
        raw = pd.read_csv(io.StringIO(resp.text))
    except Exception as exc:
        raise UnknownAsset(ticker) from exc
    if raw.empty or "Close" not in raw.columns:
        raise UnknownAsset(ticker)
    idx = pd.to_datetime(raw["Date"], errors="coerce").dt.normalize()
    close = pd.to_numeric(raw["Close"], errors="coerce")
    vol = pd.to_numeric(raw["Volume"], errors="coerce") if "Volume" in raw.columns else pd.Series(np.nan, index=raw.index)
    df = pd.DataFrame({"close": close.values, "volume": vol.values}, index=pd.DatetimeIndex(idx, name="date")).dropna(subset=["close"])
    cutoff = pd.Timestamp.now().normalize() - pd.Timedelta(days=370)
    df = df[df.index >= cutoff].sort_index()
    if df.empty:
        raise UnknownAsset(ticker)
    price = float(df["close"].iloc[-1])
    prev_close = float(df["close"].iloc[-2]) if len(df) >= 2 else None
    year = df["close"].tail(365)
    meta = {
        "name": ticker, "symbol": ticker, "currency": "USD", "exchange": "Stooq",
        "price": price, "prev_close": prev_close, "day_high": None, "day_low": None,
        "week52_high": float(year.max()), "week52_low": float(year.min()),
        "source": "Stooq (fallback)", "fundamentals": {}, "news": [],
    }
    return {"meta": meta, "history": _df_to_payload(df)}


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


def fetch_stock(ticker: str, force: bool = False) -> dict:
    raw = ticker
    ticker = _normalize_ticker(ticker)
    if not ticker:
        raise UnknownAsset("No ticker given.")
    key = f"stock_{ticker}"
    cached = _read_cache(key)
    if OFFLINE:
        if cached is not None:
            return _build_stock_asset(cached["data"], _cache_ts(cached))
        raise NetworkError("Offline mode is on and this stock isn't saved yet.")
    if not force and cached is not None and _cache_age(cached) < CACHE_TTL:
        return _build_stock_asset(cached["data"], None)

    candidates = [ticker]
    if "." in ticker:
        candidates.append(ticker.replace(".", "-"))
    errors: list[Exception] = []
    payload: Optional[dict] = None
    for cand in candidates:
        for fetcher in (_stock_yfinance, _stock_yahoo_chart, _stock_stooq):
            try:
                payload = fetcher(cand)
                ticker = cand
                break
            except UnknownAsset as exc:
                errors.append(exc)
            except Exception as exc:  # NetworkError or anything unexpected
                errors.append(exc if isinstance(exc, NetworkError) else NetworkError(str(exc)))
        if payload is not None:
            break
    if payload is not None:
        _write_cache(key, payload)
        return _build_stock_asset(payload, None)
    if cached is not None:
        return _build_stock_asset(cached["data"], _cache_ts(cached))
    if errors and all(isinstance(e, UnknownAsset) for e in errors):
        raise UnknownAsset(f"Couldn't find '{raw}'.")
    if any(isinstance(e, RateLimited) for e in errors):
        raise RateLimited("The data provider is rate-limiting us — try again in a minute.")
    raise NetworkError("Couldn't reach the internet to look that up.")


def load_asset(spec: dict, force: bool = False) -> dict:
    if spec["kind"] == "crypto":
        return fetch_crypto(spec["id"], force=force)
    return fetch_stock(spec["id"], force=force)


def _index_payload(ticker: str, force: bool = False) -> dict:
    def fetcher() -> dict:
        return _stock_yahoo_chart(ticker)

    data, _stale = _cached_call(f"index_{ticker}", fetcher, ttl=300, force=force)
    return data


def fetch_benchmark(kind: str) -> Optional[pd.Series]:
    """Daily closes of the yardstick: Bitcoin for crypto, S&P 500 for stocks."""
    try:
        if kind == "crypto":
            asset = fetch_crypto("bitcoin")
            return asset["history"]["close"]
        payload = _index_payload("^GSPC")
        df = _df_from_payload(payload.get("history") or {})
        return df["close"] if len(df) else None
    except Exception:
        return None


def benchmark_name(kind: str) -> str:
    return "Bitcoin" if kind == "crypto" else "S&P 500"


def benchmark_for(asset: dict) -> Optional[pd.Series]:
    """The yardstick for this asset — none for Bitcoin itself (it IS the crypto yardstick)."""
    if asset.get("kind") == "crypto" and asset.get("id") == "bitcoin":
        return None
    return fetch_benchmark(asset.get("benchmark_kind", "stock"))


# ---- overview, quotes, live ---------------------------------------------------
def _index_quote(ticker: str) -> Optional[dict]:
    try:
        payload = _index_payload(ticker)
        meta = payload.get("meta") or {}
        price = safe_float(meta.get("price"))
        prev = safe_float(meta.get("prev_close"))
        if price is None:
            return None
        return {"price": price, "change_pct": (price / prev - 1.0) if prev else None}
    except Exception:
        return None


def _overview_fetch() -> dict:
    markets = _get_json(
        f"{CG_BASE}/coins/markets",
        {
            "vs_currency": "usd", "order": "market_cap_desc", "per_page": "100",
            "page": "1", "sparkline": "false", "price_change_percentage": "24h,7d",
        },
    )
    rows = []
    for m in markets or []:
        c24 = safe_float(m.get("price_change_percentage_24h"))
        c7 = safe_float(m.get("price_change_percentage_7d_in_currency"))
        if c7 is None:
            c7 = safe_float(m.get("price_change_percentage_7d"))
        rows.append({
            "rank": m.get("market_cap_rank"),
            "id": m.get("id"),
            "symbol": (m.get("symbol") or "").upper(),
            "name": m.get("name") or m.get("id"),
            "price": safe_float(m.get("current_price")),
            "chg24": c24 / 100.0 if c24 is not None else None,
            "chg7": c7 / 100.0 if c7 is not None else None,
            "mcap": safe_float(m.get("market_cap")),
        })
    if not rows:
        raise NetworkError("CoinGecko returned no market data.")
    top10 = rows[:10]
    movers = [r for r in rows if r.get("chg24") is not None]
    gainers = sorted(movers, key=lambda r: r["chg24"], reverse=True)[:5]
    losers = sorted(movers, key=lambda r: r["chg24"])[:5]

    trending: list[dict] = []
    try:
        tr = _get_json(f"{CG_BASE}/search/trending")
        for entry in (tr.get("coins") or [])[:5]:
            item = entry.get("item") or {}
            d = item.get("data") or {}
            chg = ((d.get("price_change_percentage_24h") or {}).get("usd"))
            price_raw = d.get("price")
            price_val = safe_float(price_raw.get("usd")) if isinstance(price_raw, dict) else safe_float(price_raw)
            trending.append({
                "id": item.get("id"), "name": item.get("name"), "symbol": (item.get("symbol") or "").upper(),
                "rank": item.get("market_cap_rank"),
                "price": price_val,
                "chg24": safe_float(chg) / 100.0 if safe_float(chg) is not None else None,
            })
    except Exception:
        trending = []

    fng: Optional[dict] = None
    try:
        fng_raw = _get_json(FNG_URL)
        entry = (fng_raw.get("data") or [{}])[0]
        fng = {"value": int(entry.get("value", 50)), "label": entry.get("value_classification") or "Neutral"}
    except Exception:
        fng = None

    indexes: list[dict] = []
    for sym, label, desc in INDEXES:
        q = _index_quote(sym)
        if q:
            indexes.append({"symbol": sym, "name": label, "desc": desc, **q})

    return {
        "top10": top10,
        "gainers": gainers,
        "losers": losers,
        "trending": trending,
        "fng": fng,
        "indexes": indexes,
        "fetched_at": local_now_str(),
    }


def fetch_overview(force: bool = False) -> tuple[dict, Optional[datetime]]:
    return _cached_call("overview", _overview_fetch, ttl=OVERVIEW_TTL, force=force)


def _crypto_quotes(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not ids:
        return out
    data = _get_json(
        f"{CG_BASE}/coins/markets",
        {"vs_currency": "usd", "ids": ",".join(ids), "price_change_percentage": "24h"},
    )
    for m in data or []:
        c = safe_float(m.get("price_change_percentage_24h"))
        out[m.get("id")] = {
            "price": safe_float(m.get("current_price")),
            "change_pct": c / 100.0 if c is not None else None,
            "name": m.get("name"),
        }
    return out


def _stock_quote_entry(spec: dict) -> dict:
    """One lightweight stock quote (price + today's change), raising on failure."""
    entry = {"spec": spec, "ok": False, "price": None, "change_pct": None, "name": spec.get("name") or spec["id"]}
    data, _stale = _cached_call(f"quote_{spec['id']}", lambda: _stock_yahoo_chart(spec["id"]), ttl=120)
    meta = data.get("meta") or {}
    price = safe_float(meta.get("price"))
    prev = safe_float(meta.get("prev_close"))
    if price is not None:
        entry.update(
            ok=True,
            price=price,
            change_pct=(price / prev - 1.0) if prev else None,
            name=meta.get("name") or entry["name"],
        )
    return entry


def fetch_quotes(specs: list[dict]) -> list[dict]:
    """Lightweight live price + today's change for each spec (watchlist / portfolio).

    Crypto quotes come from one batched CoinGecko call; stock quotes are fetched
    in parallel so a long watchlist loads much faster than one-by-one.
    """
    if not specs:
        return []
    crypto_ids = [s["id"] for s in specs if s["kind"] == "crypto"]
    stock_specs = [s for s in specs if s["kind"] != "crypto"]
    crypto_map: dict[str, dict] = {}
    crypto_error = False
    stock_entries: dict[int, dict] = {}

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(stock_specs) + (1 if crypto_ids else 0)))) as pool:
        crypto_fut = pool.submit(_crypto_quotes, crypto_ids) if crypto_ids else None
        stock_futs = [(i, s, pool.submit(_stock_quote_entry, s)) for i, s in enumerate(specs) if s["kind"] != "crypto"]
        if crypto_fut is not None:
            try:
                crypto_map = crypto_fut.result()
            except Exception:
                crypto_error = True
        for i, _spec, fut in stock_futs:
            try:
                stock_entries[i] = fut.result()
            except Exception:
                stock_entries[i] = {
                    "spec": _spec, "ok": False, "price": None, "change_pct": None,
                    "name": _spec.get("name") or _spec["id"],
                }

    results: list[dict] = []
    for i, spec in enumerate(specs):
        if spec["kind"] != "crypto":
            results.append(stock_entries.get(i) or {"spec": spec, "ok": False, "price": None, "change_pct": None, "name": spec.get("name") or spec["id"]})
            continue
        entry = {"spec": spec, "ok": False, "price": None, "change_pct": None, "name": spec.get("name") or spec["id"]}
        try:
            q = crypto_map.get(spec["id"])
            if q is None and crypto_error:
                cached = _read_cache(f"crypto_{spec['id']}")
                if cached is not None:
                    asset = _build_crypto_asset(spec["id"], cached["data"], _cache_ts(cached))
                    q = {"price": asset["price"], "change_pct": asset["change_pct"], "name": asset["name"]}
            if q:
                entry.update(ok=True, price=q.get("price"), change_pct=q.get("change_pct"), name=q.get("name") or entry["name"])
        except Exception:
            pass
        results.append(entry)
    return results


def fetch_assets_parallel(specs: list[dict], force: bool = False) -> list[dict]:
    """Load full assets concurrently, keeping results in input order.

    The first exception (in input order) is re-raised after all workers finish.
    """
    if not specs:
        return []
    if len(specs) == 1:
        return [load_asset(specs[0], force=force)]
    with ThreadPoolExecutor(max_workers=min(4, len(specs))) as pool:
        futures = [pool.submit(load_asset, spec, force) for spec in specs]
        results: list[Any] = []
        first_error: Optional[BaseException] = None
        for fut in futures:
            try:
                results.append(fut.result())
            except BaseException as exc:  # keep going so other workers finish cleanly
                results.append(None)
                if first_error is None:
                    first_error = exc
    if first_error is not None:
        raise first_error
    return results


def _cached_live_tick(spec: dict) -> Optional[dict]:
    """Build a live-ticker tick from whatever is saved in the cache (offline mode)."""
    kind = spec.get("kind")
    ident = spec.get("id") or ""
    if kind == "crypto":
        key = f"crypto_{ident.lower()}"
    else:
        key = f"stock_{_normalize_ticker(ident)}"
    cached = _read_cache(key)
    if cached is None:
        return None
    try:
        if kind == "crypto":
            asset = _build_crypto_asset(ident.lower(), cached["data"], _cache_ts(cached))
        else:
            asset = _build_stock_asset(cached["data"], _cache_ts(cached))
    except Exception:
        return None
    return {
        "price": asset.get("price"),
        "change_pct": asset.get("change_pct"),
        "day_high": asset.get("day_high"),
        "day_low": asset.get("day_low"),
        "stale": True,
        "stale_at": asset.get("stale_at"),
    }


def fetch_live(spec: dict) -> dict:
    """One fresh price tick for the live ticker. Returns price, change_pct, day_high/low."""
    if OFFLINE:
        tick = _cached_live_tick(spec)
        if tick is None or tick.get("price") is None:
            raise NetworkError("Offline mode is on and there's no saved price for this asset yet.")
        return tick
    if spec["kind"] == "crypto":
        data = _get_json(
            f"{CG_BASE}/simple/price",
            {"ids": spec["id"], "vs_currencies": "usd", "include_24hr_change": "true",
             "include_24hr_vol": "false", "include_last_updated_at": "false"},
        )
        row = data.get(spec["id"]) or {}
        price = safe_float(row.get("usd"))
        chg = safe_float(row.get("usd_24h_change"))
        if price is None:
            raise NetworkError("No price came back for that coin.")
        return {"price": price, "change_pct": chg / 100.0 if chg is not None else None,
                "day_high": None, "day_low": None}
    payload = _stock_yahoo_chart(spec["id"])
    meta = payload.get("meta") or {}
    price = safe_float(meta.get("price"))
    prev = safe_float(meta.get("prev_close"))
    if price is None:
        raise NetworkError("No price came back for that stock.")
    return {"price": price, "change_pct": (price / prev - 1.0) if prev else None,
            "day_high": safe_float(meta.get("day_high")), "day_low": safe_float(meta.get("day_low"))}


# ---------------------------------------------------------------------------
# Currency conversion (rough USD equivalent for non-USD listings)
# ---------------------------------------------------------------------------
FX_TTL = 3600
_USD_PEGGED = {"USD", "USDT", "USDC", "BUSD", "DAI", "TUSD", "FDUSD"}


def _fx_rate_to_usd(currency: Optional[str]) -> Optional[float]:
    """How many USD one unit of `currency` is worth, or None if unavailable.

    Uses Yahoo Finance FX pairs (e.g. EURUSD=X) cached for an hour. In offline
    mode only a saved rate is used. Pence sterling (GBp/GBX) is 1/100 of GBP.
    """
    cur = (currency or "USD").strip()
    upper = cur.upper()
    if upper in _USD_PEGGED:
        return 1.0
    if cur == "GBp" or upper in ("GBX", "GBP-PENCE"):
        gbp = _fx_rate_to_usd("GBP")
        return gbp / 100.0 if gbp is not None else None
    if not re.fullmatch(r"[A-Z]{3}", upper):
        return None
    key = f"fx_{upper}USD"
    if OFFLINE:
        cached = _read_cache(key)
        if cached is None:
            return None
        meta = (cached.get("data") or {}).get("meta") or {}
        rate = safe_float(meta.get("price"))
        return rate if (rate is not None and rate > 0) else None
    try:
        data, _stale = _cached_call(key, lambda: _stock_yahoo_chart(f"{upper}USD=X"), ttl=FX_TTL)
        meta = data.get("meta") or {}
        rate = safe_float(meta.get("price"))
        return rate if (rate is not None and rate > 0) else None
    except Exception:
        return None


def convert_to_usd(amount: Optional[float], currency: Optional[str]) -> Optional[float]:
    """Convert an amount to USD when a rate is available; USD passes through."""
    if amount is None:
        return None
    rate = _fx_rate_to_usd(currency or "USD")
    if rate is None:
        return None
    return amount * rate


# ---------------------------------------------------------------------------
# Persistence: watchlist, paper portfolio, recent lookups
# ---------------------------------------------------------------------------
def _backup_data_file() -> None:
    try:
        if DATA_FILE.exists():
            shutil.copy2(DATA_FILE, DATA_FILE.with_name(DATA_FILE.name + ".bak"))
    except OSError:
        pass


def _clean_spec_entry(entry: Any) -> Optional[dict]:
    if not isinstance(entry, dict):
        return None
    kind = str(entry.get("kind") or "").strip().lower()
    ident = entry.get("id")
    if kind not in ("stock", "crypto") or not isinstance(ident, str) or not ident.strip():
        return None
    ident = ident.strip()
    name = entry.get("name")
    symbol = entry.get("symbol")
    return {
        "kind": kind,
        "id": ident,
        "name": str(name) if name else ident,
        "symbol": str(symbol) if symbol else (ident.upper() if kind == "stock" else ""),
    }


def _clean_alert_entry(entry: Any) -> Optional[dict]:
    """Validate one saved price alert; return a clean copy or None if unusable."""
    if not isinstance(entry, dict):
        return None
    kind = str(entry.get("kind") or "").strip().lower()
    ident = entry.get("id")
    direction = str(entry.get("direction") or "").strip().lower()
    threshold = safe_float(entry.get("threshold"))
    if kind not in ("stock", "crypto") or not isinstance(ident, str) or not ident.strip():
        return None
    if direction not in ALERT_DIRECTIONS or threshold is None or not math.isfinite(threshold) or threshold <= 0:
        return None
    ident = ident.strip()
    alert = {
        "kind": kind,
        "id": ident,
        "name": str(entry.get("name") or ident),
        "symbol": str(entry.get("symbol") or (ident.upper() if kind == "stock" else "")),
        "direction": direction,
        "threshold": float(threshold),
        "created_at": str(entry.get("created_at") or local_now_str()),
    }
    if entry.get("triggered_at"):
        alert["triggered_at"] = str(entry["triggered_at"])
        alert["triggered_price"] = safe_float(entry.get("triggered_price"))
        alert["triggered_note"] = str(entry.get("triggered_note") or "")
    return alert


def load_data() -> dict:
    """Load data.json, migrating older shapes and skipping broken entries.

    Before anything is dropped or reset, the original file is copied to
    data.json.bak so nothing is ever silently lost.
    """
    raw = load_json(DATA_FILE, {})
    needs_backup = False
    if not isinstance(raw, dict):
        needs_backup = True
        raw = {}
    data = dict(raw)

    for field in ("watchlist", "recent"):
        value = data.get(field)
        if not isinstance(value, list):
            if field in data:
                needs_backup = True
            data[field] = []
            continue
        cleaned: list[dict] = []
        seen: set[str] = set()
        for entry in value:
            spec = _clean_spec_entry(entry)
            if spec is None:
                needs_backup = True
                continue
            key = spec_key(spec)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(spec)
        if len(cleaned) != len(value):
            needs_backup = True
        data[field] = cleaned

    portfolio = data.get("portfolio")
    if isinstance(portfolio, list):
        # Very early versions stored the paper portfolio as a plain list.
        needs_backup = True
        migrated: dict[str, dict] = {}
        for entry in portfolio:
            spec = _clean_spec_entry(entry)
            if spec is None or not isinstance(entry, dict):
                continue
            qty = safe_float(entry.get("qty"))
            avg = safe_float(entry.get("avg_cost"))
            if qty is None or avg is None or qty <= 0 or avg <= 0:
                continue
            migrated[spec_key(spec)] = {
                "qty": qty,
                "avg_cost": avg,
                "name": spec["name"],
                "symbol": spec["symbol"],
            }
        portfolio = migrated
    elif isinstance(portfolio, dict):
        cleaned_pf: dict[str, dict] = {}
        for key, holding in portfolio.items():
            if not isinstance(key, str) or ":" not in key or not isinstance(holding, dict):
                needs_backup = True
                continue
            kind, _, ident = key.partition(":")
            if kind not in ("stock", "crypto") or not ident.strip():
                needs_backup = True
                continue
            qty = safe_float(holding.get("qty"))
            avg = safe_float(holding.get("avg_cost"))
            if qty is None or avg is None or qty <= 0 or avg <= 0:
                needs_backup = True
                continue
            cleaned_pf[key] = {
                "qty": qty,
                "avg_cost": avg,
                "name": holding.get("name") or ident,
                "symbol": holding.get("symbol") or (ident.upper() if kind == "stock" else ""),
            }
        if len(cleaned_pf) != len(portfolio):
            needs_backup = True
        portfolio = cleaned_pf
    else:
        if "portfolio" in data:
            needs_backup = True
        portfolio = {}
    data["portfolio"] = portfolio

    alerts = data.get("alerts")
    if not isinstance(alerts, list):
        if "alerts" in data:
            needs_backup = True
        alerts = []
    cleaned_alerts: list[dict] = []
    seen_alerts: set[tuple] = set()
    for entry in alerts:
        alert = _clean_alert_entry(entry)
        if alert is None:
            needs_backup = True
            continue
        sig = (alert["kind"], alert["id"].lower(), alert["direction"], alert["threshold"], alert.get("triggered_at") or "")
        if sig in seen_alerts:
            needs_backup = True
            continue
        seen_alerts.add(sig)
        cleaned_alerts.append(alert)
    if len(cleaned_alerts) != len(alerts):
        needs_backup = True
    data["alerts"] = cleaned_alerts

    history = data.get("portfolio_history")
    if not isinstance(history, dict):
        if "portfolio_history" in data:
            needs_backup = True
        history = {}
    cleaned_history: dict[str, dict] = {}
    for day, snap in history.items():
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not isinstance(snap, dict):
            needs_backup = True
            continue
        value = safe_float(snap.get("value"))
        cost = safe_float(snap.get("cost"))
        if value is None or value < 0 or cost is None or cost < 0:
            needs_backup = True
            continue
        cleaned_history[day] = {"value": value, "cost": cost}
    if len(cleaned_history) > PORTFOLIO_HISTORY_DAYS:
        needs_backup = True
        keep = sorted(cleaned_history)[-PORTFOLIO_HISTORY_DAYS:]
        cleaned_history = {k: cleaned_history[k] for k in keep}
    if len(cleaned_history) != len(history):
        needs_backup = True
    data["portfolio_history"] = cleaned_history

    if needs_backup:
        _backup_data_file()
    return data


def save_data(data: dict) -> None:
    save_json(DATA_FILE, data)


def spec_key(spec: dict) -> str:
    return f"{spec['kind']}:{spec['id']}"


def catalog_spec(kind: str, entry: dict) -> dict:
    return {"kind": kind, "id": entry["id"], "name": entry["name"], "symbol": entry["symbol"]}


def add_recent(spec: dict) -> None:
    data = load_data()
    recent = [r for r in data["recent"] if spec_key(r) != spec_key(spec)]
    recent.insert(0, {"kind": spec["kind"], "id": spec["id"], "name": spec["name"], "symbol": spec["symbol"]})
    data["recent"] = recent[:8]
    save_data(data)


def in_watchlist(spec: dict) -> bool:
    return any(spec_key(w) == spec_key(spec) for w in load_data()["watchlist"])


def toggle_watchlist(spec: dict) -> bool:
    """Add or remove; returns True when the asset is now on the watchlist."""
    data = load_data()
    if any(spec_key(w) == spec_key(spec) for w in data["watchlist"]):
        data["watchlist"] = [w for w in data["watchlist"] if spec_key(w) != spec_key(spec)]
        save_data(data)
        return False
    data["watchlist"].append({"kind": spec["kind"], "id": spec["id"], "name": spec["name"], "symbol": spec["symbol"]})
    save_data(data)
    return True


# ---- Price alerts -----------------------------------------------------------
def describe_alert(alert: dict) -> str:
    """Plain-English one-liner for a price alert."""
    name = alert.get("name") or alert.get("id") or "?"
    sym = alert.get("symbol") or ""
    label = f"{name} ({sym})" if sym and sym != name else name
    direction = alert.get("direction")
    threshold = safe_float(alert.get("threshold")) or 0.0
    if direction == "above":
        return f"{label} above {fmt_price(threshold)}"
    if direction == "below":
        return f"{label} below {fmt_price(threshold)}"
    if direction == "up":
        return f"{label} up {threshold:g}% today"
    if direction == "down":
        return f"{label} down {threshold:g}% today"
    return label


def evaluate_alert(alert: dict, price: Optional[float], change_pct: Optional[float]) -> bool:
    """True when the alert's condition is met by this price / daily change.

    `above`/`below` compare the price to the threshold; `up`/`down` compare
    today's percentage move (threshold is a percent, e.g. 5 means 5%).
    Already-triggered alerts never fire again.
    """
    if alert.get("triggered_at"):
        return False
    threshold = safe_float(alert.get("threshold"))
    if threshold is None:
        return False
    direction = alert.get("direction")
    if direction == "above":
        return price is not None and price >= threshold
    if direction == "below":
        return price is not None and price <= threshold
    if direction == "up":
        return change_pct is not None and change_pct * 100.0 >= threshold
    if direction == "down":
        return change_pct is not None and change_pct * 100.0 <= -threshold
    return False


def add_alert(spec: dict, direction: str, threshold: float) -> dict:
    """Save a new price alert for a stock or coin."""
    direction = (direction or "").strip().lower()
    if direction not in ALERT_DIRECTIONS:
        raise ValueError(f"direction must be one of {', '.join(ALERT_DIRECTIONS)}")
    if threshold is None or not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("threshold must be a number greater than zero")
    alert = {
        "kind": spec["kind"],
        "id": spec["id"],
        "name": spec.get("name") or spec["id"],
        "symbol": spec.get("symbol") or (spec["id"].upper() if spec["kind"] == "stock" else ""),
        "direction": direction,
        "threshold": float(threshold),
        "created_at": local_now_str(),
    }
    data = load_data()
    data["alerts"].append(alert)
    save_data(data)
    return alert


def remove_alert(index: int) -> Optional[dict]:
    """Remove the alert at 1-based position `index`; returns it or None."""
    data = load_data()
    alerts = data.get("alerts") or []
    if index < 1 or index > len(alerts):
        return None
    removed = alerts.pop(index - 1)
    data["alerts"] = alerts
    save_data(data)
    return removed


def _active_alert_specs(alerts: list[dict]) -> list[dict]:
    specs: list[dict] = []
    seen: set[str] = set()
    for alert in alerts:
        if alert.get("triggered_at"):
            continue
        key = spec_key(alert)
        if key in seen:
            continue
        seen.add(key)
        specs.append({
            "kind": alert["kind"], "id": alert["id"],
            "name": alert.get("name") or alert["id"], "symbol": alert.get("symbol") or "",
        })
    return specs


def check_alerts(quotes_by_key: Optional[dict[str, dict]] = None) -> list[dict]:
    """Evaluate active alerts and mark any that just triggered.

    Pass `quotes_by_key` (spec_key -> quote) to reuse prices a view already
    fetched; otherwise the needed quotes are fetched now. Returns the alerts
    that triggered during this check.
    """
    data = load_data()
    alerts = data.get("alerts") or []
    active = [a for a in alerts if not a.get("triggered_at")]
    if not active:
        return []
    if quotes_by_key is None:
        quotes = fetch_quotes(_active_alert_specs(active))
        quotes_by_key = {spec_key(q["spec"]): q for q in quotes if isinstance(q, dict) and q.get("spec")}
    triggered: list[dict] = []
    changed = False
    for alert in alerts:
        if alert.get("triggered_at"):
            continue
        quote = quotes_by_key.get(spec_key(alert))
        if not quote or not quote.get("ok"):
            continue
        price = safe_float(quote.get("price"))
        chg = safe_float(quote.get("change_pct"))
        if evaluate_alert(alert, price, chg):
            alert["triggered_at"] = local_now_str()
            alert["triggered_price"] = price
            alert["triggered_note"] = describe_alert(alert)
            changed = True
            triggered.append(dict(alert))
    if changed:
        save_data(data)
    return triggered


# ---- Portfolio value history ------------------------------------------------
def record_portfolio_snapshot(value: Optional[float], cost: Optional[float], when: Optional[date] = None) -> bool:
    """Save one portfolio value snapshot per day for the history sparkline."""
    if value is None or not math.isfinite(value) or value <= 0:
        return False
    data = load_data()
    history = dict(data.get("portfolio_history") or {})
    day = (when or date.today()).isoformat()
    history[day] = {"value": round(float(value), 4), "cost": round(float(cost or 0.0), 4)}
    keep = sorted(history)[-PORTFOLIO_HISTORY_DAYS:]
    data["portfolio_history"] = {k: history[k] for k in keep}
    save_data(data)
    return True


def portfolio_history_stats(history: Optional[dict]) -> dict:
    """Summarise saved daily snapshots: first/last value, change and sparkline points."""
    rows: list[tuple[str, float]] = []
    for day in sorted(history or {}):
        snap = (history or {}).get(day)
        if not isinstance(snap, dict):
            continue
        value = safe_float(snap.get("value"))
        if value is not None:
            rows.append((day, value))
    if not rows:
        return {
            "days": 0, "points": [], "dates": [], "first_date": None, "last_date": None,
            "first_value": None, "last_value": None, "change": None, "change_pct": None,
        }
    first_day, first_value = rows[0]
    last_day, last_value = rows[-1]
    change = last_value - first_value
    pct = (last_value / first_value - 1.0) if first_value > 0 else None
    return {
        "days": len(rows),
        "points": [r[1] for r in rows],
        "dates": [r[0] for r in rows],
        "first_date": first_day,
        "last_date": last_day,
        "first_value": first_value,
        "last_value": last_value,
        "change": change,
        "change_pct": pct,
    }


# ---- CSV import / export ------------------------------------------------------
WATCHLIST_CSV_FIELDS = ["kind", "id", "name", "symbol"]
PORTFOLIO_CSV_FIELDS = ["kind", "id", "name", "symbol", "qty", "avg_cost"]


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict]]:
    with path.open("r", newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("That CSV file is empty.")
        headers = [str(h or "").strip().lower() for h in reader.fieldnames]
        rows: list[dict] = []
        for raw in reader:
            row = {}
            for orig, norm in zip(reader.fieldnames, headers):
                row[norm] = str(raw.get(orig) or "").strip()
            rows.append(row)
    return headers, rows


def export_watchlist_csv(path: Any) -> tuple[Path, int]:
    """Write the watchlist to CSV; returns (path, number of assets)."""
    data = load_data()
    wl = data.get("watchlist") or []
    out = Path(str(path)).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=WATCHLIST_CSV_FIELDS)
        writer.writeheader()
        for spec in wl:
            writer.writerow({k: spec.get(k, "") for k in WATCHLIST_CSV_FIELDS})
    return out, len(wl)


def import_watchlist_csv(path: Any) -> tuple[int, int]:
    """Merge assets from a CSV into the watchlist; returns (added, skipped)."""
    src = Path(str(path)).expanduser()
    if not src.exists():
        raise FileNotFoundError(f"No file at {src}")
    headers, rows = _read_csv_rows(src)
    if "kind" not in headers or "id" not in headers:
        raise ValueError("Watchlist CSV needs columns: kind, id, name, symbol")
    data = load_data()
    wl = data.setdefault("watchlist", [])
    existing = {spec_key(s) for s in wl}
    added = skipped = 0
    for row in rows:
        spec = _clean_spec_entry(row)
        if spec is None:
            skipped += 1
            continue
        key = spec_key(spec)
        if key in existing:
            skipped += 1
            continue
        wl.append(spec)
        existing.add(key)
        added += 1
    if added:
        save_data(data)
    return added, skipped


def export_portfolio_csv(path: Any) -> tuple[Path, int]:
    """Write paper holdings to CSV; returns (path, number of holdings)."""
    data = load_data()
    pf = data.get("portfolio") or {}
    out = Path(str(path)).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PORTFOLIO_CSV_FIELDS)
        writer.writeheader()
        for key, h in pf.items():
            kind, _, ident = key.partition(":")
            writer.writerow({
                "kind": kind,
                "id": ident,
                "name": h.get("name") or ident,
                "symbol": h.get("symbol") or "",
                "qty": h.get("qty", ""),
                "avg_cost": h.get("avg_cost", ""),
            })
    return out, len(pf)


def import_portfolio_csv(path: Any) -> tuple[int, int, int]:
    """Merge holdings from a CSV into the paper portfolio; returns (added, updated, skipped)."""
    src = Path(str(path)).expanduser()
    if not src.exists():
        raise FileNotFoundError(f"No file at {src}")
    headers, rows = _read_csv_rows(src)
    if not {"kind", "id", "qty", "avg_cost"}.issubset(set(headers)):
        raise ValueError("Portfolio CSV needs columns: kind, id, name, symbol, qty, avg_cost")
    data = load_data()
    pf = data.setdefault("portfolio", {})
    added = updated = skipped = 0
    for row in rows:
        spec = _clean_spec_entry(row)
        qty = safe_float(row.get("qty"))
        avg = safe_float(row.get("avg_cost"))
        if spec is None or qty is None or avg is None or qty <= 0 or avg <= 0:
            skipped += 1
            continue
        key = spec_key(spec)
        if key in pf:
            updated += 1
        else:
            added += 1
        pf[key] = {"qty": qty, "avg_cost": avg, "name": spec["name"], "symbol": spec["symbol"]}
    if added or updated:
        save_data(data)
    return added, updated, skipped


# ---------------------------------------------------------------------------
# Analysis engine (NumPy + pandas + SciPy)
# ---------------------------------------------------------------------------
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

def colored_sparkline(values: Iterable[float]) -> Text:
    """Rich sparkline coloured point-by-point by its move from the prior close."""
    vals = np.asarray(list(values), dtype=float)
    vals = vals[np.isfinite(vals)]
    result = Text()
    if vals.size == 0:
        return result
    lo, hi = float(vals.min()), float(vals.max())
    blocks = "▁▂▃▄▅▆▇█"
    if hi - lo < 1e-12:
        indexes = [3] * vals.size
    else:
        indexes = np.round((vals - lo) / (hi - lo) * (len(blocks) - 1)).astype(int)
    for i, value in enumerate(vals):
        style = "dim" if i == 0 or value == vals[i - 1] else ("bold green" if value > vals[i - 1] else "bold red")
        result.append(blocks[int(indexes[i])], style=style)
    return result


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


def analyze(asset: dict, bench: Optional[pd.Series] = None) -> dict:
    closes = asset["history"]["close"].astype(float)
    price = safe_float(asset.get("price")) or (float(closes.iloc[-1]) if len(closes) else None)
    kind = asset.get("kind", "stock")
    daily = closes.pct_change().dropna()

    returns = {days: period_return(closes, days) for days in (7, 30, 90, 365)}
    bench_returns: dict[int, Optional[float]] = {days: None for days in (7, 30, 90, 365)}
    if bench is not None and len(bench) >= 2:
        bench_returns = {days: period_return(bench, days) for days in (7, 30, 90, 365)}

    sma50 = safe_float(closes.tail(50).mean()) if len(closes) >= 50 else None
    sma200 = safe_float(closes.tail(200).mean()) if len(closes) >= 200 else None
    if sma50 is not None and sma200 is not None:
        cross = "golden" if sma50 > sma200 else "death"
    else:
        cross = None

    _slope, slope_pct, slope_label = slope_stats(closes)
    rsi = compute_rsi(closes)
    rsi_label, rsi_text = rsi_zone(rsi)
    macd = compute_macd(closes)
    boll = compute_bollinger(closes, price)

    ann_factor = math.sqrt(365.0 if kind == "crypto" else 252.0)
    vol_ann = safe_float(daily.std() * ann_factor) if len(daily) >= 5 else None
    avg_swing = safe_float(daily.abs().mean()) if len(daily) else None
    best_day = safe_float(daily.max()) if len(daily) else None
    worst_day = safe_float(daily.min()) if len(daily) else None
    if len(closes):
        running_max = closes.cummax()
        dd = closes / running_max - 1.0
        max_dd = safe_float(dd.min())
        current_dd = safe_float(dd.iloc[-1])
    else:
        max_dd, current_dd = None, None
    var95 = None
    if len(daily) >= 10:
        sd = safe_float(daily.std())
        mu_d = safe_float(daily.mean())
        if sd is not None and mu_d is not None:
            var95 = float(sps.norm.ppf(0.05, loc=mu_d, scale=sd))
    skew = safe_float(sps.skew(daily)) if len(daily) >= 20 else None
    beta = compute_beta(closes, bench) if kind == "stock" else None
    mc = monte_carlo(closes, price)

    tail30 = closes.tail(30)
    spark = sparkline(tail30.to_numpy(dtype=float))
    spark_low = safe_float(tail30.min()) if len(tail30) else None
    spark_high = safe_float(tail30.max()) if len(tail30) else None

    last10 = []
    tail10 = asset["history"].tail(10)
    prev_val = None
    for i in range(len(tail10)):
        d = tail10.index[i]
        c = float(tail10["close"].iloc[i])
        if i == 0 and len(asset["history"]) > 10:
            prev_val = float(asset["history"]["close"].iloc[-11])
        chg = (c / prev_val - 1.0) if prev_val else None
        last10.append({"date": d.strftime("%b %d, %Y"), "close": c, "change": chg})
        prev_val = c

    m = {
        "returns": returns,
        "bench_returns": bench_returns,
        "sma50": sma50,
        "sma200": sma200,
        "cross": cross,
        "slope_pct": slope_pct,
        "slope_label": slope_label,
        "rsi": rsi,
        "rsi_label": rsi_label,
        "rsi_text": rsi_text,
        "macd": macd[0] if macd else None,
        "macd_signal": macd[1] if macd else None,
        "macd_hist": macd[2] if macd else None,
        "boll": boll,
        "vol_ann": vol_ann,
        "vol_bucket": vol_bucket(vol_ann, kind),
        "avg_swing": avg_swing,
        "best_day": best_day,
        "worst_day": worst_day,
        "max_dd": max_dd,
        "current_dd": current_dd,
        "var95": var95,
        "skew": skew,
        "beta": beta,
        "monte_carlo": mc,
        "sparkline": spark,
        "spark_low": spark_low,
        "spark_high": spark_high,
        "last10": last10,
    }
    m["summary"] = build_summary(asset, m)
    return m


def build_summary(asset: dict, m: dict) -> str:
    """Deterministic plain-English paragraph built from the numbers above."""
    name = asset.get("name") or asset.get("symbol") or "It"
    kind = asset.get("kind", "stock")
    bench_label = benchmark_name(kind)
    sentences: list[str] = []

    chg = asset.get("change_pct")
    price = asset.get("price")
    if chg is None or price is None:
        sentences.append(f"{name} last traded around {fmt_price(price)}.")
    elif chg > 0.0005:
        sentences.append(f"{name} is at {fmt_price(price)}, up {fmt_pct(chg, signed=False)} today.")
    elif chg < -0.0005:
        sentences.append(f"{name} is at {fmt_price(price)}, down {abs(chg) * 100:.2f}% today.")
    else:
        sentences.append(f"{name} is at {fmt_price(price)}, roughly flat today.")

    trend_bits: list[str] = []
    sma50 = m.get("sma50")
    if sma50 is not None:
        above = price > sma50 if price is not None else False
        trend_bits.append(f"the price is {'above' if above else 'below'} its 50-day average ({fmt_price(sma50)})")
    rsi = m.get("rsi")
    if rsi is not None:
        zone = m.get("rsi_label")
        if zone == "overbought":
            trend_bits.append(f"its RSI 'how hot is it' gauge is {rsi:.0f} — overheated, so a pause or pullback wouldn't be surprising")
        elif zone == "oversold":
            trend_bits.append(f"its RSI 'how hot is it' gauge is {rsi:.0f} — washed out, so a bounce wouldn't be surprising")
        else:
            trend_bits.append(f"its RSI 'how hot is it' gauge is {rsi:.0f} — in the neutral middle")
    if trend_bits:
        sentences.append("On the chart, " + ", and ".join(trend_bits) + ".")

    ret30 = m["returns"].get(30)
    ret1y = m["returns"].get(365)
    perf_bits: list[str] = []
    if ret30 is not None:
        perf_bits.append(f"{'gained' if ret30 >= 0 else 'lost'} {abs(ret30) * 100:.1f}% over the last 30 days")
    if ret1y is not None:
        perf_bits.append(f"{'gained' if ret1y >= 0 else 'lost'} {abs(ret1y) * 100:.1f}% over a year")
    if perf_bits:
        sentences.append("It has " + " and ".join(perf_bits) + ".")

    risk_bits: list[str] = []
    vol = m.get("vol_ann")
    if vol is not None:
        risk_bits.append(f"it has been {m.get('vol_bucket')} (about {vol * 100:.0f}% swings a year)")
    max_dd = m.get("max_dd")
    if max_dd is not None and max_dd < -0.01:
        risk_bits.append(f"at its worst this year it dropped {abs(max_dd) * 100:.1f}% from a peak")
    if risk_bits:
        sentences.append("Risk-wise, " + " and ".join(risk_bits) + ".")

    b1y = m["bench_returns"].get(365)
    if ret1y is not None and b1y is not None:
        diff = ret1y - b1y
        verb = "beat" if diff >= 0 else "trailed"
        bench_phrase = "Bitcoin" if kind == "crypto" else f"the {bench_label}"
        sentences.append(
            f"Over the past year it {verb} {bench_phrase} by {abs(diff) * 100:.1f} percentage points "
            f"({fmt_pct(ret1y)} vs {fmt_pct(b1y)})."
        )
    return " ".join(sentences)


# ---------------------------------------------------------------------------
# Rendering: report, charts, text export, HTML export
# ---------------------------------------------------------------------------
import html as _html
from rich.markup import escape as _resc


def _rule(console: Console, title: str) -> None:
    console.print()
    console.print(Rule(Text(title, style="bold"), style="dim", align="left"))


def range_bar(price: Optional[float], low: Optional[float], high: Optional[float], width: int = 26) -> str:
    if price is None or low is None or high is None or high <= low:
        return "─" * width
    pos = clamp((price - low) / (high - low), 0.0, 1.0)
    idx = int(round(pos * (width - 1)))
    return "─" * idx + "●" + "─" * (width - 1 - idx)


def plot_chart(closes: Iterable[float], width: int = 62, height: int = 11, title: str = "") -> str:
    """Draw each price move as a green, red, or neutral braille segment."""
    try:
        import plotext as plt
    except Exception:
        return ""
    try:
        vals = [float(v) for v in closes]
        if len(vals) < 2:
            return ""
        plt.clf()
        xs = list(range(len(vals)))
        # Plot each adjacent pair independently so a reversal changes colour
        # exactly at the turning point instead of colouring the whole series
        # from its first-to-last return.
        for i in range(1, len(vals)):
            previous, current = vals[i - 1], vals[i]
            segment_color = "green" if current > previous else "red" if current < previous else "white"
            plt.plot(xs[i - 1:i + 1], vals[i - 1:i + 1], color=segment_color, marker="braille")
        plt.title(title)
        plt.plotsize(max(30, width), height)
        plt.theme("dark")
        return plt.build().replace("\x1b[48;5;0m", "")
    except Exception:
        return ""


def plot_chart_lines(
    lines: list[list[float]],
    colors: list[str],
    width: int = 62,
    height: int = 13,
    title: str = "",
) -> str:
    """Multi-line plotext chart (used by Compare). Returns an ANSI string."""
    try:
        import plotext as plt
    except Exception:
        return ""
    try:
        plt.clf()
        for vals, color in zip(lines, colors):
            if len(vals) < 2:
                continue
            plt.plot(list(range(len(vals))), [float(v) for v in vals], color=color, marker="braille")
        if title:
            plt.title(title)
        plt.plotsize(max(30, width), height)
        plt.theme("dark")
        return plt.build().replace("\x1b[48;5;0m", "")
    except Exception:
        return ""


def _fmt_news_date(raw: Any) -> str:
    if not raw:
        return ""
    s = str(raw)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except Exception:
        return s[:10]


def _fundamental_rows(asset: dict, m: dict) -> list[tuple[str, str]]:
    kind = asset.get("kind", "stock")
    f = asset.get("fundamentals") or {}
    price = asset.get("price")
    rows: list[tuple[str, str]] = []
    if kind == "stock":
        if f.get("market_cap") is not None:
            rows.append(("Market cap", f"{fmt_big(f['market_cap'])}  (total value of all shares)"))
        if f.get("trailing_pe") is not None:
            rows.append(("P/E (trailing)", f"{f['trailing_pe']:.1f}  (price ÷ last year's profit per share)"))
        if f.get("forward_pe") is not None:
            rows.append(("P/E (forward)", f"{f['forward_pe']:.1f}  (price ÷ next year's expected profit)"))
        if f.get("dividend_yield") is not None:
            rows.append(("Dividend yield", fmt_pct(f["dividend_yield"], signed=False) + " a year in cash"))
        if f.get("sector"):
            rows.append(("Sector", str(f["sector"])))
        if f.get("industry"):
            rows.append(("Industry", str(f["industry"])))
        if f.get("target_mean") is not None and price:
            upside = f["target_mean"] / price - 1.0
            rows.append(("Analyst target", f"{fmt_price(f['target_mean'])}  ({upside * 100:+.1f}% vs today, average of analysts)"))
        if f.get("recommendation"):
            rows.append(("Analyst consensus", str(f["recommendation"]).capitalize()))
        if f.get("avg_volume") is not None:
            rows.append(("Average volume", fmt_supply(f["avg_volume"]) + " shares a day"))
    else:
        if f.get("market_cap") is not None:
            rows.append(("Market cap", fmt_big(f["market_cap"])))
        if f.get("rank") is not None:
            rows.append(("Rank", f"#{f['rank']} by market cap"))
        if f.get("volume_24h") is not None:
            rows.append(("24h trading volume", fmt_big(f["volume_24h"])))
        if f.get("circulating") is not None:
            rows.append(("Circulating supply", fmt_supply(f["circulating"])))
        if f.get("max_supply") is not None:
            rows.append(("Max supply", fmt_supply(f["max_supply"])))
        if f.get("ath") is not None:
            chg = f.get("ath_change_pct")
            note = f"  ({chg * 100:+.1f}% from it)" if chg is not None else ""
            rows.append(("All-time high", f"{fmt_price(f['ath'])}{note}"))
    return rows


def _clear_windows_console_buffer() -> bool:
    """Clear the native Windows console buffer; False means use the ANSI fallback."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class COORD(ctypes.Structure):
            _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

        class SMALL_RECT(ctypes.Structure):
            _fields_ = [
                ("Left", wintypes.SHORT), ("Top", wintypes.SHORT),
                ("Right", wintypes.SHORT), ("Bottom", wintypes.SHORT),
            ]

        class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
            _fields_ = [
                ("dwSize", COORD),
                ("dwCursorPosition", COORD),
                ("wAttributes", wintypes.WORD),
                ("srWindow", SMALL_RECT),
                ("dwMaximumWindowSize", COORD),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetConsoleScreenBufferInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(CONSOLE_SCREEN_BUFFER_INFO)
        ]
        kernel32.GetConsoleScreenBufferInfo.restype = wintypes.BOOL
        kernel32.FillConsoleOutputCharacterW.argtypes = [
            wintypes.HANDLE, wintypes.WCHAR, wintypes.DWORD, COORD,
            ctypes.POINTER(wintypes.DWORD)
        ]
        kernel32.FillConsoleOutputCharacterW.restype = wintypes.BOOL
        kernel32.FillConsoleOutputAttribute.argtypes = [
            wintypes.HANDLE, wintypes.WORD, wintypes.DWORD, COORD,
            ctypes.POINTER(wintypes.DWORD)
        ]
        kernel32.FillConsoleOutputAttribute.restype = wintypes.BOOL
        kernel32.SetConsoleCursorPosition.argtypes = [wintypes.HANDLE, COORD]
        kernel32.SetConsoleCursorPosition.restype = wintypes.BOOL

        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        info = CONSOLE_SCREEN_BUFFER_INFO()
        if not handle or handle == wintypes.HANDLE(-1).value:
            return False
        if not kernel32.GetConsoleScreenBufferInfo(handle, ctypes.byref(info)):
            return False

        cells = int(info.dwSize.X) * int(info.dwSize.Y)
        written = wintypes.DWORD()
        origin = COORD(0, 0)
        if not kernel32.FillConsoleOutputCharacterW(
            handle, " ", cells, origin, ctypes.byref(written)
        ):
            return False
        if not kernel32.FillConsoleOutputAttribute(
            handle, info.wAttributes, cells, origin, ctypes.byref(written)
        ):
            return False
        if not kernel32.SetConsoleCursorPosition(handle, origin):
            return False
        return True
    except Exception:
        return False


def _clear_terminal_buffer(console: Console) -> None:
    """Clear visible output and scrollback, falling back to ANSI if Win32 is unavailable."""
    f = console.file
    if f is None or not hasattr(f, "isatty") or not f.isatty():
        return

    # The native Win32 calls clear the console's screen buffer, but Windows
    # Terminal and other terminal hosts may keep a separate scrollback history.
    # Always send VT clear-scrollback as well so each new launch starts clean.
    if os.name == "nt":
        _clear_windows_console_buffer()

    f.write("\x1b[3J\x1b[2J\x1b[H")
    f.flush()

def _clear_startup_screen(console: Console) -> None:
    """Hide previous shell output once, then keep the normal scrollable terminal."""
    try:
        _clear_terminal_buffer(console)
    except Exception:
        pass


def _clear_screen(console: Console) -> None:
    """Clear the terminal before a new report, preserving the normal screen buffer."""
    try:
        _clear_terminal_buffer(console)
    except Exception:
        pass


def render_report(asset: dict, m: dict, console: Console, *, show_chart: bool = True) -> None:
    _clear_screen(console)
    name = asset.get("name") or asset.get("symbol") or "?"
    sym = asset.get("symbol") or ""
    kind = asset.get("kind", "stock")
    kind_label = "Crypto" if kind == "crypto" else "Stock"
    currency = asset.get("currency") or "USD"
    bench_label = benchmark_name(kind)
    width = min(console.width, 100)
    price = safe_float(asset.get("price"))

    # ---- header panel ----
    head = Text()
    head.append(f"{name} ({sym})", style="bold")
    head.append(f"  ·  {kind_label}  ·  {currency}  ·  {asset.get('exchange') or '—'}", style="dim")
    if in_watchlist({"kind": kind, "id": asset.get("id")}):
        head.append("  ·  ★ Watchlist", style="yellow")
    sub = Text(
        f"Fetched {asset.get('fetched_at', '')}  ·  Source: {asset.get('source', '')}  ·  {market_status()['short']}",
        style="dim",
    )
    body = Text.assemble(head, "\n", sub)
    if asset.get("stale"):
        body.append("\n")
        body.append(f"OFFLINE — showing cached data from {asset.get('stale_at') or 'earlier'}", style="bold yellow")
    console.print(Panel(body, box=box.ROUNDED, border_style="cyan", padding=(0, 1), width=width))

    # ---- QUICK LOOK ----
    _rule(console, "QUICK LOOK")
    line = Text("  Price now   ")
    line.append(fmt_price(price), style="bold")
    line.append("   ")
    line.append_text(change_text(asset.get("change_pct"), arrow=True))
    line.append(" today", style="dim")
    console.print(line)
    if currency.upper() != "USD" and price is not None:
        usd_price = convert_to_usd(price, currency)
        if usd_price is not None:
            console.print(Text(f"  ≈ ${usd_price:,.2f} USD at today's exchange rate", style="dim"))
    dh, dl = safe_float(asset.get("day_high")), safe_float(asset.get("day_low"))
    if dh is not None and dl is not None:
        console.print(Text(f"  Day range   {fmt_price(dl)} – {fmt_price(dh)}"))
    w52h, w52l = safe_float(asset.get("week52_high")), safe_float(asset.get("week52_low"))
    if w52h is not None and w52l is not None and price is not None:
        below = price / w52h - 1.0 if w52h else None
        if below is not None and below < -0.001:
            where = f"{abs(below) * 100:.1f}% below its 52-week high"
        else:
            where = "at its 52-week high"
        row = Text("  52-week     ")
        row.append(fmt_price(w52l), style="dim")
        row.append(" ")
        row.append(range_bar(price, w52l, w52h), style="cyan")
        row.append(" ")
        row.append(fmt_price(w52h), style="dim")
        row.append(f"   ({where})", style="dim")
        console.print(row)

    # ---- PERFORMANCE ----
    _rule(console, f"PERFORMANCE  (vs {bench_label})")
    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
    table.add_column("Period")
    table.add_column("This asset", justify="right")
    table.add_column(bench_label, justify="right")
    table.add_column("Difference", justify="right")
    for label, days in (("7 days", 7), ("30 days", 30), ("90 days", 90), ("1 year", 365)):
        r = m["returns"].get(days)
        b = m["bench_returns"].get(days)
        diff = (r - b) if (r is not None and b is not None) else None
        table.add_row(label, change_text(r), change_text(b), Text(fmt_pts(diff), style=change_style(diff)))
    console.print(table)
    if kind == "crypto" and asset.get("id") == "bitcoin":
        console.print(Text("  Bitcoin is the yardstick for crypto, so there's nothing else to compare it against here.", style="dim"))

    # ---- TREND ----
    _rule(console, "TREND")
    if m["sma50"] is not None and price is not None:
        above = price > m["sma50"]
        t = Text("  • Price is ")
        t.append("above" if above else "below", style="green" if above else "red")
        t.append(f" its 50-day average ({fmt_price(m['sma50'])}) — recent trend is {'up' if above else 'down'}.")
        console.print(t)
    else:
        console.print(Text("  • Not enough history yet for a 50-day average.", style="dim"))
    if m["sma50"] is not None and m["sma200"] is not None:
        golden = m["cross"] == "golden"
        t = Text("  • The 50-day average is ")
        t.append("above" if golden else "below", style="green" if golden else "red")
        if golden:
            t.append(f" the 200-day ({fmt_price(m['sma200'])}) — a 'golden cross' setup, usually a long-term uptrend.")
        else:
            t.append(f" the 200-day ({fmt_price(m['sma200'])}) — a 'death cross' setup, usually a long-term downtrend.")
        console.print(t)
    elif m["sma200"] is None:
        console.print(Text("  • Less than a year of history — no 200-day average yet.", style="dim"))
    if m["slope_pct"] is not None:
        t = Text("  • 30-day slope: ")
        style = "green" if m["slope_pct"] > 0.5 else ("red" if m["slope_pct"] < -0.5 else "dim")
        t.append(f"{m['slope_label']} ({m['slope_pct']:+.1f}% pace)", style=style)
        console.print(t)
    if m["rsi"] is not None:
        zone_style = "yellow" if m["rsi_label"] in ("overbought", "oversold") else ""
        t = Text(f"  • RSI (14): {m['rsi']:.0f} — ")
        t.append(m["rsi_text"] + ".", style=zone_style)
        console.print(t)
    if m["macd"] is not None:
        bullish = m["macd"] >= m["macd_signal"]
        t = Text("  • MACD: ")
        t.append("above" if bullish else "below", style="green" if bullish else "red")
        t.append(f" its signal line — short-term momentum is {'positive' if bullish else 'negative'}.")
        console.print(t)
    boll = m.get("boll")
    if boll:
        pctb = boll["pctb"] * 100.0
        if pctb >= 80:
            desc = "near the upper band — stretched to the high side"
        elif pctb <= 20:
            desc = "near the lower band — stretched to the low side"
        else:
            desc = "in the middle of its range"
        console.print(Text(f"  • Bollinger bands: {desc} ({pctb:.0f}% of the band)."))

    # ---- RISK ----
    _rule(console, "RISK")
    if m["vol_ann"] is not None:
        console.print(Text(f"  • Volatility: {m['vol_ann'] * 100:.1f}% a year — {m['vol_bucket']}"))
    if m["avg_swing"] is not None:
        console.print(Text(f"  • Average daily swing: {m['avg_swing'] * 100:.2f}%"))
    if m["best_day"] is not None and m["worst_day"] is not None:
        t = Text("  • Best day in a year: ")
        t.append(fmt_pct(m["best_day"]), style="green")
        t.append("   Worst day: ")
        t.append(fmt_pct(m["worst_day"]), style="red")
        console.print(t)
    if m["max_dd"] is not None:
        t = Text("  • Worst fall from a peak: ")
        t.append(fmt_pct(m["max_dd"]), style="red")
        cur_dd = m["current_dd"]
        if cur_dd is not None and cur_dd < -0.001:
            t.append(f"   Now {abs(cur_dd) * 100:.1f}% below its high")
        else:
            t.append("   Now at its high", style="green")
        console.print(t)
    if m["var95"] is not None:
        console.print(Text(f"  • On a bad day (1 in 20), a drop of about {abs(m['var95']) * 100:.1f}% is normal for it"))
    if m["beta"] is not None:
        b = m["beta"]
        if b > 1.1:
            desc = "moves more than the market"
        elif b < 0.9:
            desc = "moves less than the market"
        else:
            desc = "moves roughly in line with the market"
        console.print(Text(f"  • Beta vs {bench_label}: {b:.2f} — {desc}"))
    if m["skew"] is not None and abs(m["skew"]) >= 0.3:
        desc = "big drops are a bit more common than big jumps" if m["skew"] < 0 else "big jumps are a bit more common than big drops"
        console.print(Text(f"  • Skew: {desc}"))

    # ---- FUNDAMENTALS ----
    _rule(console, "FUNDAMENTALS")
    rows = _fundamental_rows(asset, m)
    if rows:
        grid = Table.grid(padding=(0, 3))
        grid.add_column(style="dim", no_wrap=True)
        grid.add_column()
        for label, value in rows:
            grid.add_row(label, value)
        console.print(grid)
    else:
        console.print(Text("  No fundamentals available from this source.", style="dim"))

    # ---- NEWS ----
    news = asset.get("news") or []
    if news:
        _rule(console, "NEWS")
        for i, item in enumerate(news[:3], 1):
            console.print(Text.assemble(f"  {i}. ", Text(str(item.get("title", "")), style="bold")))
            meta_bits = [str(b) for b in (item.get("publisher"), _fmt_news_date(item.get("date"))) if b]
            if meta_bits:
                console.print(Text("     " + " · ".join(meta_bits), style="dim"))

    # ---- CHART ----
    if show_chart and len(asset["history"]) >= 2:
        _rule(console, "CHART")
        closes = asset["history"]["close"]
        tail = closes.tail(60)
        chart = plot_chart(
            tail.tolist(), width=min(64, console.width - 6), height=11,
            title=f"{sym} — last 60 days",
        )
        if chart:
            console.print(Text.from_ansi(chart))
            legend = Text("  ")
            legend.append("━ Rising", style="bold green")
            legend.append("   ")
            legend.append("━ Falling", style="bold red")
            legend.append("   ")
            legend.append("━ Unchanged", style="dim")
            console.print(legend)
        if m.get("sparkline"):
            row = Text("  Last 30 days  ")
            row.append_text(colored_sparkline(closes.tail(30).tolist()))
            row.append(f"   low {fmt_price(m.get('spark_low'))} → high {fmt_price(m.get('spark_high'))}", style="dim")
            console.print(row)

    # ---- MONTE CARLO ----
    mc = m.get("monte_carlo")
    if mc:
        _rule(console, "POSSIBLE 30-DAY RANGE  (simulation, not a forecast)")
        t = Text("  Bad case (10%)  ")
        t.append(fmt_price(mc["p10"]), style="red")
        t.append(f" {fmt_pct(mc['pct10'])}     ")
        t.append("Middle  ", style="dim")
        t.append(fmt_price(mc["p50"]), style="bold")
        t.append(f" {fmt_pct(mc['pct50'])}     ")
        t.append("Good case (90%)  ", style="dim")
        t.append(fmt_price(mc["p90"]), style="green")
        t.append(f" {fmt_pct(mc['pct90'])}")
        console.print(t)
        console.print(Text(
            f"  If the last year's ups and downs repeat for 30 more days, {mc['sims']:,} random paths land in this range 80% of the time.",
            style="dim",
        ))

    # ---- LAST 10 DAYS ----
    _rule(console, "LAST 10 DAYS")
    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
    table.add_column("Date")
    table.add_column("Close", justify="right")
    table.add_column("Change", justify="right")
    for row in m["last10"]:
        table.add_row(row["date"], fmt_price(row["close"]), change_text(row["change"]))
    console.print(table)

    console.print()
    console.print(Text(DISCLAIMER, style="dim"))


def report_to_text(asset: dict, m: dict) -> str:
    c = make_text_console()
    render_report(asset, m, c)
    return c.export_text()


# ---- HTML report --------------------------------------------------------------
def _svg_price_chart(closes: pd.Series, labels: list[str], positive: bool, width: int = 860, height: int = 260) -> str:
    vals = np.asarray(closes, dtype=float)
    if vals.size < 2:
        return ""
    lo, hi = float(vals.min()), float(vals.max())
    pad = (hi - lo) * 0.07 or max(abs(hi) * 0.02, 1.0)
    lo -= pad
    hi += pad
    n = vals.size
    left, right, top, bottom = 66, 18, 16, 30
    pw, ph = width - left - right, height - top - bottom
    xs = np.linspace(left, width - right, n)
    ys = top + (hi - vals) / (hi - lo) * ph
    color = "#3fb950" if positive else "#f85149"
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area = (
        f"M {xs[0]:.1f} {height - bottom:.1f} "
        + " ".join(f"L {x:.1f} {y:.1f}" for x, y in zip(xs, ys))
        + f" L {xs[-1]:.1f} {height - bottom:.1f} Z"
    )
    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="Price chart" xmlns="http://www.w3.org/2000/svg">',
        f'<defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{color}" stop-opacity="0.35"/>'
        f'<stop offset="100%" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>',
    ]
    for i in range(5):
        gy = top + ph * i / 4
        gv = hi - (hi - lo) * i / 4
        parts.append(f'<line x1="{left}" y1="{gy:.1f}" x2="{width - right}" y2="{gy:.1f}" stroke="#30363d" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{gy + 4:.1f}" fill="#8b949e" font-size="11" text-anchor="end">{_html.escape(fmt_price(gv))}</text>')
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        idx = int(round(frac * (n - 1)))
        parts.append(f'<text x="{xs[idx]:.1f}" y="{height - 8}" fill="#8b949e" font-size="11" text-anchor="middle">{_html.escape(labels[idx])}</text>')
    parts.append(f'<path d="{area}" fill="url(#fill)"/>')
    parts.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    parts.append(f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="4" fill="{color}"/>')
    parts.append("</svg>")
    return "".join(parts)


def _pct_span(frac: Optional[float], signed: bool = True, digits: int = 2) -> str:
    cls = "up" if (frac is not None and frac > 0.0005) else ("down" if (frac is not None and frac < -0.0005) else "flat")
    arrow = f"{arrow_for(frac)} " if signed else ""
    return f'<span class="{cls}">{arrow}{_html.escape(fmt_pct(frac, signed=signed, digits=digits))}</span>'


def _plain_trend_lines(asset: dict, m: dict) -> list[str]:
    lines: list[str] = []
    price = safe_float(asset.get("price"))
    if m["sma50"] is not None and price is not None:
        above = price > m["sma50"]
        lines.append(f"Price is {'above' if above else 'below'} its 50-day average ({fmt_price(m['sma50'])}) — recent trend is {'up' if above else 'down'}.")
    else:
        lines.append("Not enough history yet for a 50-day average.")
    if m["sma50"] is not None and m["sma200"] is not None:
        golden = m["cross"] == "golden"
        lines.append(
            f"The 50-day average is {'above' if golden else 'below'} the 200-day ({fmt_price(m['sma200'])}) — "
            + ("a 'golden cross' setup, usually a long-term uptrend." if golden else "a 'death cross' setup, usually a long-term downtrend.")
        )
    if m["slope_pct"] is not None:
        lines.append(f"30-day slope: {m['slope_label']} ({m['slope_pct']:+.1f}% pace).")
    if m["rsi"] is not None:
        lines.append(f"RSI (14): {m['rsi']:.0f} — {m['rsi_text']}.")
    if m["macd"] is not None:
        bullish = m["macd"] >= m["macd_signal"]
        lines.append(f"MACD: {'above' if bullish else 'below'} its signal line — short-term momentum is {'positive' if bullish else 'negative'}.")
    if m.get("boll"):
        pctb = m["boll"]["pctb"] * 100.0
        desc = "near the upper band — stretched to the high side" if pctb >= 80 else ("near the lower band — stretched to the low side" if pctb <= 20 else "in the middle of its range")
        lines.append(f"Bollinger bands: {desc} ({pctb:.0f}% of the band).")
    return lines


def _plain_risk_lines(asset: dict, m: dict) -> list[str]:
    kind = asset.get("kind", "stock")
    lines: list[str] = []
    if m["vol_ann"] is not None:
        lines.append(f"Volatility: {m['vol_ann'] * 100:.1f}% a year — {m['vol_bucket']}.")
    if m["avg_swing"] is not None:
        lines.append(f"Average daily swing: {m['avg_swing'] * 100:.2f}%.")
    if m["best_day"] is not None and m["worst_day"] is not None:
        lines.append(f"Best day in a year: {fmt_pct(m['best_day'])} · worst day: {fmt_pct(m['worst_day'])}.")
    if m["max_dd"] is not None:
        cur_dd = m.get("current_dd")
        tail = f" Now {abs(cur_dd) * 100:.1f}% below its high." if (cur_dd is not None and cur_dd < -0.001) else " Now at its high."
        lines.append(f"Worst fall from a peak: {fmt_pct(m['max_dd'])}.{tail}")
    if m["var95"] is not None:
        lines.append(f"On a bad day (1 in 20), a drop of about {abs(m['var95']) * 100:.1f}% is normal for it.")
    if m["beta"] is not None:
        b = m["beta"]
        desc = "moves more than the market" if b > 1.1 else ("moves less than the market" if b < 0.9 else "moves roughly in line with the market")
        lines.append(f"Beta vs {benchmark_name(kind)}: {b:.2f} — {desc}.")
    if m["skew"] is not None and abs(m["skew"]) >= 0.3:
        lines.append("Skew: " + ("big drops are a bit more common than big jumps." if m["skew"] < 0 else "big jumps are a bit more common than big drops."))
    return lines


def build_html(asset: dict, m: dict) -> str:
    kind = asset.get("kind", "stock")
    bench_label = benchmark_name(kind)
    name = asset.get("name") or asset.get("symbol") or "?"
    sym = asset.get("symbol") or ""
    kind_label = "Crypto" if kind == "crypto" else "Stock"
    price = safe_float(asset.get("price"))
    chg = asset.get("change_pct")
    hist = asset["history"]
    chart_slice = hist.tail(250)
    labels = [d.strftime("%b %d") for d in chart_slice.index]
    positive = float(hist["close"].iloc[-1]) >= float(hist["close"].iloc[max(0, len(hist) - 250)])
    svg = _svg_price_chart(chart_slice["close"], labels, positive)

    cards = [
        ("Price now", f"{fmt_price(price)}", f"{_pct_span(chg)} today"),
        ("52-week range", f"{fmt_price(asset.get('week52_low'))} – {fmt_price(asset.get('week52_high'))}", f"{range_bar(price, safe_float(asset.get('week52_low')), safe_float(asset.get('week52_high')), 20)}"),
        ("30 days", fmt_pct(m["returns"].get(30)), f"vs {bench_label} {fmt_pts((m['returns'].get(30) - m['bench_returns'].get(30)) if (m['returns'].get(30) is not None and m['bench_returns'].get(30) is not None) else None)}"),
        ("1 year", fmt_pct(m["returns"].get(365)), f"vs {bench_label} {fmt_pts((m['returns'].get(365) - m['bench_returns'].get(365)) if (m['returns'].get(365) is not None and m['bench_returns'].get(365) is not None) else None)}"),
        ("Volatility", f"{m['vol_ann'] * 100:.1f}%" if m["vol_ann"] is not None else "n/a", f"{m['vol_bucket']} — yearly swings"),
        ("RSI (14)", f"{m['rsi']:.0f}" if m["rsi"] is not None else "n/a", m["rsi_label"]),
        ("Worst fall", fmt_pct(m["max_dd"]) if m["max_dd"] is not None else "n/a", "from a peak this year"),
        ("Bad day (1 in 20)", fmt_pct(m["var95"]) if m["var95"] is not None else "n/a", "normal one-day drop"),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="k">{_html.escape(k)}</div><div class="v">{v}</div><div class="s">{_html.escape(s) if not s.startswith("<span") and not s.startswith("─") else s}</div></div>'
        for k, v, s in cards
    )

    perf_rows = ""
    for label, days in (("7 days", 7), ("30 days", 30), ("90 days", 90), ("1 year", 365)):
        r = m["returns"].get(days)
        b = m["bench_returns"].get(days)
        diff = (r - b) if (r is not None and b is not None) else None
        perf_rows += (
            f"<tr><td>{label}</td><td class='num'>{_pct_span(r)}</td>"
            f"<td class='num'>{_pct_span(b)}</td><td class='num'>{_pct_span(diff, digits=1).replace('%', ' pts')}</td></tr>"
        )

    trend_html = "".join(f"<li>{_html.escape(x)}</li>" for x in _plain_trend_lines(asset, m))
    risk_html = "".join(f"<li>{_html.escape(x)}</li>" for x in _plain_risk_lines(asset, m))
    fund_rows = _fundamental_rows(asset, m)
    fund_html = "".join(f"<tr><td>{_html.escape(k)}</td><td>{_html.escape(v)}</td></tr>" for k, v in fund_rows) or '<tr><td colspan="2">No fundamentals available from this source.</td></tr>'

    news_html = ""
    if asset.get("news"):
        items = "".join(
            f"<li><strong>{_html.escape(str(n.get('title', '')))}</strong><br><span class='muted'>{_html.escape(' · '.join(str(x) for x in (n.get('publisher'), _fmt_news_date(n.get('date'))) if x))}</span></li>"
            for n in asset["news"][:3]
        )
        news_html = f'<h2>News</h2><ul class="news">{items}</ul>'

    last_rows = "".join(
        f"<tr><td>{_html.escape(r['date'])}</td><td class='num'>{fmt_price(r['close'])}</td><td class='num'>{_pct_span(r['change'])}</td></tr>"
        for r in m["last10"]
    )

    mc = m.get("monte_carlo")
    mc_html = ""
    if mc:
        mc_html = (
            '<h2>Possible 30-day range <span class="muted">(simulation, not a forecast)</span></h2>'
            '<div class="mc">'
            f'<div><span class="muted">Bad case (10%)</span><br><span class="down">{fmt_price(mc["p10"])} ({fmt_pct(mc["pct10"])})</span></div>'
            f'<div><span class="muted">Middle</span><br><strong>{fmt_price(mc["p50"])} ({fmt_pct(mc["pct50"])})</strong></div>'
            f'<div><span class="muted">Good case (90%)</span><br><span class="up">{fmt_price(mc["p90"])} ({fmt_pct(mc["pct90"])})</span></div>'
            '</div>'
        )

    stale_banner = ""
    if asset.get("stale"):
        stale_banner = f'<div class="banner">OFFLINE — showing cached data from {_html.escape(str(asset.get("stale_at") or "earlier"))}</div>'

    title = f"{name} ({sym}) — StockCrypto report"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_html.escape(title)}</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #0d1117; color: #e6edf3; font: 15px/1.55 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
  .wrap {{ max-width: 1020px; margin: 0 auto; padding: 28px 20px 48px; }}
  header {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin-bottom: 6px; }}
  h1 {{ font-size: 28px; margin: 0; letter-spacing: -0.02em; }}
  .sym {{ color: #8b949e; font-size: 18px; }}
  .pill {{ background: #1f6feb33; color: #79c0ff; border: 1px solid #1f6feb66; padding: 2px 10px; border-radius: 999px; font-size: 12px; }}
  .pill.gold {{ background: #d2992233; color: #e3b341; border-color: #d2992266; }}
  .sub {{ color: #8b949e; font-size: 13px; margin-bottom: 18px; }}
  .banner {{ background: #d2992222; border: 1px solid #d2992266; color: #e3b341; padding: 10px 14px; border-radius: 10px; margin-bottom: 16px; }}
  .hero {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 14px; margin: 10px 0 20px; }}
  .hero .price {{ font-size: 40px; font-weight: 700; letter-spacing: -0.02em; }}
  .hero .chg {{ font-size: 18px; font-weight: 600; }}
  .up {{ color: #3fb950; }} .down {{ color: #f85149; }} .flat {{ color: #8b949e; }}
  .muted {{ color: #8b949e; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap: 12px; margin: 18px 0 26px; }}
  .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 14px 16px; }}
  .card .k {{ color: #8b949e; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; }}
  .card .v {{ font-size: 20px; font-weight: 650; margin: 4px 0 2px; word-break: break-word; }}
  .card .s {{ color: #8b949e; font-size: 12.5px; }}
  h2 {{ font-size: 13px; text-transform: uppercase; letter-spacing: .09em; color: #8b949e; margin: 30px 0 10px; font-weight: 700; }}
  .chart {{ background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 12px 8px 4px; }}
  table {{ width: 100%; border-collapse: collapse; background: #161b22; border: 1px solid #30363d; border-radius: 12px; overflow: hidden; }}
  th, td {{ padding: 9px 14px; border-bottom: 1px solid #21262d; text-align: left; font-size: 14px; }}
  th {{ color: #8b949e; font-weight: 600; font-size: 12px; text-transform: uppercase; letter-spacing: .06em; }}
  tr:last-child td {{ border-bottom: none; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  ul {{ margin: 0; padding-left: 20px; }}
  li {{ margin: 6px 0; }}
  .news li {{ margin: 10px 0; }}
  .mc {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 14px 16px; }}
  footer {{ margin-top: 28px; color: #8b949e; font-size: 12.5px; border-top: 1px solid #21262d; padding-top: 14px; }}
  .two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 22px; }}
  @media (max-width: 760px) {{ .two {{ grid-template-columns: 1fr; }} .hero .price {{ font-size: 32px; }} }}
</style>
</head>
<body>
<div class="wrap">
  {stale_banner}
  <header>
    <h1>{_html.escape(name)} <span class="sym">({_html.escape(sym)})</span></h1>
    <span class="pill">{kind_label}</span>
    <span class="pill">{_html.escape(str(asset.get('currency') or 'USD'))}</span>
    <span class="pill">{_html.escape(str(asset.get('exchange') or '—'))}</span>
  </header>
  <div class="sub">Fetched {_html.escape(str(asset.get('fetched_at', '')))} · Source: {_html.escape(str(asset.get('source', '')))}</div>

  <div class="hero">
    <div class="price">{fmt_price(price)}</div>
    <div class="chg">{_pct_span(chg)} <span class="muted" style="font-weight:400">today</span></div>
    <div class="muted">52-week range: {fmt_price(asset.get('week52_low'))} – {fmt_price(asset.get('week52_high'))}</div>
  </div>

  <div class="cards">{cards_html}</div>

  <h2>Price — last {len(chart_slice)} trading days</h2>
  <div class="chart">{svg}</div>

  <h2>Performance vs {_html.escape(bench_label)}</h2>
  <table>
    <thead><tr><th>Period</th><th class="num">This asset</th><th class="num">{_html.escape(bench_label)}</th><th class="num">Difference</th></tr></thead>
    <tbody>{perf_rows}</tbody>
  </table>

  <div class="two">
    <div><h2>Trend</h2><ul>{trend_html}</ul></div>
    <div><h2>Risk</h2><ul>{risk_html}</ul></div>
  </div>

  <h2>Fundamentals</h2>
  <table><tbody>{fund_html}</tbody></table>

  {news_html}

  {mc_html}

  <h2>Last 10 days</h2>
  <table>
    <thead><tr><th>Date</th><th class="num">Close</th><th class="num">Change</th></tr></thead>
    <tbody>{last_rows}</tbody>
  </table>

  <footer>
    {_html.escape(DISCLAIMER)} Data: {_html.escape(str(asset.get('source', '')))}. Generated by {APP_NAME} {VERSION} on {datetime.now().strftime('%Y-%m-%d %H:%M')}.
  </footer>
</div>
</body>
</html>
"""


def save_report(asset: dict, m: dict, kind: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = slugify(f"{asset.get('name', '')}-{asset.get('symbol', '')}")
    stamp = datetime.now().strftime("%Y-%m-%d")
    if kind == "txt":
        path = REPORTS_DIR / f"{slug}-{stamp}.txt"
        path.write_text(report_to_text(asset, m), encoding="utf-8")
    elif kind == "html":
        path = REPORTS_DIR / f"{slug}-{stamp}.html"
        path.write_text(build_html(asset, m), encoding="utf-8")
    else:
        path = REPORTS_DIR / f"{slug}-history.csv"
        df = asset["history"].copy()
        df.index.name = "date"
        df.to_csv(path, float_format="%.6f")
    return path


# ---------------------------------------------------------------------------
# Feature views: Market overview, Compare, Watchlist, Portfolio, Live ticker,
# Glossary, About
# ---------------------------------------------------------------------------
class _Quit(Exception):
    """User chose to quit the app from a nested menu."""


def spec_from_asset(asset: dict) -> dict:
    return {
        "kind": asset.get("kind", "stock"),
        "id": asset.get("id") or asset.get("symbol") or "",
        "name": asset.get("name") or asset.get("symbol") or asset.get("id") or "",
        "symbol": asset.get("symbol") or "",
    }


def resolve_spec(spec: dict) -> dict:
    """Fill in a real id/name/symbol for custom lookups typed into the picker."""
    kind = spec.get("kind")
    if not spec.get("query") and spec.get("id"):
        return {
            "kind": kind,
            "id": spec["id"],
            "name": spec.get("name") or spec["id"],
            "symbol": spec.get("symbol") or "",
        }
    q = (spec.get("query") or spec.get("id") or "").strip()
    if kind == "crypto":
        cid, name, symbol = search_crypto(q)
        return {"kind": "crypto", "id": cid, "name": name, "symbol": symbol}
    if spec.get("id") and not re.search(r"\s", q):
        # A ticker typed into the picker — fetch_stock will confirm it exists.
        ticker = _normalize_ticker(spec["id"])
        if not ticker:
            raise UnknownAsset("No ticker given.")
        return {"kind": "stock", "id": ticker, "name": spec.get("name") or ticker, "symbol": ticker}
    # Company name (e.g. "Coca Cola") — ask Yahoo's search which ticker it is.
    symbol, name = resolve_stock_query(q)
    return {"kind": "stock", "id": symbol, "name": name or spec.get("name") or symbol, "symbol": symbol}


@contextlib.contextmanager
def spinner(console: Console, message: str):
    if console.is_terminal and sys.stdout.isatty():
        with console.status(Text(message, style="cyan"), spinner="dots"):
            yield
    else:
        yield


# ---- Market overview --------------------------------------------------------
def _coin_label(name: Any, symbol: Any) -> str:
    n = str(name or "").strip()
    s = str(symbol or "").strip()
    if not s or s.lower() == n.lower():
        return n or s
    return f"{n} ({s})"


def _mover_panel(title: str, rows: list[dict], color_title: str) -> Panel:
    grid = Table.grid(padding=(0, 1))
    grid.add_column(no_wrap=True)
    grid.add_column(justify="right", no_wrap=True)
    grid.add_column(justify="right", no_wrap=True)
    for r in rows:
        chg = r.get("chg24")
        grid.add_row(
            _coin_label(r.get("name"), r.get("symbol")),
            Text(fmt_price(r.get("price")), style="dim"),
            Text(fmt_pct(chg), style="bold green" if (chg or 0) >= 0 else "bold red"),
        )
    if not rows:
        grid.add_row(Text("No data", style="dim"), "", "")
    return Panel(grid, title=title, title_align="left", border_style=color_title, box=box.ROUNDED, padding=(0, 1))


def render_overview(data: dict, console: Console) -> None:
    fetched = data.get("fetched_at") or local_now_str()
    body = Text.assemble(
        Text("Market overview", style="bold"),
        "\n",
        Text(
            f"Fetched {fetched}  ·  Sources: CoinGecko · alternative.me · Yahoo Finance  ·  {market_status()['short']}",
            style="dim",
        ),
    )
    if data.get("stale"):
        body.append("\n")
        body.append(f"OFFLINE — showing cached data from {data.get('stale_at') or 'earlier'}", style="bold yellow")
    console.print(Panel(body, box=box.ROUNDED, border_style="cyan", padding=(0, 1)))

    _rule(console, "CRYPTO TOP 10  (by market cap)")
    t = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
    t.add_column("#", justify="right", style="dim")
    t.add_column("Coin")
    t.add_column("Price", justify="right")
    t.add_column("24h", justify="right")
    t.add_column("7d", justify="right")
    t.add_column("Market cap", justify="right")
    for i, r in enumerate(data.get("top10") or [], 1):
        t.add_row(
            str(r.get("rank") or i),
            _coin_label(r.get("name"), r.get("symbol")),
            fmt_price(r.get("price")),
            change_text(r.get("chg24")),
            change_text(r.get("chg7")),
            fmt_big(r.get("mcap")),
        )
    console.print(t)

    _rule(console, "BIGGEST MOVERS  (among the top 100 coins, last 24h)")
    gainers = _mover_panel("Top gainers", data.get("gainers") or [], "green")
    losers = _mover_panel("Top losers", data.get("losers") or [], "red")
    if console.width >= 96:
        console.print(Columns([gainers, losers], equal=True, expand=True))
    else:
        console.print(gainers)
        console.print(losers)

    trending = data.get("trending") or []
    if trending:
        _rule(console, "TRENDING  (most searched on CoinGecko right now)")
        tt = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
        tt.add_column("Coin")
        tt.add_column("Rank", justify="right")
        tt.add_column("Price", justify="right")
        tt.add_column("24h", justify="right")
        for r in trending:
            rank = f"#{r.get('rank')}" if r.get("rank") else "—"
            tt.add_row(
                _coin_label(r.get("name"), r.get("symbol")),
                rank,
                fmt_price(r.get("price")),
                change_text(r.get("chg24")),
            )
        console.print(tt)

    _rule(console, "FEAR & GREED  (crypto investor mood)")
    fng = data.get("fng")
    if fng:
        v = int(clamp(float(fng.get("value", 50)), 0, 100))
        label = fng.get("label") or "Neutral"
        filled = int(round(v / 100 * 24))
        if v <= 25:
            gstyle = "bold red"
        elif v <= 45:
            gstyle = "red"
        elif v <= 55:
            gstyle = "yellow"
        elif v <= 75:
            gstyle = "green"
        else:
            gstyle = "bold green"
        gauge = Text("  ")
        gauge.append("█" * filled, style=gstyle)
        gauge.append("░" * (24 - filled), style="dim")
        gauge.append(f"  {v}/100  ", style="bold")
        gauge.append(str(label), style=gstyle)
        console.print(gauge)
        if v <= 25:
            meaning = "Investors are very scared — extreme fear has often shown up near market lows."
        elif v <= 45:
            meaning = "Investors are nervous. Caution is in the air."
        elif v <= 55:
            meaning = "Investors are unsure — neither fearful nor greedy."
        elif v <= 75:
            meaning = "Investors are feeling confident and greedy."
        else:
            meaning = "Investors are extremely greedy — that has often come before pullbacks."
        console.print(Text(f"  {meaning}", style="dim"))
    else:
        console.print(Text("  Fear & Greed data isn't available right now.", style="dim"))

    _rule(console, "BIG STOCK INDEXES  (today)")
    indexes = data.get("indexes") or []
    if indexes:
        it = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
        it.add_column("Index")
        it.add_column("What it is", style="dim")
        it.add_column("Value", justify="right")
        it.add_column("Today", justify="right")
        for r in indexes:
            it.add_row(
                r.get("name") or r.get("symbol"),
                r.get("desc") or "",
                fmt_num(r.get("price"), 2),
                change_text(r.get("change_pct")),
            )
        console.print(it)
        console.print(Text("  VIX is the 'fear gauge': when it jumps, investors expect bumpier markets.", style="dim"))
    else:
        console.print(Text("  Index data isn't available right now.", style="dim"))

    console.print()
    console.print(Text(DISCLAIMER, style="dim"))


# ---- Compare ----------------------------------------------------------------
def compare_assets(a: dict, b: dict) -> dict:
    ca = a["history"]["close"].astype(float)
    cb = b["history"]["close"].astype(float)
    ma = analyze(a, None)
    mb = analyze(b, None)
    rets: dict[str, tuple[Optional[float], Optional[float]]] = {}
    for label, days in (("7d", 7), ("30d", 30), ("90d", 90), ("1y", 365)):
        rets[label] = (period_return(ca, days), period_return(cb, days))
    rets["ytd"] = (ytd_return(ca), ytd_return(cb))
    corr: Optional[float] = None
    both = pd.DataFrame({"a": ca, "b": cb}).dropna()
    if len(both) >= 10:
        ra = both["a"].pct_change().dropna()
        rb = both["b"].pct_change().dropna()
        if len(ra) >= 5 and float(ra.std()) > 0 and float(rb.std()) > 0:
            corr = safe_float(np.corrcoef(ra.to_numpy(), rb.to_numpy())[0, 1])
    norm_a: list[float] = []
    norm_b: list[float] = []
    if len(both) >= 2:
        tail = both.tail(365)
        base_a, base_b = float(tail["a"].iloc[0]), float(tail["b"].iloc[0])
        if base_a > 0 and base_b > 0:
            norm_a = (tail["a"] / base_a * 100.0).tolist()
            norm_b = (tail["b"] / base_b * 100.0).tolist()
    res = {
        "returns": rets,
        "vol_a": ma["vol_ann"],
        "vol_b": mb["vol_ann"],
        "dd_a": ma["max_dd"],
        "dd_b": mb["max_dd"],
        "rsi_a": ma["rsi"],
        "rsi_b": mb["rsi"],
        "rsi_zone_a": ma["rsi_label"],
        "rsi_zone_b": mb["rsi_label"],
        "slope_label_a": ma["slope_label"],
        "slope_label_b": mb["slope_label"],
        "corr": corr,
        "norm_a": norm_a,
        "norm_b": norm_b,
    }
    res["verdict"] = compare_verdict(a, b, res)
    return res


def compare_verdict(a: dict, b: dict, res: dict) -> str:
    an = a.get("name") or a.get("symbol") or "A"
    bn = b.get("name") or b.get("symbol") or "B"
    sentences: list[str] = []
    r1a, r1b = res["returns"].get("1y", (None, None))
    if r1a is not None and r1b is not None:
        diff = r1a - r1b
        if abs(diff) < 0.005:
            sentences.append(
                f"Over the past year {an} and {bn} ended up almost neck and neck ({fmt_pct(r1a)} vs {fmt_pct(r1b)})."
            )
        else:
            win, lose = (an, bn) if diff > 0 else (bn, an)
            sentences.append(
                f"Over the past year {win} came out ahead of {lose} by {abs(diff) * 100:.1f} percentage points "
                f"({fmt_pct(r1a)} vs {fmt_pct(r1b)})."
            )
    r30a, r30b = res["returns"].get("30d", (None, None))
    if r30a is not None and r30b is not None:
        if r30a > r30b + 0.005:
            sentences.append(
                f"Lately {an} has held up better, {fmt_pct(r30a)} over 30 days versus {fmt_pct(r30b)} for {bn}."
            )
        elif r30b > r30a + 0.005:
            sentences.append(
                f"Lately {bn} has held up better, {fmt_pct(r30b)} over 30 days versus {fmt_pct(r30a)} for {an}."
            )
    va, vb = res.get("vol_a"), res.get("vol_b")
    if va is not None and vb is not None:
        calmer, jumpier = (an, bn) if va < vb else (bn, an)
        sentences.append(
            f"{calmer} has been the steadier ride ({min(va, vb) * 100:.0f}% yearly swings vs "
            f"{max(va, vb) * 100:.0f}% for {jumpier})."
        )
    da, db = res.get("dd_a"), res.get("dd_b")
    if da is not None and db is not None and min(da, db) < -0.02:
        sentences.append(f"Their worst drops this year: {an} {fmt_pct(da)}, {bn} {fmt_pct(db)}.")
    c = res.get("corr")
    if c is not None:
        if c >= 0.7:
            rel = "they tend to move together, so holding both adds less variety than you might think"
        elif c >= 0.3:
            rel = "they are somewhat related but not joined at the hip"
        elif c > -0.3:
            rel = "they mostly march to their own beat, so pairing them spreads risk"
        else:
            rel = "they often move in opposite directions, which can smooth out a portfolio"
        sentences.append(f"Daily correlation is {c:+.2f} — {rel}.")
    sentences.append("Past performance doesn't predict the future — this is a comparison, not a recommendation.")
    return " ".join(sentences)


def _rsi_cell(rsi: Optional[float], zone: Optional[str] = None) -> Text:
    if rsi is None:
        return Text("n/a", style="dim")
    style = "bold yellow" if zone in ("overbought", "oversold") else ""
    label = f"{rsi:.0f}" + (f" — {zone}" if zone else "")
    return Text(label, style=style)


def render_compare(a: dict, b: dict, res: dict, console: Console) -> None:
    an, bn = a.get("name") or "?", b.get("name") or "?"
    asym, bsym = a.get("symbol") or "", b.get("symbol") or ""
    akl = "Crypto" if a.get("kind") == "crypto" else "Stock"
    bkl = "Crypto" if b.get("kind") == "crypto" else "Stock"
    width = min(console.width, 100)
    head = Text(f"{an} ({asym})  vs  {bn} ({bsym})", style="bold")
    sub = Text(f"{akl} vs {bkl}  ·  compared {local_now_str()}", style="dim")
    console.print(
        Panel(Text.assemble(head, "\n", sub), box=box.ROUNDED, border_style="cyan", padding=(0, 1), width=width)
    )

    _rule(console, "GROWTH OF $100  (last year, both starting at $100)")
    if res["norm_a"] and res["norm_b"]:
        chart = plot_chart_lines(
            [res["norm_a"], res["norm_b"]],
            ["cyan", "yellow"],
            width=min(64, console.width - 6),
            height=13,
        )
        if chart:
            console.print(Text.from_ansi(chart))
        r1 = res["returns"].get("1y", (None, None))
        legend = Text("  ")
        legend.append(f"● {an} ({fmt_pct(r1[0])})", style="bold cyan")
        legend.append("     ")
        legend.append(f"● {bn} ({fmt_pct(r1[1])})", style="bold yellow")
        console.print(legend)
    else:
        console.print(Text("  Not enough overlapping history to draw the chart.", style="dim"))

    _rule(console, "HEAD TO HEAD")
    t = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
    t.add_column("Metric")
    t.add_column(f"{an} ({asym})", justify="right")
    t.add_column(f"{bn} ({bsym})", justify="right")
    t.add_row("Price now", fmt_price(a.get("price")), fmt_price(b.get("price")))
    for label, key in (("7 days", "7d"), ("30 days", "30d"), ("90 days", "90d"), ("1 year", "1y"), ("Year to date", "ytd")):
        ra, rb = res["returns"].get(key, (None, None))
        t.add_row(label, change_text(ra), change_text(rb))
    t.add_row(
        "Volatility (yearly)",
        Text(fmt_pct(res["vol_a"], signed=False), style="bold"),
        Text(fmt_pct(res["vol_b"], signed=False), style="bold"),
    )
    t.add_row("Worst fall from peak", change_text(res["dd_a"]), change_text(res["dd_b"]))
    t.add_row("RSI (14)", _rsi_cell(res["rsi_a"], res.get("rsi_zone_a")), _rsi_cell(res["rsi_b"], res.get("rsi_zone_b")))
    t.add_row("30-day trend", res.get("slope_label_a") or "n/a", res.get("slope_label_b") or "n/a")
    console.print(t)
    if res.get("corr") is not None:
        console.print(
            Text(
                f"  Daily correlation: {res['corr']:+.2f}  (from -1 to +1; near 0 means they move independently)",
                style="dim",
            )
        )
    console.print()
    console.print(Text(DISCLAIMER, style="dim"))


# ---- Watchlist --------------------------------------------------------------
def render_watchlist_table(entries: list[dict], console: Console) -> None:
    t = Table(
        title="★ Watchlist",
        title_style="bold",
        title_justify="left",
        box=box.ROUNDED,
        header_style="bold",
        pad_edge=False,
        padding=(0, 1),
    )
    t.add_column("Asset")
    t.add_column("Symbol", style="dim")
    t.add_column("Price now", justify="right")
    t.add_column("Today", justify="right")
    t.add_column("Today $", justify="right")
    failed = 0
    for e in entries:
        spec, q = e["spec"], e["quote"]
        name = q.get("name") or spec.get("name") or spec.get("id") or "?"
        sym = spec.get("symbol") or spec.get("id") or ""
        price = q.get("price")
        chg = q.get("change_pct")
        if q.get("ok") and price is not None:
            dollar = price - price / (1.0 + chg) if (chg is not None and chg > -1) else None
            t.add_row(
                name,
                sym,
                fmt_price(price),
                change_text(chg, arrow=True),
                Text(f"{dollar:+,.2f}" if dollar is not None and abs(price) >= 1 else "—", style=change_style(chg)),
            )
        else:
            failed += 1
            t.add_row(name, sym, Text("n/a", style="dim"), Text("n/a", style="dim"), Text("n/a", style="dim"))
    console.print(t)
    if failed:
        console.print(Text(f"  {failed} price(s) couldn't be fetched right now — try again in a moment.", style="yellow"))


def _validate_stock_spec(spec: dict) -> dict:
    """Lightweight quote check that a stock ticker really exists; fills in its name."""
    ticker = _normalize_ticker(spec.get("id") or "")
    if not ticker:
        raise UnknownAsset("No ticker given.")
    data, _stale = _cached_call(f"quote_{ticker}", lambda: _stock_yahoo_chart(ticker), ttl=120)
    meta = data.get("meta") or {}
    if safe_float(meta.get("price")) is None:
        raise UnknownAsset(ticker)
    return {
        "kind": "stock",
        "id": ticker,
        "name": meta.get("name") or spec.get("name") or ticker,
        "symbol": (meta.get("symbol") or ticker).upper(),
    }


def _watchlist_add(console: Console) -> None:
    spec = _pick_any_asset(console, "Add to watchlist — what kind of asset?")
    if spec is None:
        return
    try:
        resolved = resolve_spec(spec)
        if resolved["kind"] == "stock":
            with spinner(console, "Checking that ticker…"):
                resolved = _validate_stock_spec(resolved)
    except UnknownAsset:
        shown = spec.get("query") or spec.get("id") or "that"
        console.print(Text(f"Couldn't find '{shown}' — check the spelling or ticker and try again.", style="bold red"))
        pause()
        return
    except NetworkError as exc:
        console.print(Text(f"Couldn't add that: {exc}", style="bold red"))
        pause()
        return
    now_in = toggle_watchlist(resolved)
    if now_in:
        console.print(Text(f"★ Added {resolved.get('name')} ({resolved.get('symbol')}) to your watchlist.", style="bold green"))
    else:
        console.print(Text(f"Removed {resolved.get('name')} ({resolved.get('symbol')}) from your watchlist.", style="bold yellow"))
    pause()


def _watchlist_import_flow(console: Console) -> None:
    path = _prompt_line("Import watchlist from CSV file: ")
    if not path:
        return
    try:
        added, skipped = import_watchlist_csv(path)
    except (OSError, ValueError) as exc:
        console.print(Text(f"Couldn't import watchlist: {exc}", style="bold red"))
        pause()
        return
    console.print(Text(f"Imported {added} asset(s), skipped {skipped}.", style="bold green"))
    pause()


def _watchlist_export_flow(console: Console) -> None:
    default = BASE_DIR / "watchlist.csv"
    path = _prompt_line(f"Save watchlist to [{default}]: ", allow_empty=True)
    if path is None:
        return
    try:
        out, count = export_watchlist_csv(path if path else str(default))
    except OSError as exc:
        console.print(Text(f"Couldn't export watchlist: {exc}", style="bold red"))
        pause()
        return
    console.print(Text(f"Exported {count} asset(s) → {out}", style="bold green"))
    pause()


def flow_watchlist(console: Console) -> None:
    while True:
        data = load_data()
        wl = data["watchlist"]
        if not wl:
            console.print(
                Panel(
                    Text(
                        "Your watchlist is empty.\n"
                        "Add an asset to keep an eye on its price here — it's saved on this computer."
                    ),
                    title="★ Watchlist",
                    title_align="left",
                    border_style="cyan",
                    box=box.ROUNDED,
                )
            )
            choice = Menu(
                "★ Watchlist",
                [
                    MenuItem("Add an asset", "Pick a coin or stock to follow", "add"),
                    MenuItem("Import CSV", "Add assets from a CSV file (kind, id, name, symbol)", "import"),
                    MenuItem("Back", "Return to the main menu", "back"),
                ],
                filterable=False,
                inline=True,
                help_text="↑/↓ navigate • enter select • esc back",
            ).run()
            if choice == "add":
                _watchlist_add(console)
                continue
            if choice == "import":
                _watchlist_import_flow(console)
                continue
            return
        try:
            with spinner(console, "Fetching live prices…"):
                quotes = fetch_quotes(wl)
        except Exception:
            quotes = [{"ok": False, "price": None, "change_pct": None, "name": s.get("name")} for s in wl]
        entries = [{"spec": s, "quote": q} for s, q in zip(wl, quotes)]
        console.print()
        render_watchlist_table(entries, console)
        quote_map = {spec_key(s): q for s, q in zip(wl, quotes) if isinstance(q, dict)}
        try:
            triggered = check_alerts(quote_map)
        except Exception:
            triggered = []
        if triggered:
            render_alert_banner(triggered, console)
        console.print(Text("  " + DISCLAIMER, style="dim"))
        items: list[MenuItem] = []
        for s, q in zip(wl, quotes):
            chg = q.get("change_pct")
            if q.get("ok") and q.get("price") is not None:
                desc = f"{fmt_price(q.get('price'))}  {arrow_for(chg)} {fmt_pct(chg)} today"
            else:
                desc = "price unavailable right now"
            label = f"{q.get('name') or s.get('name') or s['id']} ({s.get('symbol') or s['id']})"
            items.append(MenuItem(label, desc, spec_key(s), badge="★"))
        items.append(MenuItem("Add an asset", "Pick a coin or stock to follow", "__add__", section="Actions"))
        items.append(MenuItem("Remove an asset", "Take the highlighted asset off the list", "__remove__"))
        items.append(MenuItem("Export CSV", "Save your watchlist to a spreadsheet-friendly file", "__export__"))
        items.append(MenuItem("Import CSV", "Add assets from a CSV file (kind, id, name, symbol)", "__import__"))
        items.append(MenuItem("Back", "Return to the main menu", "__back__"))
        menu = Menu(
            "★ Watchlist",
            items,
            filterable=False,
            hotkeys={"a": "__add__", "d": "__remove__"},
            inline=True,
            help_text="↑/↓ navigate • enter open report • A add • D remove • esc back",
        )
        choice = menu.run()
        if choice in (None, "__back__"):
            return
        if choice == "__add__":
            _watchlist_add(console)
        elif choice == "__export__":
            _watchlist_export_flow(console)
        elif choice == "__import__":
            _watchlist_import_flow(console)
        elif choice == "__remove__":
            target = next((s for s in wl if spec_key(s) == menu.last_value), None)
            if target is not None:
                toggle_watchlist(target)
                console.print(
                    Text(
                        f"Removed {target.get('name')} ({target.get('symbol')}) from your watchlist.",
                        style="bold yellow",
                    )
                )
                pause()
        else:
            target = next((s for s in wl if spec_key(s) == choice), None)
            if target is not None:
                try:
                    result = flow_lookup(target, console)
                except _Quit:
                    raise
                if result == "another":
                    run_pick_and_report(target.get("kind", "stock"), console)


# ---- Portfolio (paper holdings) ----------------------------------------------
ALLOC_COLORS = ["cyan", "magenta", "yellow", "green", "blue", "red", "bright_cyan", "bright_magenta"]


def portfolio_math(holdings: list[dict]) -> dict:
    """Pure math on holdings: [{qty, avg_cost, price, change_pct}] -> rows + totals."""
    rows: list[dict] = []
    total_value = 0.0
    total_cost = 0.0
    prev_value = 0.0
    for h in holdings:
        qty = float(h.get("qty") or 0.0)
        avg = float(h.get("avg_cost") or 0.0)
        price = safe_float(h.get("price"))
        chg = safe_float(h.get("change_pct"))
        cost = qty * avg
        value = qty * price if price is not None else None
        pnl = (value - cost) if value is not None else None
        pnl_pct = (pnl / cost) if (pnl is not None and cost > 0) else None
        today = None
        if value is not None and chg is not None and chg > -1:
            today = value - value / (1.0 + chg)
        row = dict(h)
        row.update(cost=cost, value=value, pnl=pnl, pnl_pct=pnl_pct, today=today)
        rows.append(row)
        total_cost += cost
        if value is not None:
            total_value += value
        if today is not None:
            prev_value += value - today
    for r in rows:
        r["weight"] = (r["value"] / total_value) if (r["value"] is not None and total_value > 0) else None
    total_pnl = total_value - total_cost
    return {
        "rows": rows,
        "total_value": total_value,
        "total_cost": total_cost,
        "total_pnl": total_pnl,
        "total_pnl_pct": (total_pnl / total_cost) if total_cost > 0 else None,
        "today_change": (total_value - prev_value) if prev_value > 0 else None,
        "today_pct": ((total_value / prev_value - 1.0) if prev_value > 0 else None),
    }


def _signed_money(x: Optional[float]) -> str:
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else "+"
    return f"{sign}${abs(x):,.2f}"


def _portfolio_specs(pf: dict) -> list[dict]:
    specs: list[dict] = []
    for key, h in pf.items():
        kind, _, aid = key.partition(":")
        specs.append({
            "kind": kind or "stock",
            "id": aid,
            "name": h.get("name") or aid,
            "symbol": h.get("symbol") or (aid.upper() if kind != "crypto" else aid),
        })
    return specs


def compute_portfolio(record: bool = True) -> tuple[dict, dict, dict[str, dict]]:
    """Fetch quotes for saved holdings -> (portfolio math, value history, quote map)."""
    data = load_data()
    pf = data.get("portfolio") or {}
    specs = _portfolio_specs(pf)
    quotes = fetch_quotes(specs) if specs else []
    quote_map = {spec_key(q["spec"]): q for q in quotes if isinstance(q, dict) and q.get("spec")}
    holdings: list[dict] = []
    for key, spec in zip(pf.keys(), specs):
        h = pf[key]
        q = quote_map.get(spec_key(spec)) or {}
        holdings.append({
            "key": key,
            "spec": spec,
            "name": q.get("name") or h.get("name") or spec["name"],
            "symbol": h.get("symbol") or spec.get("symbol") or spec["id"],
            "qty": h.get("qty", 0),
            "avg_cost": h.get("avg_cost", 0),
            "price": safe_float(q.get("price")),
            "change_pct": safe_float(q.get("change_pct")),
        })
    math_ = portfolio_math(holdings)
    if record and math_["total_value"] > 0:
        record_portfolio_snapshot(math_["total_value"], math_["total_cost"])
        history = load_data().get("portfolio_history") or {}
    else:
        history = data.get("portfolio_history") or {}
    return math_, history, quote_map


def render_portfolio(math_: dict, console: Console, history: Optional[dict] = None) -> None:
    rows = math_["rows"]
    t = Table(
        title="Paper portfolio  (pretend money only)",
        title_style="bold",
        title_justify="left",
        box=box.ROUNDED,
        header_style="bold",
        pad_edge=False,
        padding=(0, 1),
    )
    t.add_column("Asset")
    t.add_column("Qty", justify="right")
    t.add_column("Avg cost", justify="right")
    t.add_column("Price now", justify="right")
    t.add_column("Value", justify="right")
    t.add_column("Weight", justify="right")
    t.add_column("P/L $", justify="right")
    t.add_column("P/L %", justify="right")
    t.add_column("Today", justify="right")
    for r in rows:
        name = r.get("name") or r.get("symbol") or "?"
        sym = r.get("symbol") or ""
        pnl, pnl_pct = r.get("pnl"), r.get("pnl_pct")
        t.add_row(
            f"{name} ({sym})" if sym and sym != name else name,
            fmt_qty(r.get("qty", 0)),
            fmt_price(r.get("avg_cost")),
            fmt_price(r.get("price")),
            fmt_price(r.get("value")),
            fmt_pct(r.get("weight"), signed=False) if r.get("weight") is not None else "n/a",
            Text(_signed_money(pnl), style=change_style(pnl)),
            Text(fmt_pct(pnl_pct), style=change_style(pnl_pct)),
            change_text(r.get("change_pct")),
        )
    t.add_section()
    t.add_row(
        Text("TOTAL", style="bold"),
        "",
        "",
        "",
        Text(fmt_price(math_["total_value"]), style="bold"),
        Text("100.00%" if math_["total_value"] > 0 else "n/a", style="dim"),
        Text(_signed_money(math_["total_pnl"]), style=change_style(math_["total_pnl"])),
        Text(fmt_pct(math_["total_pnl_pct"]), style=change_style(math_["total_pnl_pct"])),
        change_text(math_["today_pct"]),
    )
    console.print(t)
    console.print(
        Text.assemble(
            "  Cost basis ",
            Text(fmt_price(math_["total_cost"]), style="dim"),
            "   Value now ",
            Text(fmt_price(math_["total_value"]), style="bold"),
            "   Today ",
            Text(
                _signed_money(math_["today_change"]) + f" ({fmt_pct(math_['today_pct'])})",
                style=change_style(math_["today_pct"]),
            ),
        )
    )
    # allocation bar
    bar = Text("  ")
    legend_parts: list[tuple[str, str]] = []
    total_w = 40
    alloc = [r for r in rows if r.get("weight") is not None and r["weight"] > 0]
    counts = [int(round(r["weight"] * total_w)) for r in alloc]
    if counts:
        counts[-1] = max(0, total_w - sum(counts[:-1]))
    for i, (r, n) in enumerate(zip(alloc, counts)):
        color = ALLOC_COLORS[i % len(ALLOC_COLORS)]
        bar.append("█" * n, style=color)
        legend_parts.append((color, f"{r.get('symbol') or r.get('name')} {r['weight'] * 100:.0f}%"))
    if alloc:
        console.print(bar)
        leg = Text("  ")
        for i, (color, label) in enumerate(legend_parts):
            if i:
                leg.append("   ")
            leg.append("■ ", style=color)
            leg.append(label, style="dim")
        console.print(leg)
    stats = portfolio_history_stats(history)
    if stats["days"] >= 2:
        hl = Text("  Value history  ")
        hl.append(sparkline(stats["points"]), style="cyan")
        hl.append(f"  {stats['days']} days  ", style="dim")
        hl.append(f"{stats['first_date']} {fmt_price(stats['first_value'])}", style="dim")
        hl.append(" → ", style="dim")
        hl.append(f"{stats['last_date']} {fmt_price(stats['last_value'])}", style="dim")
        hl.append("  ")
        hl.append_text(change_text(stats["change_pct"], arrow=True))
        console.print(hl)
    console.print()
    console.print(Text("  " + DISCLAIMER, style="dim"))


def _portfolio_json(math_: dict, history: Optional[dict]) -> dict:
    rows = []
    for r in math_.get("rows") or []:
        rows.append({
            "key": r.get("key") or spec_key(r["spec"]),
            "kind": r["spec"]["kind"],
            "id": r["spec"]["id"],
            "name": r.get("name"),
            "symbol": r.get("symbol"),
            "qty": safe_float(r.get("qty")),
            "avg_cost": safe_float(r.get("avg_cost")),
            "price": safe_float(r.get("price")),
            "change_pct": safe_float(r.get("change_pct")),
            "value": safe_float(r.get("value")),
            "cost": safe_float(r.get("cost")),
            "pnl": safe_float(r.get("pnl")),
            "pnl_pct": safe_float(r.get("pnl_pct")),
            "weight": safe_float(r.get("weight")),
        })
    return {
        "rows": rows,
        "total_value": safe_float(math_.get("total_value")),
        "total_cost": safe_float(math_.get("total_cost")),
        "total_pnl": safe_float(math_.get("total_pnl")),
        "total_pnl_pct": safe_float(math_.get("total_pnl_pct")),
        "today_change": safe_float(math_.get("today_change")),
        "today_pct": safe_float(math_.get("today_pct")),
        "history": portfolio_history_stats(history),
        "disclaimer": DISCLAIMER,
    }


# ---- Alert rendering ---------------------------------------------------------
def render_alert_banner(triggered: list[dict], console: Console) -> None:
    if not triggered:
        return
    body = Text()
    for i, alert in enumerate(triggered):
        if i:
            body.append("\n")
        body.append("● ", style="bold yellow")
        body.append(alert.get("triggered_note") or describe_alert(alert), style="bold")
        if alert.get("triggered_price") is not None:
            body.append(f"  — now {fmt_price(alert.get('triggered_price'))}", style="dim")
    console.print(
        Panel(body, title="PRICE ALERT", title_align="left", border_style="yellow", box=box.ROUNDED, padding=(0, 1))
    )


def render_alerts_table(alerts: list[dict], console: Console) -> None:
    if not alerts:
        console.print(Text("  No price alerts yet. Add one with: StockCrypto --alert AAPL above 200", style="dim"))
        return
    t = Table(
        title="Price alerts",
        title_style="bold",
        title_justify="left",
        box=box.ROUNDED,
        header_style="bold",
        pad_edge=False,
        padding=(0, 1),
    )
    t.add_column("#", justify="right", style="dim")
    t.add_column("Alert")
    t.add_column("Status")
    for i, alert in enumerate(alerts, 1):
        if alert.get("triggered_at"):
            status = Text(f"TRIGGERED {alert.get('triggered_at')}", style="bold yellow")
            if alert.get("triggered_price") is not None:
                status.append(f" @ {fmt_price(alert.get('triggered_price'))}", style="yellow")
        else:
            status = Text("watching", style="green")
        t.add_row(str(i), describe_alert(alert), status)
    console.print(t)


def _prompt_line(prompt: str, allow_empty: bool = False) -> Optional[str]:
    try:
        text = input(prompt)
    except (EOFError, KeyboardInterrupt):
        return None
    if not allow_empty and not text.strip():
        return None
    return text.strip()


def _prompt_float(prompt: str, positive: bool = True, attempts: int = 3) -> Optional[float]:
    for _ in range(attempts):
        raw = _prompt_line(prompt)
        if raw is None:
            return None
        try:
            val = float(raw.replace(",", "").replace("$", ""))
        except ValueError:
            print("  That doesn't look like a number — try something like 10 or 2.5.")
            continue
        if positive and (not math.isfinite(val) or val <= 0):
            print("  Please enter a number greater than zero.")
            continue
        return val
    return None


def add_holding_flow(spec: Optional[dict], console: Console, asset: Optional[dict] = None) -> None:
    if spec is None:
        spec = _pick_any_asset(console, "Add a holding — what kind of asset?")
        if spec is None:
            return
    try:
        spec = resolve_spec(spec)
    except (UnknownAsset, NetworkError) as exc:
        console.print(Text(f"Couldn't find that asset: {exc}", style="bold red"))
        pause()
        return
    if asset is None:
        try:
            with spinner(console, "Fetching the latest price…"):
                asset = load_asset(spec)
        except (UnknownAsset, NetworkError) as exc:
            console.print(Text(f"Couldn't load that asset: {exc}", style="bold red"))
            pause()
            return
    spec = spec_from_asset(asset)
    price = safe_float(asset.get("price"))
    console.print(
        Text(f"\nAdding {asset.get('name')} ({asset.get('symbol')}) — price now {fmt_price(price)}", style="bold")
    )
    qty = _prompt_float("How many units do you own (or pretend to own)? ")
    if qty is None:
        console.print(Text("Cancelled.", style="dim"))
        pause()
        return
    raw = _prompt_line(
        f"Average price you paid per unit [press Enter for today's price {fmt_price(price)}]: ",
        allow_empty=True,
    )
    if raw is None:
        console.print(Text("Cancelled.", style="dim"))
        pause()
        return
    avg_cost = price if raw.strip() == "" else safe_float(raw.replace(",", "").replace("$", ""))
    if avg_cost is None or avg_cost <= 0:
        console.print(Text("That average cost doesn't look like a positive number — cancelled.", style="bold red"))
        pause()
        return
    data = load_data()
    key = spec_key(spec)
    existing = data["portfolio"].get(key)
    data["portfolio"][key] = {
        "qty": qty,
        "avg_cost": avg_cost,
        "name": spec["name"],
        "symbol": spec["symbol"],
    }
    save_data(data)
    verb = "Updated" if existing else "Added"
    console.print(
        Text(
            f"{verb} {spec['name']}: {fmt_qty(qty)} units at an average cost of {fmt_price(avg_cost)}.",
            style="bold green",
        )
    )
    pause()


def _portfolio_import_flow(console: Console) -> None:
    path = _prompt_line("Import portfolio from CSV file: ")
    if not path:
        return
    try:
        added, updated, skipped = import_portfolio_csv(path)
    except (OSError, ValueError) as exc:
        console.print(Text(f"Couldn't import portfolio: {exc}", style="bold red"))
        pause()
        return
    console.print(Text(f"Imported portfolio: {added} added, {updated} updated, {skipped} skipped.", style="bold green"))
    pause()


def _portfolio_export_flow(console: Console) -> None:
    default = BASE_DIR / "portfolio.csv"
    path = _prompt_line(f"Save portfolio to [{default}]: ", allow_empty=True)
    if path is None:
        return
    try:
        out, count = export_portfolio_csv(path if path else str(default))
    except OSError as exc:
        console.print(Text(f"Couldn't export portfolio: {exc}", style="bold red"))
        pause()
        return
    console.print(Text(f"Exported {count} holding(s) → {out}", style="bold green"))
    pause()


def flow_portfolio(console: Console) -> None:
    while True:
        data = load_data()
        pf = data["portfolio"]
        if not pf:
            console.print(
                Panel(
                    Text(
                        "Your paper portfolio is empty.\n"
                        "Add pretend holdings to track their value and profit/loss — no real money involved."
                    ),
                    title="Paper portfolio",
                    title_align="left",
                    border_style="cyan",
                    box=box.ROUNDED,
                )
            )
            choice = Menu(
                "Paper portfolio",
                [
                    MenuItem("Add a holding", "Pick an asset and enter how many units you own", "add"),
                    MenuItem("Import CSV", "Load holdings from a CSV file (kind, id, qty, avg_cost)", "import"),
                    MenuItem("Back", "Return to the main menu", "back"),
                ],
                filterable=False,
                inline=True,
                help_text="↑/↓ navigate • enter select • esc back",
            ).run()
            if choice == "add":
                add_holding_flow(None, console)
                continue
            if choice == "import":
                _portfolio_import_flow(console)
                continue
            return
        specs = _portfolio_specs(pf)
        try:
            with spinner(console, "Fetching live prices…"):
                math_, history, quote_map = compute_portfolio()
        except Exception:
            holdings = [
                {
                    "key": key, "spec": spec,
                    "name": h.get("name") or spec["name"],
                    "symbol": h.get("symbol") or spec["symbol"],
                    "qty": h.get("qty", 0), "avg_cost": h.get("avg_cost", 0),
                    "price": None, "change_pct": None,
                }
                for key, spec, h in zip(pf.keys(), specs, pf.values())
            ]
            math_ = portfolio_math(holdings)
            history = data.get("portfolio_history") or {}
            quote_map = {}
        console.print()
        try:
            triggered = check_alerts(quote_map) if quote_map else []
        except Exception:
            triggered = []
        if triggered:
            render_alert_banner(triggered, console)
        render_portfolio(math_, console, history=history)
        items: list[MenuItem] = []
        for r in math_["rows"]:
            desc = f"{fmt_qty(r['qty'])} units @ avg {fmt_price(r['avg_cost'])}  →  now {fmt_price(r['price'])}"
            label = f"{r['name']} ({r['symbol']})"
            items.append(MenuItem(label, desc, r["key"], badge="★"))
        items.append(MenuItem("Add or update a holding", "Pick an asset and enter quantity + average cost", "__add__", section="Actions"))
        items.append(MenuItem("Remove a holding", "Delete the highlighted holding", "__remove__"))
        items.append(MenuItem("Export CSV", "Save your holdings to a spreadsheet-friendly file", "__export__"))
        items.append(MenuItem("Import CSV", "Load holdings from a CSV file (kind, id, qty, avg_cost)", "__import__"))
        items.append(MenuItem("Back", "Return to the main menu", "__back__"))
        menu = Menu(
            "Paper portfolio",
            items,
            filterable=False,
            hotkeys={"a": "__add__", "d": "__remove__"},
            inline=True,
            help_text="↑/↓ navigate • enter open report • A add/update • D remove • esc back",
        )
        choice = menu.run()
        if choice in (None, "__back__"):
            return
        if choice == "__add__":
            add_holding_flow(None, console)
        elif choice == "__export__":
            _portfolio_export_flow(console)
        elif choice == "__import__":
            _portfolio_import_flow(console)
        elif choice == "__remove__":
            key = menu.last_value
            fresh = load_data()
            if key in fresh["portfolio"]:
                name = fresh["portfolio"][key].get("name") or key
                del fresh["portfolio"][key]
                save_data(fresh)
                console.print(Text(f"Removed {name} from your paper portfolio.", style="bold yellow"))
                pause()
        else:
            target = next((s for s in specs if spec_key(s) == choice), None)
            if target is not None:
                try:
                    result = flow_lookup(target, console)
                except _Quit:
                    raise
                if result == "another":
                    run_pick_and_report(target.get("kind", "stock"), console)


# ---- Price alerts flow -------------------------------------------------------
def _prompt_and_add_alert(spec: dict, console: Console) -> None:
    label = f"{spec.get('name') or spec.get('id')} ({spec.get('symbol') or spec.get('id')})"
    console.print(Text(f"\nNew price alert for {label}", style="bold"))
    console.print(Text("  above / below = a price target;  up / down = today's % move", style="dim"))
    direction = _prompt_line("Direction (above/below/up/down): ")
    if direction is None:
        return
    direction = direction.strip().lower()
    if direction not in ALERT_DIRECTIONS:
        console.print(Text("  Please type above, below, up or down.", style="bold red"))
        pause()
        return
    if direction in ("above", "below"):
        prompt = f"Alert when the price is {direction} ($): "
    else:
        prompt = f"Alert when it moves {direction} by this percent today (%): "
    threshold = _prompt_float(prompt)
    if threshold is None:
        return
    try:
        alert = add_alert(spec, direction, threshold)
    except ValueError as exc:
        console.print(Text(f"Couldn't save that alert: {exc}", style="bold red"))
        pause()
        return
    console.print(Text(f"✓ Alert saved: {describe_alert(alert)}", style="bold green"))
    pause()


def flow_alerts(console: Console) -> None:
    while True:
        alerts = load_data().get("alerts") or []
        console.print()
        render_alerts_table(alerts, console)
        items: list[MenuItem] = []
        for i, alert in enumerate(alerts, 1):
            desc = "triggered" if alert.get("triggered_at") else "watching"
            items.append(MenuItem(describe_alert(alert), desc, f"alert:{i}", section="Alerts"))
        items.append(MenuItem("Check alerts now", "Fetch the latest prices and see what triggered", "__check__", section="Actions"))
        items.append(MenuItem("Add an alert", "Pick an asset, then set a price or % move", "__add__"))
        if alerts:
            items.append(MenuItem("Remove an alert", "Delete one of your alerts", "__remove__"))
        items.append(MenuItem("Back", "Return to the main menu", "__back__"))
        choice = Menu(
            "Price alerts",
            items,
            filterable=False,
            inline=True,
            help_text="↑/↓ navigate • enter select • esc back",
        ).run()
        if choice in (None, "__back__"):
            return
        if choice == "__check__":
            with spinner(console, "Checking prices against your alerts…"):
                triggered = check_alerts()
            if triggered:
                render_alert_banner(triggered, console)
            else:
                console.print(Text("No alerts triggered — nothing crossed its line yet.", style="dim"))
            console.print(Text("  " + DISCLAIMER, style="dim"))
            pause()
        elif choice == "__add__":
            spec = _pick_any_asset(console, "Alert — pick an asset")
            if spec is None:
                continue
            try:
                spec = resolve_spec(spec)
            except (UnknownAsset, NetworkError) as exc:
                console.print(Text(f"Couldn't find that asset: {exc}", style="bold red"))
                pause()
                continue
            _prompt_and_add_alert(spec, console)
        elif choice == "__remove__":
            if not alerts:
                continue
            pick_items = [
                MenuItem(describe_alert(a), "triggered" if a.get("triggered_at") else "watching", str(i))
                for i, a in enumerate(alerts, 1)
            ]
            pick_items.append(MenuItem("Cancel", "Keep everything as it is", "__cancel__", section="Actions"))
            picked = Menu(
                "Remove which alert?", pick_items, filterable=False, inline=True,
                help_text="↑/↓ navigate • enter select • esc back",
            ).run()
            if picked and picked != "__cancel__":
                try:
                    idx = int(picked)
                except ValueError:
                    idx = 0
                removed = remove_alert(idx)
                if removed is not None:
                    console.print(Text(f"Removed alert: {describe_alert(removed)}", style="bold yellow"))
                    pause()


# ---- Daily digest ------------------------------------------------------------
def build_digest(record: bool = True) -> dict:
    """One-screen summary of watchlist, paper portfolio, alerts and today's movers."""
    data = load_data()
    wl = data.get("watchlist") or []
    pf = data.get("portfolio") or {}
    alerts = data.get("alerts") or []
    pf_specs = _portfolio_specs(pf)
    unique: list[dict] = []
    seen: set[str] = set()
    for spec in list(wl) + pf_specs + _active_alert_specs(alerts):
        key = spec_key(spec)
        if key in seen:
            continue
        seen.add(key)
        unique.append(spec)
    quotes = fetch_quotes(unique) if unique else []
    quote_map = {spec_key(q["spec"]): q for q in quotes if isinstance(q, dict) and q.get("spec")}

    watch_rows: list[dict] = []
    for spec in wl:
        q = quote_map.get(spec_key(spec)) or {}
        watch_rows.append({
            "name": q.get("name") or spec.get("name") or spec["id"],
            "symbol": spec.get("symbol") or spec["id"],
            "price": safe_float(q.get("price")),
            "change_pct": safe_float(q.get("change_pct")),
            "ok": bool(q.get("ok")),
        })

    holdings: list[dict] = []
    for key, spec in zip(pf.keys(), pf_specs):
        h = pf[key]
        q = quote_map.get(spec_key(spec)) or {}
        holdings.append({
            "key": key, "spec": spec,
            "name": q.get("name") or h.get("name") or spec["name"],
            "symbol": h.get("symbol") or spec.get("symbol") or spec["id"],
            "qty": h.get("qty", 0), "avg_cost": h.get("avg_cost", 0),
            "price": safe_float(q.get("price")),
            "change_pct": safe_float(q.get("change_pct")),
        })
    math_ = portfolio_math(holdings)
    if record and math_["total_value"] > 0:
        record_portfolio_snapshot(math_["total_value"], math_["total_cost"])
    triggered = check_alerts(quote_map)

    movers: list[dict] = []
    for r in watch_rows:
        if r["ok"] and r["change_pct"] is not None:
            movers.append({
                "name": r["name"], "symbol": r["symbol"],
                "price": r["price"], "change_pct": r["change_pct"],
            })
    for r in math_["rows"]:
        if r.get("price") is not None and r.get("change_pct") is not None:
            movers.append({
                "name": r.get("name") or r.get("symbol") or "?",
                "symbol": r.get("symbol") or "",
                "price": safe_float(r.get("price")),
                "change_pct": safe_float(r.get("change_pct")),
            })
    top_up = max(movers, key=lambda r: r["change_pct"]) if movers else None
    top_down = min(movers, key=lambda r: r["change_pct"]) if movers else None
    fresh = load_data()
    return {
        "generated_at": local_now_str(),
        "market": market_status(),
        "watchlist": watch_rows,
        "portfolio": math_,
        "history": fresh.get("portfolio_history") or {},
        "alerts_triggered": triggered,
        "alerts_active": [a for a in (fresh.get("alerts") or []) if not a.get("triggered_at")],
        "alerts_done": [a for a in (fresh.get("alerts") or []) if a.get("triggered_at")],
        "top_gainer": top_up if (top_up and top_up["change_pct"] > 0.0005) else None,
        "top_loser": top_down if (top_down and top_down["change_pct"] < -0.0005) else None,
        "disclaimer": DISCLAIMER,
    }


def render_digest(digest: dict, console: Console) -> None:
    width = min(console.width, 100)
    market = digest.get("market") or market_status()
    head = Text("Daily digest", style="bold")
    sub = Text(f"{digest.get('generated_at', local_now_str())}  ·  {market.get('detail', '')}", style="dim")
    console.print(Panel(Text.assemble(head, "\n", sub), box=box.ROUNDED, border_style="cyan", padding=(0, 1), width=width))
    triggered = digest.get("alerts_triggered") or []
    if triggered:
        render_alert_banner(triggered, console)

    _rule(console, "WATCHLIST")
    rows = digest.get("watchlist") or []
    if rows:
        t = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False, padding=(0, 2), header_style="dim")
        t.add_column("Asset")
        t.add_column("Price", justify="right")
        t.add_column("Today", justify="right")
        for r in rows:
            sym = r.get("symbol") or ""
            label = f"{r.get('name')} ({sym})" if sym and sym != r.get("name") else (r.get("name") or "?")
            t.add_row(label, fmt_price(r.get("price")), change_text(r.get("change_pct")))
        console.print(t)
    else:
        console.print(Text("  Nothing on your watchlist yet — add assets to see them here.", style="dim"))

    _rule(console, "PAPER PORTFOLIO")
    math_ = digest.get("portfolio") or {}
    if math_ and math_.get("rows"):
        console.print(
            Text.assemble(
                "  Value ",
                Text(fmt_price(math_.get("total_value")), style="bold"),
                "   Cost ",
                Text(fmt_price(math_.get("total_cost")), style="dim"),
                "   Profit/loss ",
                Text(
                    f"{_signed_money(math_.get('total_pnl'))} ({fmt_pct(math_.get('total_pnl_pct'))})",
                    style=change_style(math_.get("total_pnl_pct")),
                ),
                "   Today ",
                Text(fmt_pct(math_.get("today_pct")), style=change_style(math_.get("today_pct"))),
            )
        )
        for r in math_.get("rows") or []:
            sym = r.get("symbol") or ""
            name = r.get("name") or sym or "?"
            label = f"{name} ({sym})" if sym and sym != name else name
            line = Text("  • ")
            line.append(label)
            line.append(f"  {fmt_qty(r.get('qty', 0))} @ {fmt_price(r.get('avg_cost'))} → {fmt_price(r.get('price'))}  ")
            line.append_text(change_text(r.get("change_pct")))
            line.append(" today", style="dim")
            console.print(line)
        stats = portfolio_history_stats(digest.get("history"))
        if stats["days"] >= 2:
            hl = Text("  History  ")
            hl.append(sparkline(stats["points"]), style="cyan")
            hl.append(f"  {stats['days']} days  ", style="dim")
            hl.append_text(change_text(stats["change_pct"], arrow=True))
            console.print(hl)
    else:
        console.print(Text("  No pretend holdings yet — add some in Portfolio.", style="dim"))

    _rule(console, "ALERTS")
    active = digest.get("alerts_active") or []
    done = digest.get("alerts_done") or []
    if active:
        for alert in active[:8]:
            console.print(Text(f"  ● {describe_alert(alert)}", style="dim"))
        if len(active) > 8:
            console.print(Text(f"  ... and {len(active) - 8} more", style="dim"))
    if done:
        for alert in done[:5]:
            line = Text("  ✓ ", style="yellow")
            line.append(describe_alert(alert), style="dim")
            line.append(f"  triggered {alert.get('triggered_at')}", style="dim")
            console.print(line)
        if len(done) > 5:
            console.print(Text(f"  ... and {len(done) - 5} more triggered", style="dim"))
    if not active and not done and not triggered:
        console.print(Text("  No active price alerts.", style="dim"))

    _rule(console, "WHAT MOVED TODAY  (your assets)")
    gain, lose = digest.get("top_gainer"), digest.get("top_loser")
    if gain or lose:
        if gain:
            line = Text("  Biggest gainer  ")
            line.append(f"{gain.get('name')} ({gain.get('symbol')}) ", style="bold")
            line.append_text(change_text(gain.get("change_pct"), arrow=True))
            line.append(f"  {fmt_price(gain.get('price'))}", style="dim")
            console.print(line)
        if lose:
            line = Text("  Biggest loser   ")
            line.append(f"{lose.get('name')} ({lose.get('symbol')}) ", style="bold")
            line.append_text(change_text(lose.get("change_pct"), arrow=True))
            line.append(f"  {fmt_price(lose.get('price'))}", style="dim")
            console.print(line)
    else:
        console.print(Text("  Not enough live prices to call a mover today.", style="dim"))

    console.print()
    console.print(Text(DISCLAIMER, style="dim"))


def flow_digest(console: Console) -> None:
    with spinner(console, "Putting your digest together…"):
        digest = build_digest()
    render_digest(digest, console)
    if sys.stdin.isatty() and sys.stdout.isatty():
        pause()


# ---- Live ticker -------------------------------------------------------------
def _interval_label(seconds: float) -> str:
    """Human wording for a refresh interval: 60 -> 'every minute', 5 -> 'every 5s'."""
    if seconds >= 60 and abs(seconds % 60) < 1e-6:
        minutes = int(seconds // 60)
        return "every minute" if minutes == 1 else f"every {minutes} min"
    return f"every {seconds:g}s"


def render_live_frame(
    spec: dict,
    tick: dict,
    elapsed: float,
    console: Console,
    error: Optional[str] = None,
    interactive: bool = True,
    interval: float = 60.0,
) -> None:
    price = safe_float(tick.get("price"))
    chg = safe_float(tick.get("change_pct"))
    if chg is not None and chg > 0.0005:
        style = "bold green"
    elif chg is not None and chg < -0.0005:
        style = "bold red"
    else:
        style = "bold white"
    name = spec.get("name") or spec.get("id") or ""
    sym = spec.get("symbol") or ""
    kind_label = "Crypto" if spec.get("kind") == "crypto" else "Stock"
    console.clear()
    console.print()
    console.print(Text(f"  {name} ({sym})  ·  {kind_label}  ·  LIVE", style="bold"))
    console.print()
    console.print(Text(f"  {fmt_price(price)}", style=style))
    console.print()
    line = Text("  ")
    line.append(f"{arrow_for(chg)} {fmt_pct(chg)}", style=style)
    if price is not None and chg is not None and chg > -1:
        line.append(f"  ({_signed_money(price - price / (1.0 + chg))})", style=style)
    line.append("  today", style="dim")
    console.print(line)
    hi, lo = safe_float(tick.get("day_high")), safe_float(tick.get("day_low"))
    if hi is not None and lo is not None:
        row = Text("  Day range   ")
        row.append(fmt_price(lo), style="dim")
        row.append(" ")
        row.append(range_bar(price, lo, hi, 24), style="cyan")
        row.append(" ")
        row.append(fmt_price(hi), style="dim")
        console.print(row)
    if tick.get("stale"):
        console.print(Text(f"  OFFLINE — saved price from {tick.get('stale_at') or 'earlier'}", style="bold yellow"))
    if error:
        console.print(Text(f"  Connection hiccup — retrying… ({error})", style="yellow"))
    stamp = datetime.now().strftime("%H:%M:%S")
    if interactive:
        console.print(
            Text(
                f"  Updated {stamp} · watching for {elapsed:.0f}s · refreshes {_interval_label(interval)}",
                style="dim",
            )
        )
        console.print(Text("  Press any key to stop.", style="dim"))
    else:
        console.print(Text(f"  As of {stamp}", style="dim"))
    console.print()
    console.print(Text("  " + DISCLAIMER, style="dim"))


def flow_live_ticker(spec: dict, console: Console, *, max_ticks: Optional[int] = None, interval: float = 60.0) -> None:
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and max_ticks is None
    if OFFLINE:
        tick = _cached_live_tick(spec)
        if tick is None or tick.get("price") is None:
            console.print(
                Panel(
                    Text("Offline mode is on and there's no saved price for this asset yet. Look it up once online and it'll be saved for next time."),
                    title="Live ticker", title_align="left", border_style="red", box=box.ROUNDED,
                )
            )
            return
        render_live_frame(spec, tick, 0.0, console, interactive=False, interval=interval)
        return
    if not interactive:
        ticks = max_ticks or 1
        for i in range(ticks):
            try:
                tick = fetch_live(spec)
            except (NetworkError, UnknownAsset) as exc:
                console.print(
                    Panel(Text(str(exc)), title="Live ticker", title_align="left", border_style="red", box=box.ROUNDED)
                )
                return
            render_live_frame(spec, tick, i * interval, console, interactive=False, interval=interval)
            if i + 1 < ticks and interval > 0:
                time.sleep(interval)
        return
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    import select
    import threading

    def stop_pressed() -> bool:
        if msvcrt is not None:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    msvcrt.getwch()
                return True
            return False
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0)
            if ready:
                os.read(sys.stdin.fileno(), 1)
                return True
        except Exception:
            return False
        return False

    out = sys.stdout
    out.write("\x1b[?1049h\x1b[?25l")
    out.flush()
    start = time.time()
    last: Optional[dict] = None
    last_err: Optional[str] = None
    next_fetch = 0.0
    state: dict[str, Any] = {"tick": None, "err": None, "done": False}
    worker: Optional[threading.Thread] = None

    def do_fetch() -> None:
        try:
            state["tick"] = fetch_live(spec)
            state["err"] = None
        except Exception as exc:
            state["err"] = str(exc) or exc.__class__.__name__
        finally:
            state["done"] = True

    try:
        with _cbreak_stdin():
            while True:
                now = time.time()
                if worker is None and now >= next_fetch:
                    state["done"] = False
                    worker = threading.Thread(target=do_fetch, daemon=True)
                    worker.start()
                if worker is not None and state["done"]:
                    if state["tick"] is not None:
                        last = state["tick"]
                        last_err = None
                    else:
                        last_err = state["err"]
                    state["tick"] = None
                    worker = None
                    next_fetch = time.time() + max(0.2, interval)
                if last is not None:
                    render_live_frame(spec, last, time.time() - start, console, error=last_err, interval=interval)
                else:
                    console.clear()
                    console.print()
                    console.print(Text(f"  {spec.get('name') or spec.get('id')}  ·  LIVE", style="bold"))
                    console.print()
                    console.print(
                        Text(
                            f"  Couldn't fetch a price yet: {last_err or 'contacting the data provider…'}",
                            style="yellow",
                        )
                    )
                    console.print(Text(f"  Retrying {_interval_label(interval)}… press any key to stop.", style="dim"))
                while time.time() < next_fetch:
                    if stop_pressed():
                        return
                    time.sleep(0.05)
                while worker is not None and not state["done"]:
                    if stop_pressed():
                        return
                    time.sleep(0.05)
    finally:
        out.write("\x1b[?25h\x1b[?1049l")
        out.flush()


# ---- Glossary ----------------------------------------------------------------
GLOSSARY: list[dict] = [
    {
        "term": "Stock",
        "short": "A tiny slice of ownership in a company",
        "definition": "A stock (or share) is a small piece of ownership in a company. If you own one share out of a billion, you own a one-billionth slice of the business — and a claim on that slice of its future profits.",
        "example": "If a company has 1 billion shares and you own 10, you own 0.000001% of it. When the business does well, the slice is usually worth more.",
    },
    {
        "term": "Crypto",
        "short": "Digital money recorded on a blockchain",
        "definition": "A cryptocurrency is a digital asset that lives on a blockchain — a shared ledger kept by thousands of computers instead of one bank. Nobody can print more than the rules allow, and transfers happen directly between people.",
        "example": "Sending Bitcoin is like sending an email: it goes straight to the other person and the public ledger records it, with no bank in the middle.",
    },
    {
        "term": "Market cap",
        "short": "The total value the market puts on an asset",
        "definition": "Market capitalisation is the price of one unit multiplied by the number of shares (or coins) in circulation. It's the simplest way to compare the size of two companies or coins.",
        "example": "A $50 stock with 2 billion shares has a $100 billion market cap. Bitcoin's market cap is its price times roughly 20 million coins in circulation.",
    },
    {
        "term": "P/E ratio",
        "short": "Price compared with a company's yearly profit",
        "definition": "Price-to-earnings tells you how many dollars investors are paying for each $1 of the company's yearly profit. A high P/E usually means investors expect profits to grow quickly — or that the stock is expensive.",
        "example": "A P/E of 30 means you pay $30 for every $1 of yearly profit. A utility might trade at 12, a fast-growing tech company at 40+.",
    },
    {
        "term": "Dividend",
        "short": "Cash a company pays its shareholders",
        "definition": "A dividend is a cash payment a company makes to its shareholders out of its profits, usually every three months. The 'dividend yield' is the yearly payout divided by the share price.",
        "example": "A $100 stock that pays $3 a year has a 3% dividend yield. Growth companies like Amazon usually pay none and reinvest profits instead.",
    },
    {
        "term": "Volatility",
        "short": "How much the price bounces around",
        "definition": "Volatility measures how wildly a price swings from day to day. Higher volatility means bigger moves — both up and down. In this app it is shown as a yearly percentage, and bucketed as calm, moderate, choppy or wild.",
        "example": "A coin that swings ±5% a day is far more volatile than a utility stock that typically moves ±0.8%. Higher volatility means more risk and more opportunity.",
    },
    {
        "term": "RSI (Relative Strength Index)",
        "short": "A 0–100 'how hot is it' gauge",
        "definition": "RSI compares recent gains with recent losses over about two weeks, on a scale from 0 to 100. Above 70 is called 'overbought' (it has run up fast), below 30 is 'oversold' (it has fallen fast). In the middle it is neutral.",
        "example": "An RSI of 78 means buyers have been very aggressive — the price could cool off. An RSI of 22 means sellers may be exhausted — though it can stay low for a long time.",
    },
    {
        "term": "Moving average",
        "short": "The average price over the last N days",
        "definition": "A moving average is the average closing price over a set number of days, recalculated every day. It smooths out the daily noise so you can see the trend. The 50-day average shows the recent trend; the 200-day average shows the long-term trend.",
        "example": "If the price is above its 50-day average, the recent trend is usually described as up. If the 50-day crosses above the 200-day, traders call it a 'golden cross' — and a 'death cross' when it crosses below.",
    },
    {
        "term": "Drawdown",
        "short": "How far a price has fallen from its peak",
        "definition": "A drawdown is the drop from a price's highest point to a later low. 'Max drawdown' is the worst such fall over a period — it tells you how painful it would have been to buy at the top.",
        "example": "A stock that goes from $100 to $60 has a 40% drawdown — even if it later climbs back to $120.",
    },
    {
        "term": "Bull and bear markets",
        "short": "Long rising or falling stretches",
        "definition": "A bull market is a long stretch of rising prices and optimism. A bear market is a long stretch of falling prices, usually defined as a drop of 20% or more from the peak.",
        "example": "Crypto has had several 50%+ bear markets between bull runs. Knowing which one you're in only works with hindsight.",
    },
    {
        "term": "All-time high (ATH)",
        "short": "The highest price ever reached",
        "definition": "The all-time high is the highest price an asset has ever traded at. Being 'x% below its ATH' means the price would need to rise by that percentage to get back to its peak.",
        "example": "If Bitcoin's ATH is $120,000 and it trades at $60,000, it is 50% below its all-time high.",
    },
    {
        "term": "Volume",
        "short": "How much changed hands",
        "definition": "Volume is the amount of an asset bought and sold in a period. Big volume means lots of buyers and sellers are active, which makes price moves more meaningful.",
        "example": "A 5% jump on triple the usual volume is taken more seriously than the same jump on thin trading.",
    },
    {
        "term": "Beta",
        "short": "How much a stock moves with the market",
        "definition": "Beta measures how much a stock tends to move when the overall market moves. A beta of 1.0 means it moves roughly in line with the market; above 1 means it's jumpier; below 1 means it's steadier.",
        "example": "A beta of 1.5 means that if the S&P 500 falls 1%, this stock has historically tended to fall about 1.5%.",
    },
    {
        "term": "Correlation",
        "short": "How closely two assets move together",
        "definition": "Correlation is a number between -1 and +1 showing whether two assets tend to rise and fall at the same time. It's how you tell whether two investments actually diversify each other.",
        "example": "+0.8: they usually move together. Near 0: they march to their own beat. Negative: they often move in opposite directions.",
    },
    {
        "term": "Monte Carlo simulation",
        "short": "A 'what could happen' range, not a forecast",
        "definition": "A Monte Carlo simulation reruns thousands of random versions of an asset's recent ups and downs to show a plausible range of future prices. It shows possibilities, not predictions.",
        "example": "The 'possible 30-day range' shows where 80% of 1,000 simulated paths landed — from a bad case (10th percentile) to a good case (90th).",
    },
]


def flow_glossary(console: Console) -> None:
    items = [MenuItem(g["term"], g["short"], g["term"]) for g in GLOSSARY]
    by_term = {g["term"]: g for g in GLOSSARY}
    while True:
        choice = Menu(
            "Glossary — investing words in plain English",
            items,
            filterable=True,
            filter_hint="Type to search...",
            help_text="↑/↓ navigate • enter read • esc back",
        ).run()
        if choice is None:
            return
        g = by_term.get(choice)
        if g is None:
            continue
        body = Text()
        body.append(g["definition"])
        body.append("\n\n")
        body.append("For example: ", style="bold cyan")
        body.append(g["example"])
        console.print()
        console.print(
            Panel(body, title=g["term"], title_align="left", border_style="cyan", box=box.ROUNDED, padding=(1, 2))
        )
        pause()


# ---- About -------------------------------------------------------------------
def flow_about(console: Console) -> None:
    lines = Text()
    lines.append(f"{APP_NAME} {VERSION}", style="bold")
    lines.append("\nA friendly terminal app for looking up any stock or cryptocurrency.\n\n")
    lines.append("Data sources (no API keys needed)\n", style="bold")
    lines.append("  • Crypto: CoinGecko public API, alternative.me Fear & Greed index, Google News headlines\n")
    lines.append("  • Stocks: Yahoo Finance (via yfinance, with Yahoo chart API and Stooq fallbacks)\n")
    lines.append("  • Market indexes and currency rates: Yahoo Finance\n\n")
    lines.append("Good to know\n", style="bold")
    lines.append("  • Prices can be delayed by a few minutes (crypto) or up to 15–20 minutes (stocks).\n")
    lines.append("  • Everything is plain-English explanation and arithmetic on past prices — no predictions.\n")
    lines.append("  • The header shows whether the US stock market is open, closed, pre-market or after-hours.\n")
    lines.append("  • Lookups are cached for 10 minutes so repeat views are instant; --offline uses only saved data.\n")
    lines.append("  • Watchlist and portfolio prices are fetched in parallel, with polite retries on hiccups.\n")
    lines.append("  • Daily digest (--digest) sums up your watchlist, paper portfolio, alerts and movers in one screen.\n")
    lines.append("  • Price alerts (--alert) flag when a price or today's % move crosses your line.\n")
    lines.append("  • Portfolio value history is saved once a day for a simple sparkline.\n")
    lines.append("  • Watchlist and portfolio can be exported/imported as CSV (--export-watchlist, --import-watchlist, etc.).\n")
    lines.append("  • Non-USD stocks show a rough USD equivalent using a cached daily exchange rate.\n")
    lines.append("  • Old cache files are cleared after 30 days of not being used.\n")
    lines.append("  • Your watchlist, paper portfolio, alerts, value history and recent lookups live in data.json next to the script.\n")
    lines.append("  • Saved reports go to the reports\\ folder.\n\n")
    lines.append(DISCLAIMER + "\n", style="bold yellow")
    lines.append("This app is for learning and curiosity. It is not a recommendation to buy or sell anything.")
    console.print()
    console.print(Panel(lines, title="About & disclaimer", title_align="left", border_style="cyan", box=box.ROUNDED, padding=(1, 2)))
    pause()


# ---------------------------------------------------------------------------
# Pickers & the report flow
# ---------------------------------------------------------------------------
def make_picker_items(kind: str, recent: Optional[list] = None, watchlist: Optional[list] = None) -> list[MenuItem]:
    catalog = CRYPTO_CATALOG if kind == "crypto" else STOCK_CATALOG
    watch_keys = {spec_key(w) for w in (watchlist or [])}
    items: list[MenuItem] = []
    shown: set[str] = set()

    def label_for(entry_name: str, entry_symbol: str) -> str:
        return f"{entry_name} ({entry_symbol})" if entry_symbol else entry_name

    for r in [x for x in (recent or []) if x.get("kind") == kind][:3]:
        key = spec_key(r)
        if key in shown:
            continue
        if kind == "crypto":
            entry = CRYPTO_BY_ID.get(str(r.get("id", "")).lower())
        else:
            entry = STOCK_BY_ID.get(str(r.get("id", "")).upper())
        desc = entry["desc"] if entry else "Recently viewed"
        spec = {"kind": kind, "id": r["id"], "name": r.get("name") or r["id"], "symbol": r.get("symbol") or ""}
        items.append(
            MenuItem(
                label_for(spec["name"], spec["symbol"]),
                desc,
                spec,
                section="Recent",
                badge="★" if key in watch_keys else "",
            )
        )
        shown.add(key)

    def add_entry(entry: dict, section: str) -> None:
        spec = catalog_spec(kind, entry)
        key = spec_key(spec)
        if key in shown:
            return
        items.append(
            MenuItem(
                label_for(entry["name"], entry["symbol"]),
                entry["desc"],
                spec,
                section=section,
                badge="★" if key in watch_keys else "",
            )
        )
        shown.add(key)

    for entry in catalog:
        if entry.get("rec"):
            add_entry(entry, "Recommended")
    for entry in catalog:
        if not entry.get("rec"):
            add_entry(entry, "More")
    return items


def make_custom_item(kind: str, text: str) -> Optional[MenuItem]:
    """The 'Look up "<text>"' row shown when a picker filter matches nothing."""
    t = (text or "").strip()
    if not t:
        return None
    if kind == "crypto":
        return MenuItem(
            f'Look up "{t}"',
            "Search CoinGecko for this coin",
            {"kind": "crypto", "id": None, "query": t, "name": t, "symbol": ""},
            section="Top Results",
            custom=True,
        )
    if re.fullmatch(r"[A-Za-z0-9^][A-Za-z0-9.\-^=]{0,14}", t):
        tick = _normalize_ticker(t)
        if not tick:
            return None
        return MenuItem(
            f'Look up "{t}" ({tick})',
            "Look this ticker up on Yahoo Finance",
            {"kind": "stock", "id": tick, "query": t, "name": tick, "symbol": tick},
            section="Top Results",
            custom=True,
        )
    return MenuItem(
        f'Look up "{t}"',
        "Search Yahoo Finance for this company",
        {"kind": "stock", "id": None, "query": t, "name": t, "symbol": ""},
        section="Top Results",
        custom=True,
    )


def pick_asset(kind: str, title: Optional[str] = None) -> Optional[dict]:
    data = load_data()
    items = make_picker_items(kind, data.get("recent") or [], data.get("watchlist") or [])
    if not title:
        title = "Select crypto to look up:" if kind == "crypto" else "Select stock to look up:"

    def factory(text: str) -> Optional[MenuItem]:
        return make_custom_item(kind, text)

    return Menu(
        title,
        items,
        filterable=True,
        custom_item_factory=factory,
        help_text="↑/↓ navigate • enter select • esc cancel",
    ).run()


def pick_kind(title: str = "What kind of asset?") -> Optional[str]:
    items = [
        MenuItem("Crypto", "A coin or token — Bitcoin, Ethereum, Dogecoin…", "crypto"),
        MenuItem("Stock", "A company share — Apple, Nvidia, Tesla…", "stock"),
    ]
    return Menu(
        title, items, filterable=False, help_text="↑/↓ navigate • enter select • esc cancel"
    ).run()


def _pick_any_asset(console: Console, title: str = "Pick an asset") -> Optional[dict]:
    kind = pick_kind(title)
    if kind is None:
        return None
    spec = pick_asset(kind)
    if spec is None:
        return None
    return spec


def _error_menu(title: str, message: str, retry: bool = True) -> str:
    console = make_console()
    console.print()
    console.print(Panel(Text(message), title=title, title_align="left", border_style="red", box=box.ROUNDED))
    items: list[MenuItem] = []
    if retry:
        items.append(MenuItem("Retry", "Try fetching it again", "retry"))
    items.append(MenuItem("Back", "Go back", "back"))
    items.append(MenuItem("Quit", "Exit StockCrypto", "quit"))
    choice = Menu(title, items, filterable=False, inline=True, help_text="↑/↓ navigate • enter select • esc back").run()
    return choice or "back"


def _fetch_and_analyze(spec: dict, force: bool = False) -> tuple[dict, dict]:
    asset = load_asset(spec, force=force)
    bench = benchmark_for(asset)
    m = analyze(asset, bench)
    return asset, m


def flow_lookup(spec: dict, console: Console) -> str:
    """Resolve -> load -> render report -> after-report menu.

    Returns "another" (reopen picker), "pick_again" (bad symbol -> picker) or "back".
    Raises _Quit when the user chooses Quit.
    """
    force = False
    while True:
        try:
            with spinner(console, "Fetching live data…"):
                resolved = resolve_spec(spec)
                asset, m = _fetch_and_analyze(resolved, force=force)
            break
        except UnknownAsset:
            shown = spec.get("query") or spec.get("id") or "that"
            choice = _error_menu(
                "Not found",
                f"Couldn't find '{shown}' — check the spelling or pick from the list.",
                retry=False,
            )
            if choice == "quit":
                raise _Quit
            return "pick_again"
        except NetworkError as exc:
            choice = _error_menu("Couldn't load data", str(exc), retry=True)
            if choice == "retry":
                force = True
                continue
            if choice == "quit":
                raise _Quit
            return "pick_again"
    add_recent(spec_from_asset(asset))
    render_report(asset, m, console)
    if sys.stdin.isatty() and sys.stdout.isatty():
        return flow_after_report(asset, m, console)
    return "back"


def flow_after_report(asset: dict, m: dict, console: Console) -> str:
    """Menu shown after a report. Returns "another" or "back"; raises _Quit."""
    while True:
        spec = spec_from_asset(asset)
        in_wl = in_watchlist(spec)
        items = [
            MenuItem("Look up another", "Pick another coin or stock", "another"),
            MenuItem("Compare with this asset", "Put it head-to-head with something else", "compare"),
            MenuItem("Live ticker", "Watch this price refresh every minute", "live"),
            MenuItem(
                "Remove from watchlist" if in_wl else "Add to watchlist",
                "Stop tracking it on your watchlist" if in_wl else "Track it with live prices on your watchlist",
                "watch",
            ),
            MenuItem("Add to portfolio", "Record pretend units you own", "portfolio"),
            MenuItem("Set price alert", "Get flagged when this price or today's move crosses a line", "alert"),
            MenuItem("Save report (.txt)", "Plain-text copy saved in the reports folder", "save_txt"),
            MenuItem("Save HTML report", "A self-contained page with a chart, saved in the reports folder", "save_html"),
            MenuItem("Save history CSV", "1 year of daily prices for spreadsheets", "save_csv"),
            MenuItem("Quit", "Exit StockCrypto", "quit"),
        ]
        choice = Menu(
            "What next?", items, filterable=False, inline=True, help_text="↑/↓ navigate • enter select • esc back"
        ).run()
        if choice is None:
            return "back"
        if choice == "another":
            return "another"
        if choice == "quit":
            raise _Quit
        if choice == "compare":
            flow_compare(console, prefill=spec)
        elif choice == "live":
            flow_live_ticker(spec, console)
        elif choice == "watch":
            now_in = toggle_watchlist(spec)
            console.print(
                Text(
                    f"{'★ Added to' if now_in else 'Removed from'} watchlist: {asset.get('name')} ({asset.get('symbol')})",
                    style="bold green" if now_in else "bold yellow",
                )
            )
            pause()
        elif choice == "portfolio":
            add_holding_flow(spec, console, asset=asset)
        elif choice == "alert":
            _prompt_and_add_alert(spec, console)
        elif choice.startswith("save_"):
            kind = choice.split("_", 1)[1]
            try:
                path = save_report(asset, m, kind)
                console.print(Text(f"Saved {kind.upper()} report → {path}", style="bold green"))
            except Exception as exc:
                console.print(Text(f"Couldn't save the report: {exc}", style="bold red"))
            pause()


def run_pick_and_report(kind: str, console: Console) -> None:
    title = "Select crypto to look up:" if kind == "crypto" else "Select stock to look up:"
    while True:
        spec = pick_asset(kind, title=title)
        if spec is None:
            return
        result = flow_lookup(spec, console)
        if result == "back":
            return


def flow_overview(console: Console) -> None:
    force = False
    while True:
        try:
            with spinner(console, "Gathering the market picture…"):
                data, stale_at = fetch_overview(force=force)
            break
        except NetworkError as exc:
            choice = _error_menu("Couldn't load the market overview", str(exc), retry=True)
            if choice == "retry":
                force = True
                continue
            if choice == "quit":
                raise _Quit
            return
    if stale_at is not None:
        data = {**data, "stale": True, "stale_at": stale_at.strftime("%Y-%m-%d %H:%M")}
    render_overview(data, console)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    while True:
        choice = Menu(
            "Market overview — what next?",
            [
                MenuItem("Look up an asset", "Open a crypto or stock report", "lookup"),
                MenuItem("Refresh", "Fetch the latest market picture", "refresh"),
                MenuItem("Back", "Return to the main menu", "back"),
            ],
            filterable=False,
            inline=True,
            help_text="↑/↓ navigate • enter select • esc back",
        ).run()
        if choice == "lookup":
            kind = pick_kind("Look up — what kind of asset?")
            if kind is None:
                continue
            run_pick_and_report(kind, console)
        elif choice == "refresh":
            flow_overview(console)
            return
        else:
            return


def flow_compare(console: Console, prefill: Optional[dict] = None) -> None:
    first: Optional[dict] = prefill
    while True:
        if first is None:
            first = _pick_any_asset(console, "Compare — pick the first asset")
            if first is None:
                return
        second = _pick_any_asset(console, "Compare — pick the second asset")
        if second is None:
            if prefill is not None:
                return
            first = None
            continue
        try:
            with spinner(console, "Fetching both assets…"):
                a1, a2 = fetch_assets_parallel([resolve_spec(first), resolve_spec(second)])
        except UnknownAsset as exc:
            console.print(Text(f"Couldn't find one of those assets ({exc}) — try again.", style="bold red"))
            pause()
            first = prefill
            continue
        except NetworkError as exc:
            console.print(Panel(Text(str(exc)), title="Couldn't load data", title_align="left", border_style="red", box=box.ROUNDED))
            pause()
            first = prefill
            continue
        try:
            with spinner(console, "Crunching the numbers…"):
                res = compare_assets(a1, a2)
        except Exception as exc:
            console.print(Text(f"Couldn't compare those two: {exc}", style="bold red"))
            pause()
            first = prefill
            continue
        render_compare(a1, a2, res, console)
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return
        choice = Menu(
            "Compare again?",
            [
                MenuItem("Compare again", "Pick two assets", "again"),
                MenuItem("Back", "Return", "back"),
            ],
            filterable=False,
            inline=True,
            help_text="↑/↓ navigate • enter select • esc back",
        ).run()
        if choice != "again":
            return
        first = None


def main_menu() -> Optional[str]:
    base = [
        MenuItem("Crypto", "Look up a coin — price, trend, risk and plain-English summary", "crypto"),
        MenuItem("Stock", "Look up a company — price, fundamentals and plain-English summary", "stock"),
        MenuItem("Daily digest", "Your watchlist, portfolio, alerts and movers in one screen", "digest"),
        MenuItem("Market overview", "Crypto market, fear & greed, movers and the big stock indexes", "overview"),
        MenuItem("Compare", "Put two assets head-to-head — returns, risk, correlation", "compare"),
        MenuItem("Watchlist", "Your saved assets with live prices", "watchlist"),
        MenuItem("Portfolio", "Your pretend holdings — total value, profit/loss, allocation", "portfolio"),
        MenuItem("More...", "Show extra tools — price alerts, live ticker, glossary, about", "__more__"),
    ]
    expanded = base[:-1] + [
        MenuItem("Price alerts", "Get flagged when a price or daily move crosses your line", "alerts"),
        MenuItem("Live ticker", "Watch one price refresh every minute in the terminal", "live"),
        MenuItem("Glossary", "Plain-English explanations of investing jargon", "glossary"),
        MenuItem("About & disclaimer", "Version, data sources and the fine print", "about"),
    ]
    return Menu(
        f"{APP_NAME} {VERSION}  ·  {market_status()['short']}",
        base,
        filterable=False,
        expanded_items=expanded,
        help_text="↑/↓ navigate • enter select • esc quit",
    ).run()


def interactive_main(console: Console) -> int:
    while True:
        choice = main_menu()
        if choice is None or choice == "quit":
            return 0
        try:
            if choice in ("crypto", "stock"):
                run_pick_and_report(choice, console)
            elif choice == "digest":
                flow_digest(console)
            elif choice == "alerts":
                flow_alerts(console)
            elif choice == "overview":
                flow_overview(console)
            elif choice == "compare":
                flow_compare(console)
            elif choice == "watchlist":
                flow_watchlist(console)
            elif choice == "portfolio":
                flow_portfolio(console)
            elif choice == "live":
                kind = pick_kind("Live ticker — what kind of asset?")
                if kind is None:
                    continue
                spec = pick_asset(kind)
                if spec is None:
                    continue
                try:
                    resolved = resolve_spec(spec)
                except (UnknownAsset, NetworkError) as exc:
                    console.print(Text(f"Couldn't find that asset: {exc}", style="bold red"))
                    pause()
                    continue
                flow_live_ticker(resolved, console)
            elif choice == "glossary":
                flow_glossary(console)
            elif choice == "about":
                flow_about(console)
        except _Quit:
            return 0


# ---------------------------------------------------------------------------
# Direct mode & CLI
# ---------------------------------------------------------------------------
def _name_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def resolve_direct(text: str) -> dict:
    """Turn a typed word like 'AAPL', 'bitcoin' or 'apple' into a spec."""
    q = (text or "").strip()
    if not q:
        raise UnknownAsset("Nothing to look up.")
    ql = q.lower()
    t = _normalize_ticker(q)
    # An all-caps stock ticker wins over a crypto coin with the same letters:
    # DASH is DoorDash, while "dash" or "Dash" is the Dash coin.
    if q == q.upper() and t in STOCK_BY_ID:
        return catalog_spec("stock", STOCK_BY_ID[t])
    for c in CRYPTO_CATALOG:
        if ql in (c["id"].lower(), c["name"].lower(), c["symbol"].lower()):
            return catalog_spec("crypto", c)
    if t in STOCK_BY_ID:
        return catalog_spec("stock", STOCK_BY_ID[t])
    if len(ql) >= 3:
        for c in CRYPTO_CATALOG:
            if c["name"].lower().startswith(ql):
                return catalog_spec("crypto", c)
        for s in STOCK_CATALOG:
            if s["name"].lower().startswith(ql):
                return catalog_spec("stock", s)
        qkey = _name_key(q)
        if len(qkey) >= 3:
            for c in CRYPTO_CATALOG:
                if _name_key(c["name"]).startswith(qkey):
                    return catalog_spec("crypto", c)
            for s in STOCK_CATALOG:
                if _name_key(s["name"]).startswith(qkey):
                    return catalog_spec("stock", s)
    if re.fullmatch(r"[A-Za-z0-9^][A-Za-z0-9.\-^=]{0,14}", q) and (q.upper() == q or len(q) <= 5):
        return {"kind": "stock", "id": t, "name": t, "symbol": t}
    if " " in q and re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-&' ]{0,40}", q):
        # Looks like a company name ("Coca Cola") — Yahoo search resolves it.
        return {"kind": "stock", "id": None, "query": q, "name": q, "symbol": ""}
    return {"kind": "crypto", "id": None, "query": q, "name": q, "symbol": ""}


def _load_direct(text: str, console: Console) -> dict:
    spec = resolve_direct(text)
    try:
        if not spec.get("id"):
            spec = resolve_spec(spec)
        with spinner(console, "Fetching live data…"):
            return load_asset(spec)
    except UnknownAsset:
        # A word can be a coin on one provider and a ticker/company on the other.
        alt: Optional[dict] = None
        if spec["kind"] == "stock":
            try:
                cid, name, symbol = search_crypto(text)
                alt = {"kind": "crypto", "id": cid, "name": name, "symbol": symbol}
            except (UnknownAsset, NetworkError):
                alt = None
        else:
            try:
                symbol, name = resolve_stock_query(text)
                alt = {"kind": "stock", "id": symbol, "name": name, "symbol": symbol}
            except (UnknownAsset, NetworkError):
                alt = None
        if alt is None:
            raise
        with spinner(console, "Fetching live data…"):
            return load_asset(alt)


def flow_direct(text: str, console: Console) -> int:
    try:
        asset = _load_direct(text, console)
        with spinner(console, "Crunching the numbers…"):
            bench = benchmark_for(asset)
            m = analyze(asset, bench)
    except UnknownAsset:
        console.print(
            Text(
                f"Couldn't find '{text}' — check the spelling, or try a ticker like AAPL or a coin like bitcoin.",
                style="bold red",
            )
        )
        return 1
    except NetworkError as exc:
        msg = str(exc)
        if "offline" in msg.lower():
            hint = ""
        elif OFFLINE:
            hint = "\n\nOffline mode is on — this asset isn't saved yet."
        else:
            hint = "\n\nCheck your internet connection, then try again."
        console.print(
            Panel(
                Text(msg + hint),
                title="Couldn't load data",
                title_align="left",
                border_style="red",
                box=box.ROUNDED,
            )
        )
        return 1
    add_recent(spec_from_asset(asset))
    render_report(asset, m, console)
    return 0


def flow_compare_direct(a_text: str, b_text: str, console: Console) -> int:
    try:
        # Both lookups are independent, so fetch them at the same time.
        sink = make_console(file=io.StringIO(), force_terminal=False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_load_direct, a_text, sink)
            f2 = pool.submit(_load_direct, b_text, sink)
            a1 = f1.result()
            a2 = f2.result()
    except UnknownAsset as exc:
        console.print(
            Text(
                f"Couldn't find one of those assets ({exc}). Check the spelling and try again.",
                style="bold red",
            )
        )
        return 1
    except NetworkError as exc:
        console.print(
            Panel(
                Text(str(exc)),
                title="Couldn't load data",
                title_align="left",
                border_style="red",
                box=box.ROUNDED,
            )
        )
        return 1
    with spinner(console, "Crunching the numbers…"):
        res = compare_assets(a1, a2)
    render_compare(a1, a2, res, console)
    return 0


def _asset_json(asset: dict, m: dict) -> dict:
    returns = m.get("returns") or {}
    bench_returns = m.get("bench_returns") or {}
    currency = asset.get("currency") or "USD"
    price = safe_float(asset.get("price"))
    return {
        "name": asset.get("name") or asset.get("symbol") or "",
        "symbol": asset.get("symbol") or "",
        "kind": asset.get("kind") or "stock",
        "id": asset.get("id") or "",
        "price": price,
        "price_usd": convert_to_usd(price, currency),
        "change_pct": safe_float(asset.get("change_pct")),
        "currency": currency,
        "exchange": asset.get("exchange") or "",
        "source": asset.get("source") or "",
        "fetched_at": asset.get("fetched_at") or "",
        "stale": bool(asset.get("stale")),
        "stale_at": asset.get("stale_at"),
        "returns": {
            "7d": returns.get(7),
            "30d": returns.get(30),
            "90d": returns.get(90),
            "1y": returns.get(365),
        },
        "benchmark": {
            "name": benchmark_name(asset.get("kind", "stock")),
            "returns": {
                "7d": bench_returns.get(7),
                "30d": bench_returns.get(30),
                "90d": bench_returns.get(90),
                "1y": bench_returns.get(365),
            },
        },
        "volatility": m.get("vol_ann"),
        "volatility_label": m.get("vol_bucket"),
        "max_drawdown": m.get("max_dd"),
        "rsi": m.get("rsi"),
        "rsi_label": m.get("rsi_label"),
        "summary": m.get("summary") or "",
        "news": [
            {"title": n.get("title"), "publisher": n.get("publisher"), "date": n.get("date"), "url": n.get("url")}
            for n in (asset.get("news") or [])[:5]
        ],
        "disclaimer": DISCLAIMER,
    }


def _run_json(args: Any) -> int:
    """Machine-readable output for scripts: one JSON document on stdout."""
    sink = make_console(file=io.StringIO(), force_terminal=False)
    try:
        if args.export_watchlist:
            out, count = export_watchlist_csv(args.export_watchlist)
            payload = {"exported": count, "path": str(out), "disclaimer": DISCLAIMER}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.import_watchlist:
            added, skipped = import_watchlist_csv(args.import_watchlist)
            payload = {"added": added, "skipped": skipped, "disclaimer": DISCLAIMER}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.export_portfolio:
            out, count = export_portfolio_csv(args.export_portfolio)
            payload = {"exported": count, "path": str(out), "disclaimer": DISCLAIMER}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.import_portfolio:
            added, updated, skipped = import_portfolio_csv(args.import_portfolio)
            payload = {"added": added, "updated": updated, "skipped": skipped, "disclaimer": DISCLAIMER}
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.digest:
            print(json.dumps(build_digest(), ensure_ascii=False, indent=2))
            return 0
        if args.portfolio:
            math_, history, _qm = compute_portfolio()
            print(json.dumps(_portfolio_json(math_, history), ensure_ascii=False, indent=2))
            return 0
        if args.alert:
            cmd = str(args.alert[0]).strip().lower()
            if cmd == "list":
                payload = {"alerts": load_data().get("alerts") or [], "disclaimer": DISCLAIMER}
                print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0
            if cmd == "check":
                triggered = check_alerts()
                payload = {
                    "triggered": triggered,
                    "alerts": load_data().get("alerts") or [],
                    "disclaimer": DISCLAIMER,
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0
            sys.stderr.write("Error: --json --alert supports 'list' or 'check'.\n")
            return 2
        if args.overview:
            data, stale_at = fetch_overview()
            if stale_at is not None:
                data = {**data, "stale": True, "stale_at": stale_at.strftime("%Y-%m-%d %H:%M")}
            payload = dict(data)
            payload.setdefault("stale", False)
            payload["disclaimer"] = DISCLAIMER
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.compare:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_load_direct, args.compare[0], sink)
                f2 = pool.submit(_load_direct, args.compare[1], sink)
                a1 = f1.result()
                a2 = f2.result()
            res = compare_assets(a1, a2)
            payload = {
                "a": _asset_json(a1, analyze(a1, None)),
                "b": _asset_json(a2, analyze(a2, None)),
                "comparison": {
                    "returns": {
                        label: {"a": pair[0], "b": pair[1]}
                        for label, pair in res["returns"].items()
                    },
                    "volatility": {"a": res.get("vol_a"), "b": res.get("vol_b")},
                    "max_drawdown": {"a": res.get("dd_a"), "b": res.get("dd_b")},
                    "correlation": res.get("corr"),
                    "verdict": res.get("verdict") or "",
                },
                "disclaimer": DISCLAIMER,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if args.asset:
            asset = _load_direct(args.asset, sink)
            bench = benchmark_for(asset)
            m = analyze(asset, bench)
            print(json.dumps(_asset_json(asset, m), ensure_ascii=False, indent=2))
            return 0
    except UnknownAsset as exc:
        sys.stderr.write(f"Error: couldn't find that asset ({exc}).\n")
        return 1
    except NetworkError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    except _Quit:
        return 0
    sys.stderr.write("Error: --json needs an asset, --compare A B, --overview, --digest, --portfolio or --alert list/check.\n")
    return 2


def run_alert_cli(tokens: list[str], console: Console) -> int:
    """Handle `--alert ...` from the command line: add, list, check, remove."""
    tokens = [str(t) for t in (tokens or []) if str(t).strip()]
    if not tokens:
        console.print(Text("Usage: StockCrypto --alert AAPL above 200 | --alert list | --alert check | --alert remove N", style="dim"))
        return 2
    cmd = tokens[0].strip().lower()
    if cmd == "list":
        render_alerts_table(load_data().get("alerts") or [], console)
        console.print(Text("  " + DISCLAIMER, style="dim"))
        return 0
    if cmd == "check":
        with spinner(console, "Checking prices against your alerts…"):
            triggered = check_alerts()
        render_alerts_table(load_data().get("alerts") or [], console)
        if triggered:
            render_alert_banner(triggered, console)
        else:
            console.print(Text("No alerts triggered — nothing crossed its line yet.", style="dim"))
        console.print(Text("  " + DISCLAIMER, style="dim"))
        return 0
    if cmd == "remove":
        if len(tokens) < 2:
            console.print(Text("Which alert number? Example: StockCrypto --alert remove 1", style="bold red"))
            return 2
        try:
            index = int(tokens[1])
        except ValueError:
            console.print(Text("Alert number must be a whole number.", style="bold red"))
            return 2
        removed = remove_alert(index)
        if removed is None:
            console.print(Text(f"There's no alert #{index}. Run 'StockCrypto --alert list' to see them.", style="bold red"))
            return 1
        console.print(Text(f"Removed alert: {describe_alert(removed)}", style="bold yellow"))
        console.print(Text("  " + DISCLAIMER, style="dim"))
        return 0
    if cmd == "add":
        tokens = tokens[1:]
    if len(tokens) < 3:
        console.print(
            Text("To add an alert: StockCrypto --alert AAPL above 200  (direction: above, below, up or down)", style="bold red")
        )
        return 2
    asset_text, direction, value_text = tokens[0], tokens[1].strip().lower(), tokens[2]
    if direction not in ALERT_DIRECTIONS:
        console.print(Text(f"Direction must be one of: {', '.join(ALERT_DIRECTIONS)}", style="bold red"))
        return 2
    try:
        threshold = float(value_text.replace(",", "").replace("$", "").replace("%", ""))
    except ValueError:
        console.print(Text(f"'{value_text}' doesn't look like a number.", style="bold red"))
        return 2
    try:
        spec = resolve_spec(resolve_direct(asset_text))
        alert = add_alert(spec, direction, threshold)
    except (UnknownAsset, NetworkError, ValueError) as exc:
        console.print(Text(f"Couldn't add that alert: {exc}", style="bold red"))
        return 1
    console.print(Text(f"Alert saved: {describe_alert(alert)}", style="bold green"))
    console.print(Text("Check it any time with: StockCrypto --alert check", style="dim"))
    console.print(Text("  " + DISCLAIMER, style="dim"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Look up any cryptocurrency or stock — live data and a plain-English report, right in your terminal.",
        epilog=(
            "Examples:\n"
            "  StockCrypto                  open the interactive menu\n"
            "  StockCrypto AAPL             report for Apple\n"
            "  StockCrypto bitcoin          report for Bitcoin\n"
            "  StockCrypto --compare AAPL bitcoin\n"
            "  StockCrypto --overview       market overview\n"
            "  StockCrypto --digest         your daily digest: watchlist, portfolio, alerts, movers\n"
            "  StockCrypto --portfolio      paper portfolio summary and value history\n"
            "  StockCrypto --alert AAPL above 200   add a price alert\n"
            "  StockCrypto --alert check    check your alerts against the latest prices\n"
            "  StockCrypto --live ethereum  live ticker (refreshes every 60s by default)\n"
            "  StockCrypto --live AAPL --interval 30   refresh every 30 seconds\n"
            "  StockCrypto --json AAPL      report as JSON for scripts\n"
            "  StockCrypto --export-watchlist watchlist.csv   save watchlist to CSV\n"
            "  StockCrypto --import-portfolio portfolio.csv   load holdings from CSV\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("asset", nargs="?", help="ticker or coin name for a direct report (e.g. AAPL, bitcoin)")
    parser.add_argument("--version", action="store_true", help="show version and exit")
    parser.add_argument("--offline", action="store_true", help="use saved data only — no internet requests")
    parser.add_argument("--overview", action="store_true", help="print the market overview and exit")
    parser.add_argument("--digest", action="store_true", help="print your daily digest (watchlist, portfolio, alerts, movers) and exit")
    parser.add_argument("--portfolio", action="store_true", help="print your paper portfolio summary and exit")
    parser.add_argument(
        "--alert", nargs="+", metavar="ARG",
        help="price alerts: '--alert AAPL above 200', '--alert list', '--alert check', '--alert remove N'",
    )
    parser.add_argument("--export-watchlist", metavar="FILE", help="save your watchlist to a CSV file and exit")
    parser.add_argument("--import-watchlist", metavar="FILE", help="add assets to your watchlist from a CSV file and exit")
    parser.add_argument("--export-portfolio", metavar="FILE", help="save your paper portfolio to a CSV file and exit")
    parser.add_argument("--import-portfolio", metavar="FILE", help="load holdings into your paper portfolio from a CSV file and exit")
    parser.add_argument("--compare", nargs=2, metavar=("ASSET_A", "ASSET_B"), help="compare two assets")
    parser.add_argument("--live", metavar="ASSET", help="live ticker for one asset")
    parser.add_argument(
        "--interval", type=float, default=60.0, metavar="SECONDS",
        help="live ticker refresh interval in seconds (default 60)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="print JSON instead of the terminal report (with an asset, --compare, --overview, --digest, --portfolio, --alert, or CSV flags)",
    )
    parser.add_argument("--no-color", action="store_true", help="turn off colours")
    return parser


def dependency_versions_match() -> bool:
    """Return whether installed packages match the versions in requirements.txt."""
    requirements = BASE_DIR / "requirements.txt"
    if not requirements.is_file():
        return True

    for raw_line in requirements.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "==" not in line:
            continue
        package, expected = (part.strip() for part in line.split("==", 1))
        package = re.split(r"[<>=!~;\[]", package, maxsplit=1)[0].strip()
        if not package or not expected:
            continue
        try:
            installed = importlib_metadata.version(package)
        except importlib_metadata.PackageNotFoundError:
            return False
        if installed != expected:
            return False
    return True


def _main_impl(argv: Optional[list[str]] = None) -> int:
    global OFFLINE
    _configure_stdio()
    enable_windows_ansi()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {VERSION}")
        return 0
    if not dependency_versions_match():
        sys.stderr.write(
            "\nStockCrypto needs an update. Run the installer again:\n"
            "  Windows: install.ps1\n"
            "  macOS/Linux: ./install.sh\n\n"
        )
        return 1
    OFFLINE = bool(args.offline)
    if args.no_color:
        os.environ["NO_COLOR"] = "1"
    if args.json:
        return _run_json(args)
    console = make_console()
    try:
        if args.export_watchlist:
            try:
                out, count = export_watchlist_csv(args.export_watchlist)
            except OSError as exc:
                console.print(Text(f"Couldn't export watchlist: {exc}", style="bold red"))
                return 1
            console.print(Text(f"Exported {count} watchlist asset(s) → {out}", style="bold green"))
            return 0
        if args.import_watchlist:
            try:
                added, skipped = import_watchlist_csv(args.import_watchlist)
            except (OSError, ValueError) as exc:
                console.print(Text(f"Couldn't import watchlist: {exc}", style="bold red"))
                return 1
            console.print(Text(f"Imported {added} watchlist asset(s), skipped {skipped}.", style="bold green"))
            return 0
        if args.export_portfolio:
            try:
                out, count = export_portfolio_csv(args.export_portfolio)
            except OSError as exc:
                console.print(Text(f"Couldn't export portfolio: {exc}", style="bold red"))
                return 1
            console.print(Text(f"Exported {count} holding(s) → {out}", style="bold green"))
            return 0
        if args.import_portfolio:
            try:
                added, updated, skipped = import_portfolio_csv(args.import_portfolio)
            except (OSError, ValueError) as exc:
                console.print(Text(f"Couldn't import portfolio: {exc}", style="bold red"))
                return 1
            console.print(
                Text(f"Imported portfolio: {added} added, {updated} updated, {skipped} skipped.", style="bold green")
            )
            return 0
        if args.digest:
            with spinner(console, "Putting your digest together…"):
                digest = build_digest()
            render_digest(digest, console)
            return 0
        if args.portfolio:
            with spinner(console, "Fetching your paper portfolio…"):
                math_, history, _qm = compute_portfolio()
            if not math_["rows"]:
                console.print(
                    Text("Your paper portfolio is empty — add holdings from the interactive Portfolio menu.", style="dim")
                )
                console.print(Text(DISCLAIMER, style="dim"))
                return 0
            render_portfolio(math_, console, history=history)
            return 0
        if args.alert:
            return run_alert_cli(args.alert, console)
        if args.overview:
            try:
                with spinner(console, "Gathering the market picture…"):
                    data, stale_at = fetch_overview()
            except NetworkError as exc:
                hint = "\n\nOffline mode is on — no market overview is saved yet." if OFFLINE else ""
                console.print(
                    Panel(
                        Text(str(exc) + hint),
                        title="Couldn't load the market overview",
                        title_align="left",
                        border_style="red",
                        box=box.ROUNDED,
                    )
                )
                return 1
            if stale_at is not None:
                data = {**data, "stale": True, "stale_at": stale_at.strftime("%Y-%m-%d %H:%M")}
            render_overview(data, console)
            return 0
        if args.compare:
            return flow_compare_direct(args.compare[0], args.compare[1], console)
        if args.live:
            try:
                spec = resolve_spec(resolve_direct(args.live))
            except (UnknownAsset, NetworkError) as exc:
                console.print(Text(f"Couldn't find '{args.live}': {exc}", style="bold red"))
                return 1
            flow_live_ticker(spec, console, interval=max(1.0, args.interval))
            return 0
        if args.asset:
            return flow_direct(args.asset, console)
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.print_help()
            return 0
        _clear_startup_screen(console)
        return interactive_main(console)
    except _Quit:
        return 0
    except KeyboardInterrupt:
        sys.stdout.write("\n")
        return 130


def main(argv: Optional[list[str]] = None) -> int:
    """Run StockCrypto in the current terminal without switching screen buffers."""
    return _main_impl(argv)


if __name__ == "__main__":
    raise SystemExit(main())



