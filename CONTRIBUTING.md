# Contributing to StockCrypto

Thanks for wanting to help! StockCrypto is intentionally a **single-file, terminal-only
Python app** — `StockCrypto.py` holds the menus, data layer, analysis and rendering, and
the small launchers/installers just start it. Please keep it that way.

## Ground rules

- **One script.** Put app code in `StockCrypto.py`; don't split it into a package.
- **Terminal only.** No browser, GUI toolkit, web server or auto-opening files. Saved
  reports are plain files in `reports\`.
- **No API keys.** Live data must keep working with anonymous endpoints.
- **Plain English.** Every number gets a short explanation, and every report/view ends
  with `Not financial advice - prices can be delayed or wrong.`
- **No new languages or build steps.** Python plus the existing Shell/PowerShell/Batchfile
  launchers only. No Rust/Go/Node helpers, no bundlers.
- **Keep the pins.** In particular `plotext==5.3.2` (6.x breaks the charts).
- **Menus match the Ollama-style picker**: inline drawing, `▸` cursor bar, grey
  descriptions, `More...` expansion, numbered fallback when stdin is not a TTY.

## Getting set up

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Run the app:

```sh
python StockCrypto.py            # interactive menu
python StockCrypto.py AAPL       # one report
python StockCrypto.py --help     # all flags
```

## Running the tests

The test suite is fully offline (no network) and safe to run against your real
`data.json` — it backs the file up and restores it, and new feature tests use temporary
files.

```sh
python -X utf8 -m py_compile StockCrypto.py tests/test_offline.py
python -X utf8 tests/test_offline.py
```

You should see `ALL OFFLINE TESTS PASSED` at the end. CI runs the same commands on
Windows, macOS and Linux.

## Adding a feature

1. Add or extend tests in `tests/test_offline.py` first (monkeypatch the network
   helpers — never hit the network in tests).
2. Implement the feature in `StockCrypto.py`. Use the existing helpers:
   `_get_json` / `_cached_call` for HTTP + cache, `load_data` / `save_data` for
   `data.json`, `spinner` / `Menu` / `Panel` for UI, `DISCLAIMER` for the footer.
3. If it adds a CLI flag, wire it into `build_parser()`, `main()` and `_run_json()`,
   and document it in `--help`, `README.md` and `DESIGN.md`.
4. If it adds a `data.json` field, make sure missing fields default silently and only
   malformed values trigger a `data.json.bak` backup.
5. Update `CHANGELOG.md` under an `Unreleased` heading.
6. Run the compile step and full offline suite before opening a PR.

## Reporting bugs

Open an issue with:

- What you ran (command or menu path)
- What you expected and what happened instead
- Your OS, Python version and terminal (Windows Terminal, iTerm2, GNOME Terminal, …)

Never paste API tokens or anything private. StockCrypto uses no keys, so there's
nothing secret to redact from its config.

## Style

- Standard library + the pinned dependencies in `requirements.txt` only.
- Keep functions small and named in plain English; comments explain *why*, not *what*.
- Match the surrounding formatting (4-space indent, double quotes, type hints on new
  helpers where they help).
- Don't add emoji-heavy output; the terminal style is restrained and colour-coded
  (green up, red down, neutral grey).

## License

By contributing you agree your changes are released under the MIT License (see
`LICENSE`).
