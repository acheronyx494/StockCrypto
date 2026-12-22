#!/usr/bin/env python3
"""Compatibility entry point for the modular StockCrypto package.

Existing commands and imports continue to work while the implementation lives
inside the stockcrypto.app module.
"""

from __future__ import annotations

import sys

from stockcrypto import app as _app


if __name__ == "__main__":
    raise SystemExit(_app.main())

# Preserve the historical import StockCrypto as sc API, including mutable
# module globals used by tests and integrations.
sys.modules[__name__] = _app
