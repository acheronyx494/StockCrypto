"""Installed command-line entry point for StockCrypto."""

from __future__ import annotations

from typing import Optional


def main(argv: Optional[list[str]] = None) -> int:
    """Delegate to the compatibility application while migration is in progress.

    The import is intentionally lazy: it avoids importing the legacy module
    when tooling only needs package metadata or package-level utilities.
    """
    from StockCrypto import main as legacy_main

    return legacy_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
