# StockCrypto

A friendly, **terminal-only** Python app for looking up any cryptocurrency or stock.
Type `StockCrypto` in a terminal, pick Crypto or Stock, pick an asset, and get a
plain-English report — live price, direction, trend, risk, fundamentals, news,
charts, and a "possible 30-day range" simulation.

No API keys. No browser. No GUI. Everything runs right in your terminal.

> Not financial advice — prices can be delayed or wrong.

---

## What's in it

- **Ollama-style picker** — bold title, `Type to filter...`, `Recent` / `Recommended` / `More`
  sections, `▸` cursor bar, scroll window, inline `More...` expansion, and a numbered
  fallback when stdin isn't a terminal.
- **70 crypto coins** (CoinGecko ids) and **150+ US stocks** in the list, plus a
  free-text "Look up …" row so you can search for anything else — tickers like
  `7203.T` or `BRK.B`, or company names like "Coca Cola".
- **Rich report** for every asset:
  - Header panel (name, ticker, kind, currency, exchange, source, fetch time)
  - **Quick look** — price, today's move, day range, 52-week range bar
  - **Performance** vs a benchmark (S&P 500 for stocks, Bitcoin for crypto)
  - **Trend** — 50/200-day averages, golden/death cross, 30-day slope, RSI, MACD, Bollinger %B
  - **Risk** — volatility bucket, average daily swing, best/worst day, max drawdown, VaR 95%, skew, beta
  - **Fundamentals** — market cap, P/E, dividend, sector, analyst target (stocks) or
    rank, supply, ATH (crypto)
  - **News** headlines (stocks and crypto)
  - **60-day chart** drawn in the terminal with braille characters + 30-day sparkline
  - **Monte Carlo "possible 30-day range"** (simulation, not a forecast)
  - **Last 10 days** table
  - Always ends with the not-financial-advice line
- **Market overview** — top 10 crypto, biggest gainers/losers, trending coins,
  Fear & Greed index, and the big stock indexes (S&P 500, Nasdaq, Dow, VIX).
- **Daily digest** — `--digest` (or the Daily digest menu) puts your watchlist,
  paper portfolio, alerts and today's biggest movers on one screen.
- **Price alerts** — `--alert AAPL above 200`, `below`, `up 5` or `down 3`
  (percent move today). Alerts are saved in `data.json`, checked automatically when
  you open the Watchlist, Portfolio or Digest, and flagged with a yellow banner
  when they trigger. Manage them with `--alert list`, `--alert check` and
  `--alert remove N`, or from the Price alerts menu.
- **Compare** two assets head-to-head — growth of $100, 7d/30d/90d/1y and
  year-to-date returns, volatility, drawdown, RSI, correlation.
- **Watchlist** — save assets, see live prices and daily moves at a glance.
- **Paper portfolio** — record pretend holdings, see total value, profit/loss,
  today's move, allocation bar and weights. A daily value snapshot builds a
  sparkline history over time (kept for 366 days). `--portfolio` prints the
  summary without entering the menu.
- **CSV import / export** — move your watchlist and paper portfolio in and out of
  spreadsheets with `--export-watchlist`, `--import-watchlist`,
  `--export-portfolio` and `--import-portfolio` (or the Export/Import CSV menu
  items).
- **Market status in the header** — the main menu, reports and overview show
  whether the US stock market is open, closed, pre-market or after-hours
  (weekdays 9:30–16:00 ET, with daylight-saving handled).
- **Faster, sturdier fetching** — watchlist/portfolio stock quotes and Compare
  lookups run in parallel, and HTTP requests retry up to 3 times with
  exponential backoff (honouring `Retry-After` on 429s).
- **Rust-assisted history processing** - an optional native Rust extension normalizes provider history directly from NumPy arrays, skips sorting when rows are already chronological, resolves duplicate dates consistently, and filters invalid closes. The normal Python/pandas fallback remains available when the extension is not built, and both paths preserve the input timestamp unit and timezone.
- **Fast startup** - `--version` and `--help` use a stdlib-only CLI path that never imports the full app; heavy optional libraries (NumPy, pandas, SciPy, requests, Rich, plotext) load lazily when a feature actually needs them; the `--help` text is cached. `stockcrypto upgrade` checks GitHub for the latest release and pip-installs it if newer. Startup and history benchmarks live in `benchmarks/` with results in `benchmarks/README.md`.
- **Currency conversion** — non-USD stocks show a rough `≈ $… USD` line (and
  `price_usd` in JSON) using a cached daily Yahoo Finance FX rate; pence (GBp)
  is handled as 1/100 of GBP.
