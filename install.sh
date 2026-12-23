#!/bin/sh
# StockCrypto installer for macOS and Linux.
# Creates a local .venv, installs the dependencies, checks that everything
# imports, and puts a `StockCrypto` command on your PATH (via ~/.local/bin).
set -eu

DIR=$(cd -P "$(dirname "$0")" >/dev/null 2>&1 && pwd)
cd "$DIR"

if [ ! -f "StockCrypto.py" ]; then
    echo "StockCrypto.py wasn't found next to install.sh."
    echo "Keep the whole StockCrypto folder together and run ./install.sh again."
    exit 1
fi

if command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "Couldn't find Python. Install Python 3.12 or newer first:"
    echo "  macOS:  brew install python   (or https://www.python.org/downloads/)"
    echo "  Ubuntu: sudo apt install python3 python3-venv python3-pip"
    exit 1
fi

if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
    echo "StockCrypto needs Python 3.12 or newer, but $PY is older than that."
    echo "Install a newer Python and run ./install.sh again."
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "Creating a virtual environment in .venv ..."
    if ! "$PY" -m venv .venv; then
        echo "Couldn't create the virtual environment."
        echo "On Debian/Ubuntu you may need: sudo apt install python3-venv"
        exit 1
    fi
fi

echo "Installing dependencies ..."
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt

echo "Building the optional Rust history processor (Python fallback remains available) ..."
if ! .venv/bin/python -m pip install --quiet --no-deps -e .; then
    echo "The package install failed. Check the build output above and try again."
    exit 1
fi

echo "Checking the install ..."
if ! .venv/bin/python -c 'import numpy, pandas, scipy, rich, plotext, yfinance, requests' >/dev/null 2>&1; then
    echo "The packages installed, but importing them failed."
    echo "Try deleting the .venv folder and running ./install.sh again."
    exit 1
fi
RUST_STATUS=$(.venv/bin/python -c 'from stockcrypto.providers.normalize import RUST_ACCELERATION_AVAILABLE; print("enabled" if RUST_ACCELERATION_AVAILABLE else "Python fallback")')
echo "History processor: $RUST_STATUS"
if ! VERSION=$(.venv/bin/python -X utf8 StockCrypto.py --version); then
    echo "StockCrypto couldn't start after installing. Check the error above."
    exit 1
fi
echo "Installed $VERSION"

chmod +x StockCrypto.sh install.sh 2>/dev/null || true

# Put a symlink in ~/.local/bin so `StockCrypto` works from any folder.
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "$DIR/StockCrypto.sh" "$BIN_DIR/StockCrypto"

# Make sure ~/.local/bin is on PATH in the user's shell config.
case ":${PATH}:" in
    *":$BIN_DIR:"*) NEEDS_PATH=0 ;;
    *) NEEDS_PATH=1 ;;
esac

if [ "$NEEDS_PATH" = "1" ]; then
    case "${SHELL:-}" in
        *zsh) RC="$HOME/.zshrc" ;;
        *bash) RC="$HOME/.bashrc" ;;
        *) RC="$HOME/.profile" ;;
    esac
    LINE='export PATH="$HOME/.local/bin:$PATH"'
    touch "$RC"
    if ! grep -F "$LINE" "$RC" >/dev/null 2>&1; then
        printf '\n# Added by StockCrypto installer\n%s\n' "$LINE" >> "$RC"
        echo "Added ~/.local/bin to PATH in $RC"
    fi
fi

if [ -n "${RC:-}" ]; then
    echo
    echo "Done! Restart your terminal (or run: . \"$RC\") and type:"
else
    echo
    echo "Done! Restart your terminal and type:"
fi
echo "  StockCrypto"
echo "Try 'StockCrypto AAPL' for a single report or 'StockCrypto --help' for every option."
