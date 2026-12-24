"""Command-line argument parser shared by the app and fast startup paths."""

from __future__ import annotations

import argparse

from stockcrypto.config import APP_NAME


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


_HELP_TEXT = None


def format_help() -> str:
    """Return the cached formatted help text."""
    global _HELP_TEXT
    if _HELP_TEXT is None:
        _HELP_TEXT = build_parser().format_help()
    return _HELP_TEXT