- **Live ticker** — a clearly highlighted price (green up, red down), a rolling
  price-history chart with relative time labels, a current-price marker, period
  high/low labels and tighter price scaling (5-minute stock samples or hourly
  crypto samples), plus live updates every minute (press any key to stop; use
  `--interval SECONDS` to change the pace).
- **Glossary** — 15 investing terms explained in plain English with examples.
- **Exports** — save the current report as `.txt`, a self-contained `.html` page
  (with inline SVG chart) or a 1-year `.csv` history, into the `reports\` folder.
  Files are only written — nothing is opened in a browser.
- **JSON output** — `--json` prints one clean JSON document for scripts and pipes
  (assets, compare, overview, digest, portfolio, alerts and CSV actions).
- **Offline cache** — lookups are cached for 10 minutes; `--offline` uses only
  saved data and makes zero network requests. Old cache files are cleaned up
  automatically after 30 days (and the cache is capped at 200 files).
- **Recent lookups** — your last few lookups appear at the top of the picker.
- **Works on Windows, macOS and Linux** — a modular Python package with a launcher for
  each platform.

## Project layout

The application is organized as a Python package. `StockCrypto.py` remains a thin compatibility entry point for existing scripts and launchers.

- `stockcrypto/app.py` — application runtime and feature orchestration.

- `stockcrypto/config.py` — shared configuration and constants.
- `stockcrypto/errors.py` — provider and domain exceptions.
- `stockcrypto/catalog.py` — built-in stock, crypto, and benchmark catalogs.
- `stockcrypto/providers/http.py` — retrying, size-limited HTTP JSON client.
- `stockcrypto/providers/normalize.py` — normalized stock and crypto asset records.
- `stockcrypto/analysis.py` — reusable time-series and risk calculations.
- `stockcrypto/utils.py` and `stockcrypto/timeutils.py` — shared formatting, normalization, and market-session helpers.
- `stockcrypto/terminal.py` and `stockcrypto/interface/menu.py` — cross-platform key input and reusable menu UI.
- `stockcrypto/cache.py` — cache lifecycle, freshness, and pruning.
- `stockcrypto/storage.py` and `stockcrypto/state.py` — atomic JSON persistence and state migration.
- `stockcrypto/models.py` — typed shapes for normalized application data.
- `stockcrypto/cli.py`, `stockcrypto/options.py`, and `stockcrypto/__main__.py` - package command entry points and the stdlib-only parser/fast path.
- `stockcrypto/_lazy.py` - lazy module/attribute proxies used to defer optional heavy imports.
- `rust/` - optional PyO3 extension (`numpy` array interface) with unit tests; `rust/Cargo.lock` pins its dependencies.
- `benchmarks/` - startup and history-normalization benchmark harnesses plus recorded baseline/after JSON results and `benchmarks/README.md`.
- `tests/` - offline regression and package-level tests (history parity, lazy startup paths, CLI fast path, Rust core).

## Requirements

- Python 3.12+ (developed and tested on Python 3.15.3, Windows; the pinned NumPy/SciPy wheels need 3.12 or newer)
- A terminal with ANSI colour support (Windows Terminal, Terminal.app, GNOME Terminal, etc.) — `--no-color` works too
- Internet connection for live data
- Packages in [`requirements.txt`](requirements.txt)

> **Note:** `plotext` is pinned to `5.3.2`. Version 6.x changed its plotting API and
> breaks the charts in this app.

## Install

### Windows

Run the installer once in PowerShell (it creates a local `.venv`, installs the
dependencies, and adds this folder to your user `PATH`):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Open a **new** terminal and type:

```text
StockCrypto
```

If you'd rather do it by hand:

```powershell
pip install -r requirements.txt
.\StockCrypto.cmd
```

`StockCrypto.cmd` uses the local `.venv` if there is one, otherwise it tries
`python` and then `py -3`. If neither works it prints a short hint instead of a
confusing error.

### macOS and Linux

Run the installer once (it creates `.venv`, installs the dependencies, and links
`~/.local/bin/StockCrypto` to the launcher):

```sh
chmod +x install.sh StockCrypto.sh
./install.sh
```

Restart your terminal (or source your shell's rc file), then type:

```text
StockCrypto
```

Or skip the installer and run it straight from the folder:

```sh
pip install -r requirements.txt
./StockCrypto.sh
```

`StockCrypto.sh` looks for `.venv/bin/python`, then `python3`, then `python`.

### Any OS, no launcher

```sh
pip install -r requirements.txt
python StockCrypto.py
```

The package can also be installed with `python -m pip install .`, then run with `StockCrypto` or `python -m stockcrypto`. Installed builds keep user data in `~/.stockcrypto` (or `%USERPROFILE%\\.stockcrypto` on Windows); set `STOCKCRYPTO_HOME` to choose another location.

## Usage

```text
StockCrypto                  open the interactive menu
StockCrypto AAPL             report for Apple
StockCrypto bitcoin          report for Bitcoin
StockCrypto tesla            name lookup → TSLA
StockCrypto "Coca Cola"      company name lookup → KO
StockCrypto 7203.T           Tokyo-listed ticker
StockCrypto --compare AAPL bitcoin
StockCrypto --overview       market overview
StockCrypto --digest         daily digest: watchlist, portfolio, alerts, movers
StockCrypto --portfolio      paper portfolio summary + value history
StockCrypto --alert AAPL above 200          add a price alert
StockCrypto --alert bitcoin down 5          alert when BTC drops 5% in a day
StockCrypto --alert list                    list alerts
StockCrypto --alert check                   check alerts against latest prices
StockCrypto --alert remove 1                delete alert #1
StockCrypto --export-watchlist watchlist.csv
StockCrypto --import-watchlist watchlist.csv
StockCrypto --export-portfolio portfolio.csv
StockCrypto --import-portfolio portfolio.csv
StockCrypto --live ethereum  live ticker, refreshes every minute (any key to stop)
StockCrypto --live AAPL --interval 30   refresh every 30 seconds
StockCrypto --offline AAPL   use saved data only, no network
StockCrypto --json AAPL      report as JSON (also with --compare, --overview,
                             --digest, --portfolio, --alert list/check, CSV flags)
