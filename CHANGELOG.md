# Changelog

All notable changes to StockCrypto are listed here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Run interactive terminal sessions in the alternate screen buffer and restore the previous shell view on exit.
- Keep help, version, JSON, and CSV import/export commands on normal stdout.

## [1.3.7] - 2026-12-23

### Added

- `stockcrypto upgrade` (also `StockCrypto upgrade`) checks GitHub for the latest release and pip-installs it if a newer version exists.

### Improved

- The `--help` output is now cached, so repeated `--help` calls no longer rebuild the parser each time (micro-benchmark on this machine: 0.78 ms per uncached call vs 0.0015 ms for a cached call).

## [1.3.6] - 2026-12-23

### Improved

- **Faster startup and metadata commands.** `StockCrypto --version`, `--help`
  and `python -m stockcrypto --version` are handled by a stdlib-only CLI path
  without importing the application runtime. Inside the app, NumPy, pandas,
  SciPy, requests, Rich and plotext are loaded lazily on first use. The two
  `scipy.stats` calls used by `analyze` (normal 5% quantile for VaR and sample
  skew) were replaced by numerically equivalent stdlib/NumPy helpers; the
  `app.sps` attribute and SciPy dependency remain available for compatibility.
- **Rust history normalization fast paths.** The optional PyO3 extension now
  accepts contiguous `int64`/`float64` NumPy arrays zero-copy and returns NumPy
  arrays. Chronologically sorted input skips sorting entirely; unsorted input
  sorts compact row indices by timestamp, then keeps the last valid provider
  row per duplicate date. Python lists are still accepted for backwards
  compatibility.
- **Faster provider-history boundary.** `_history_frame` passes contiguous
  arrays directly to Rust instead of converting through Python lists, and
  reconstructs the `DatetimeIndex` with the original time unit and timezone.
- Added reproducible startup and history benchmarks in `benchmarks/`; measured
  results and methodology are in `benchmarks/README.md`. On Windows/Python
  3.15.3, `--version` dropped from 1607 ms to 49 ms, interactive menu readiness
  from 1625 ms to 232 ms, and the release-built Rust core at 100k rows from
  13.4 ms to 0.69 ms (sorted) and 22.4 ms to 4.08 ms (unsorted).

### Fixed

- Provider history with microsecond/second-resolution or timezone-aware dates
  no longer loses its unit/timezone during Rust normalization, and long daily
  histories no longer overflow pandas' default nanosecond reconstruction.
- Invalid closes on a later duplicate date no longer erase an earlier valid row
  for that date. The Python/pandas fallback now filters invalid closes before
  duplicate resolution, matching the Rust core exactly.
- The startup benchmark now reads Windows peak working set and CPU time from
  the child handle after exit (the earlier harness reported near-zero values)
  and omits misleading wrapper-only metrics for `.cmd`/console-script launchers.

## [1.3.4] - 2026-12-22

### Added

- Optional PyO3/Rust provider-history normalization for chronological ordering, duplicate-date resolution (last provider row wins), and invalid-close filtering.
- A pure-Python/pandas fallback so the app remains usable when the Rust extension is unavailable.

### Improved

- Keep provider history normalization consistent for stock cache payloads and CoinGecko chart data.

### Fixed

- Installed CLI entry point imports the runtime through the package-relative module, avoiding the legacy `StockCrypto` module/package name collision.
- Treat mismatched volume arrays as missing volume data instead of failing history normalization.

## [1.3.2] - 2026-12-22

### Improved

- Live ticker charts now show relative time labels, a highlighted current-price marker, period high/low/current values, and a tighter price scale that makes smaller movements easier to see.

### Fixed

- Keep live ticker chart rendering as one continuous series and validate chart inputs before plotting.


## [1.3.1] — Unreleased

### Added

- Live ticker price-history charts for stocks (5-minute intraday samples) and crypto (hourly samples over 24 hours). Each successful refresh extends the rolling chart; history failures do not stop live quotes.


## [1.2.2] - 2026-12-22

### Changed

- Each report now clears the visible terminal first (`\x1b[2J\x1b[H`), so a
  new report (for example after choosing "Look up another") starts alone on a
  clean screen instead of stacking on top of the previous one.

## [1.2.1] — 2026-12-22

### Added

- `StockCrypto.cmd` now checks that Python 3.12 or newer is available, verifies
  the required packages (`numpy`, `pandas`, `scipy`, `rich`, `plotext`,
  `yfinance`, `requests`) before launching, checks a local `.venv`, runs the
  app with `-X utf8` and switches the console to UTF-8 (`chcp 65001`).
- `install.sh` and `install.ps1` now check for `StockCrypto.py` next to the
  installer and verify the install by importing all dependencies and running
  `StockCrypto.py --version`.

### Removed

- The "WHAT THIS MEANS" summary panel is no longer shown in asset reports
  (terminal) or HTML reports, and the "WHAT THIS MEANS" verdict panel is no
  longer shown in Compare. The summary is still produced in JSON output
  (`summary`) for scripts.

## [1.2.0] — 2026-12-21

A big feature drop: alerts, a daily digest, portfolio history, CSV import/export,
market status, faster and sturdier fetching, and USD conversion for non-US stocks.

