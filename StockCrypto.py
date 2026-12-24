#!/usr/bin/env python3
"""Compatibility entry point for the modular StockCrypto package.

Existing commands and imports continue to work while the implementation lives
inside the stockcrypto.app module.
"""

from __future__ import annotations

import sys


if __name__ == "__main__":
    # Running the script goes through the lightweight CLI first so --version
    # and --help do not need to import the full application module.
    from stockcrypto.cli import main as _cli_main

    raise SystemExit(_cli_main())

from stockcrypto import app as _app

# Preserve the historical import StockCrypto as sc API, including mutable
# module globals used by tests and integrations.
sys.modules[__name__] = _app