StockCrypto --no-color       turn off colours
StockCrypto --version
StockCrypto --help
```

`NO_COLOR=1` in the environment does the same thing as `--no-color`.

### Interactive menu

- `↑` / `↓` (or `j` / `k`) to move, `enter` to select, `esc` to go back / quit
- Type to filter in pickers; the first row becomes `Look up "…"` when nothing matches
- `More...` on the main menu expands inline to show Price alerts, Live ticker,
  Glossary, and About
- Interactive startup clears previous shell output once, then keeps the menu and reports in the same normal, scrollable terminal; no alternate screen or extra window is opened
- After a report: look up another, compare, live ticker, toggle watchlist, add to
  portfolio, set a price alert, save TXT / HTML / CSV, or quit
- `a` adds and `d` removes inside the Watchlist and Portfolio menus; both menus
  also have Export CSV / Import CSV actions
- Daily digest, Price alerts and Portfolio each end with the disclaimer line

### CSV format

Watchlist CSV columns: `kind,id,name,symbol` (e.g. `stock,AAPL,Apple,AAPL` and
`crypto,bitcoin,Bitcoin,BTC`). Portfolio CSV columns:
`kind,id,name,symbol,qty,avg_cost`. Imports merge into what you already have:
duplicate watchlist rows are skipped, existing portfolio holdings are updated,
and malformed rows are skipped and counted.

### JSON output

`--json` prints a single JSON object to stdout (no colours or ANSI codes) and sends
errors to stderr with a non-zero exit code. Handy for scripts:

```sh
StockCrypto --json AAPL | jq .returns
StockCrypto --json --compare AAPL bitcoin
StockCrypto --json --overview
StockCrypto --json --digest
StockCrypto --json --portfolio
StockCrypto --json --alert list
StockCrypto --json --export-watchlist watchlist.csv
```

An asset object includes `name`, `symbol`, `kind`, `price`, `price_usd`,
`change_pct`, `returns` (`7d`, `30d`, `90d`, `1y`), `benchmark`, `volatility`,
`max_drawdown`, `rsi`, `rsi_label`, `summary`, `news`, `fetched_at` and `stale`.
Compare output adds `ytd` to its returns, digest output bundles watchlist,
portfolio, alerts and movers, and every JSON document ends with `disclaimer`.

## Data sources

No API keys are required.

| What | Source |
| --- | --- |
| Crypto prices, market cap, supply, ATH, 1-year history | [CoinGecko](https://www.coingecko.com/en/api) public API |
| Crypto search, top 10, gainers/losers, trending | CoinGecko |
| Crypto Fear & Greed index | [alternative.me](https://alternative.me/crypto/fear-and-greed-index/) |
| Stock prices, fundamentals, news, 1-year history | Yahoo Finance via `yfinance`, with the Yahoo chart API and Stooq CSV as fallbacks |
| Stock name search | Yahoo Finance symbol search |
| News headlines | Yahoo Finance (stocks) and Google News RSS (crypto) |
| Stock indexes (^GSPC, ^IXIC, ^DJI, ^VIX) | Yahoo Finance chart API |

Stock history uses split- and dividend-adjusted closes, so returns and charts aren't
thrown off by stock splits. The current price and today's move still use raw prices.

Prices may be delayed (crypto by a few minutes, stocks by up to 15–20 minutes).

## Files the app creates

| Path | Purpose |
| --- | --- |
| `cache\` | 10-minute response cache; also powers `--offline`. Old files are pruned automatically. |
| `data.json` | Watchlist, paper portfolio, recent lookups, price alerts and portfolio value history |
| `data.json.bak` | Backup written before an older or damaged `data.json` gets cleaned up |
| `reports\` | Saved `.txt`, `.html` and `.csv` reports |
| `watchlist.csv` / `portfolio.csv` | Optional default export paths used by the menu's Export CSV actions |

All of these are git-ignored and safe to delete.

## Project layout

```text
StockCrypto/
├─ StockCrypto.py        single-file app (menus, data, analysis, rendering, CLI)
├─ StockCrypto.cmd       Windows launcher (python, py -3, or .venv)
├─ StockCrypto.sh        macOS / Linux launcher
├─ install.ps1           Windows installer (venv, deps, PATH)
├─ install.sh            macOS / Linux installer (venv, deps, ~/.local/bin link)
├─ requirements.txt      pinned dependencies
├─ DESIGN.md             design notes
├─ CHANGELOG.md          what changed in each version
├─ tests/test_offline.py offline unit tests (no network)
├─ .github/workflows/tests.yml  CI: runs the offline tests on Windows, macOS and Linux
├─ LICENSE               MIT
└─ README.md
```

## Tests

```bash
python tests/test_offline.py
```

The offline test suite (350+ checks) covers formatting helpers, catalogs, the menu
engine (navigation, filtering, custom rows, inline expansion, hotkeys, numbered
fallback, `NO_COLOR`), analysis math (RSI, drawdown, volatility, Monte Carlo,
sparkline, YTD, short-history handling), report/compare/overview/digest
rendering, portfolio math and value history, price alert evaluation and CLI,
parallel quote fetching, retry/backoff, currency conversion, CSV import/export,
HTML export, direct-name and ticker resolution, offline guards, cache pruning,
crypto news parsing, `data.json` migration, `--json` output and the live ticker
frame - all without touching the network. Your `data.json` is backed up and
restored by the tests, and any feature tests use temporary files.

The focused package suite covers Rust/Python history-normalization parity
(timestamp units, timezones, duplicates with invalid closes, mismatched
volumes), lazy third-party imports, the `--version`/`--help` fast path, the
SciPy-free quantile/skew helpers, and persistence:

```bash
python -m unittest tests.test_package -v
cargo test --manifest-path rust/Cargo.toml
python -X utf8 benchmarks/benchmark_startup.py --json benchmarks/results/after-startup.json
python -X utf8 benchmarks/benchmark_history.py --json benchmarks/results/after-history.json
```

See [`benchmarks/README.md`](benchmarks/README.md) for recorded baseline and
after measurements and the Windows release-build notes.

## Disclaimer

StockCrypto is for learning and curiosity. It shows plain-English explanations and
arithmetic on past prices — no predictions, no recommendations. **Not financial
advice — prices can be delayed or wrong.**

## License

[MIT](LICENSE)
