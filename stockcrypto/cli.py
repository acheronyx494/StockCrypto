"""Installed command-line entry point for StockCrypto."""

from __future__ import annotations

from typing import Optional


def main(argv: Optional[list[str]] = None) -> int:
    """Start the application through its package module."""
    from .app import main as app_main

    return app_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
