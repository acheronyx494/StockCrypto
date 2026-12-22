"""Central application configuration and terminal style constants."""

import os
from pathlib import Path

APP_NAME = "StockCrypto"
VERSION = "1.3.0"
_SOURCE_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_HOME = _SOURCE_ROOT if (_SOURCE_ROOT / "requirements.txt").is_file() else Path.home() / ".stockcrypto"
BASE_DIR = Path(os.environ.get("STOCKCRYPTO_HOME", str(_DEFAULT_HOME))).expanduser()
REPORTS_DIR = BASE_DIR / "reports"
CACHE_DIR = BASE_DIR / "cache"
DATA_FILE = BASE_DIR / "data.json"

CACHE_TTL = 600
OVERVIEW_TTL = 300
CACHE_MAX_AGE_DAYS = 30
CACHE_MAX_FILES = 200
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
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

EXCHANGE_SUFFIXES = {
    "T", "L", "TO", "V", "HK", "DE", "F", "SG", "MU", "BE", "DU", "HM", "HA",
    "AX", "NS", "BO", "KS", "KQ", "TW", "TWO", "SS", "SZ", "SW", "PA", "AS",
    "BR", "LS", "MC", "MI", "ST", "OL", "CO", "HE", "VI", "WA", "IS", "SN",
    "SA", "MX", "BA", "SI", "JK", "BK", "KL", "PS", "NZ", "AT", "TA", "PR",
    "BD", "CA", "SR", "AE", "QA", "RO", "TL", "IC", "IR",
}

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
