# Contributing to StockCrypto

StockCrypto is a terminal-first Python application organized as a package. The
Python implementation is always the source of truth; the optional Rust extension
accelerates provider-history normalization without becoming a runtime requirement.

## Ground rules

- Keep the terminal-only experience and existing CLI behavior.
- Keep live data working without API keys.
- Keep the Python implementation functional on every supported platform, even when
  the Rust extension is not available.
- Rust is limited to isolated data-processing work behind a Python fallback. Do not
  make a Rust compiler a requirement for using StockCrypto.
- Keep dependency pins, especially `plotext==5.3.2` (6.x breaks the charts).
- Preserve the Ollama-style picker: inline drawing, `▸` cursor bar, grey descriptions,
  `More...` expansion, and numbered fallback when stdin is not a TTY.

## Getting set up

```sh
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

A Rust toolchain is optional for local development. If installed, the package build
will compile the PyO3 extension; otherwise the Python fallback is used.

Run the app:

```sh
python -m stockcrypto            # interactive menu
python -m stockcrypto AAPL       # one report
python -m stockcrypto --help     # all flags
```

## Running the tests

The offline tests do not contact market-data providers.

```sh
python -m compileall -q stockcrypto StockCrypto.py tests
python -X utf8 tests/test_offline.py
python -m unittest discover -s tests -p 'test_package.py' -v
```

CI also builds and smoke-tests the optional Rust extension on Windows, macOS, and
Linux. The release workflow must not claim macOS compatibility until that platform
has actually completed validation.

## Adding a feature

1. Add or extend offline tests first; mock network helpers rather than making live
   provider requests in tests.
2. Keep provider parsing and normalization in `stockcrypto/providers/`, analysis
   in `stockcrypto/analysis.py`, and UI orchestration in `stockcrypto/app.py`.
3. Keep Rust functions small, deterministic, and isolated behind a Python wrapper.
   Validate input lengths and non-finite values, and keep a tested Python fallback.
4. If a feature adds a CLI flag, wire it into the parser, runtime, JSON output, help,
   README, and DESIGN documentation.
5. If it adds a `data.json` field, default missing fields silently and back up only
   when malformed values require cleanup.
6. Update `CHANGELOG.md` and run the full offline suite before opening a PR.

## Submitting Contributions

Contributions must be submitted through GitHub Pull Requests.

1. Fork the repository and create a branch for your changes.
2. Make your changes and run the relevant tests.
3. Open a Pull Request against `main`.
4. Explain what changed and include the tests you ran and their results.

Please do not email or direct-message the maintainer to request permission to
contribute, pitch proposed changes, or arrange contribution work. If you have code
to contribute, submit a Pull Request directly.

All Pull Requests are subject to review and may be accepted, modified, or rejected.
Submitting a Pull Request does not guarantee that a change will be merged.

## Reporting bugs

Include the command or menu path, expected result, actual result, operating system,
Python version, and terminal. Never include private account data.

## Style

- Match surrounding formatting (4-space indentation, double quotes, useful type hints).
- Keep functions small; comments should explain why rather than restate the code.
- Keep terminal output restrained and colour-coded (green up, red down, neutral grey).

## License

By contributing you agree your changes are released under the MIT License (see
`LICENSE`).
