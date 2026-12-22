#!/bin/sh
# StockCrypto launcher for macOS and Linux.
# Finds Python (.venv first, then python3 / python) and runs the app.
set -u

# Work out where this script lives, following symlinks (e.g. ~/.local/bin/StockCrypto).
SOURCE=$0
while [ -L "$SOURCE" ]; do
    DIR=$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)
    SOURCE=$(readlink "$SOURCE")
    case $SOURCE in
        /*) ;;
        *) SOURCE=$DIR/$SOURCE ;;
    esac
done
DIR=$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)

if [ -x "$DIR/.venv/bin/python" ]; then
    PY="$DIR/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PY=python3
elif command -v python >/dev/null 2>&1; then
    PY=python
else
    echo "StockCrypto needs Python 3.12 or newer, but I couldn't find python3." >&2
    echo "Install Python with your package manager (or from https://www.python.org/downloads/)," >&2
    echo "then run ./install.sh in this folder." >&2
    exit 127
fi

if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
    echo "StockCrypto needs Python 3.12 or newer, but $PY is too old." >&2
    echo "Install a newer Python and run ./install.sh again." >&2
    exit 1
fi

exec "$PY" -X utf8 "$DIR/StockCrypto.py" "$@"