### Added

- **Daily digest** — `--digest`, `--json --digest`, and a **Daily digest** item on the
  main menu. Fetches quotes once for the deduplicated union of your watchlist,
  paper portfolio and active alerts, then shows the watchlist table, portfolio
  totals with each holding, active/triggered alerts, the biggest gainer and loser
  among your assets, and the disclaimer.
- **Price alerts** — save alerts for an asset to fire when the price goes `above`
  or `below` a target, or when today's move is `up` or `down` by a percentage.
  - CLI: `--alert AAPL above 200`, `--alert bitcoin down 5`, `--alert list`,
    `--alert check`, `--alert remove N` (also `--json --alert list|check`).
  - Interactive **Price alerts** menu under `More...`, plus a **Set price alert**
    action after every report.
  - Alerts are checked automatically when you open Watchlist, Portfolio or Digest;
    newly triggered alerts show in a yellow banner and never fire twice.
- **Portfolio value history** — one snapshot is saved per day when you view your
  paper portfolio or digest (kept for 366 days). With 2+ days of history the
  portfolio view draws a cyan sparkline with the day count and % change.
- **CSV import / export** for the watchlist and paper portfolio:
  - CLI: `--export-watchlist FILE`, `--import-watchlist FILE`,
    `--export-portfolio FILE`, `--import-portfolio FILE` (with `--json` variants).
  - Watchlist CSV columns: `kind,id,name,symbol`.
  - Portfolio CSV columns: `kind,id,name,symbol,qty,avg_cost`.
  - Imports merge into existing data: duplicate watchlist rows are skipped,
    existing holdings are updated, malformed rows are skipped and counted.
  - Export CSV / Import CSV actions in the Watchlist and Portfolio menus.
- **Market status** — the main menu title, report headers and market overview show
  whether the US stock market is open, closed, pre-market or after-hours
  (weekdays 9:30–16:00 ET, with daylight-saving handled).
- **USD conversion** — non-USD stocks show a rough `≈ $… USD` line in the report
  and `price_usd` in JSON, using a cached hourly Yahoo Finance FX rate. Pence
  (`GBp`/`GBX`) is handled as 1/100 of GBP.
- **Year-to-date return** in Compare (table row and `returns.ytd` in JSON).
- **Compare loads both assets in parallel**; watchlist, portfolio and digest stock
  quotes are fetched concurrently.
- **`--portfolio`** CLI flag to print the paper portfolio summary without entering
  the menu, plus `--json --portfolio`.
- **`CONTRIBUTING.md`** and a GitHub Actions workflow that runs the offline test
  suite on Windows, macOS and Linux.

### Changed

- HTTP requests now retry up to 3 times with exponential backoff on connection
  errors, 5xx responses and 429s, honouring `Retry-After` (capped at 5 s).
- `data.json` now also stores `alerts` and `portfolio_history`. Missing fields are
  filled in silently; malformed alerts or history entries are cleaned up with a
  `data.json.bak` backup first.
- The offline test suite grew from ~200 to 350+ checks covering every 1.2.0
  feature.

## [1.1.0] — 2026-12-21

### Added

- `--json` output for assets, `--compare` and `--overview` (single JSON document on
  stdout, errors on stderr with a non-zero exit).
- `--offline` is enforced centrally, so no code path touches the network.
- Windows launcher `StockCrypto.cmd`, PowerShell installer `install.ps1`, and
  `.gitattributes` language pins so the repo shows Python, Shell, PowerShell and
  Batchfile.
- Full stock history is now exported and cached safely; cache files are pruned
  after 30 days and capped at 200 files.
- `data.json` migration backs up legacy/damaged files to `data.json.bak`.
- Stock history uses adjusted closes so splits and dividends don't distort returns.
- Crypto news comes from Google News RSS with a junk-title filter (no API key).
- README colour-support note and launcher fixes.

### Fixed

- Fixes for all 16 open issues from the 1.0.0 milestone (offline guards, period
  returns, short-history handling, cache hygiene, input edge cases and more).
- `install.sh` no longer fails under `set -u` when `~/.local/bin` is already on
  `PATH`.

## [1.0.0] — 2026-12-21

### Added

- Initial release: single-file terminal app `StockCrypto.py` with Ollama-style
  inline menus, crypto (CoinGecko) and stock (yfinance/Yahoo/Stooq) reports,
  technicals, risk, fundamentals, news, braille charts, Monte Carlo range,
  market overview, Compare, Watchlist, paper Portfolio, live ticker, glossary,
  TXT/HTML/CSV exports, offline cache and recent lookups.
- Windows/macOS/Linux launchers and installers.

[1.2.2]: https://github.com/acheronyx494/StockCrypto/releases/tag/v1.2.2
[1.2.1]: https://github.com/acheronyx494/StockCrypto/releases/tag/v1.2.1
[1.2.0]: https://github.com/acheronyx494/StockCrypto/releases/tag/v1.2.0
[1.1.0]: https://github.com/acheronyx494/StockCrypto/releases/tag/v1.1.0
[1.0.0]: https://github.com/acheronyx494/StockCrypto/releases/tag/v1.0.0
