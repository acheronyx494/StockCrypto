"""Installed command-line entry point for StockCrypto."""

from __future__ import annotations

import sys
from typing import Optional


def _fast_main(argv: list[str]) -> Optional[int]:
    """Answer metadata-only invocations without loading the heavy app module."""
    if argv == ["--version"]:
        from .config import APP_NAME, VERSION

        print(f"{APP_NAME} {VERSION}")
        return 0
    if argv in (["--help"], ["-h"]):
        from .options import format_help

        sys.stdout.write(format_help())
        return 0
    if argv == ["upgrade"]:
        from .upgrade import run_upgrade

        return run_upgrade()
    return None


def main(argv: Optional[list[str]] = None) -> int:
    """Start the application through its package module."""
    args = list(sys.argv[1:] if argv is None else argv)
    fast = _fast_main(args)
    if fast is not None:
        return fast
    from .app import main as app_main

    return app_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
