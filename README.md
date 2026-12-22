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
  - **What this means** — a plain-English summary paragraph
  - Always ends with the not-financial-advice line
- **Market overview** — top 10 crypto, biggest gainers/losers, trending coins,
  Fear & Greed index, and the big stock indexes (S&P 500, Nasdaq, Dow, VIX).
- **Compare** two assets head-to-head — growth of $100, returns, volatility,
  drawdown, RSI, correlation, and a plain-English verdict.
- **Watchlist** — save assets, see live prices and daily moves at a glance.
- **Paper portfolio** — record pretend holdings, see total value, profit/loss,
  today's move, allocation bar and weights.
- **Live ticker** — a clearly highlighted price (green up, red down) that refreshes
  every minute in the terminal (press any key to stop; use `--interval SECONDS` to
  change the pace).
- **Glossary** — 15 investing terms explained in plain English with examples.
- **Exports** — save the current report as `.txt`, a self-contained `.html` page
  (with inline SVG chart) or a 1-year `.csv` history, into the `reports\` folder.
  Files are only written — nothing is opened in a browser.
- **JSON output** — `--json` prints one clean JSON document for scripts and pipes.
- **Offline cache** — lookups are cached for 10 minutes; `--offline` uses only
  saved data and makes zero network requests. Old cache files are cleaned up
  automatically after 30 days (and the cache is capped at 200 files).
- **Recent lookups** — your last few lookups appear at the top of the picker.
- **Works on Windows, macOS and Linux** — same single script, with a launcher for
  each platform.

## Requirements

- Python 3.10+ (developed and tested on Python 3.15.3, Windows)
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
StockCrypto --live ethereum  live ticker, refreshes every minute (any key to stop)
StockCrypto --live AAPL --interval 30   refresh every 30 seconds
StockCrypto --offline AAPL   use saved data only, no network
StockCrypto --json AAPL      report as JSON (also with --compare or --overview)
StockCrypto --no-color       turn off colours
StockCrypto --version
StockCrypto --help
```

`NO_COLOR=1` in the environment does the same thing as `--no-color`.

### Interactive menu

- `↑` / `↓` (or `j` / `k`) to move, `enter` to select, `esc` to go back / quit
- Type to filter in pickers; the first row becomes `Look up "…"` when nothing matches
- `More...` on the main menu expands inline to show Live ticker, Glossary, and About
- Menus draw inline and clear themselves, so reports and tables stay on screen above
  the follow-up menu and remain in scrollback after you quit
- After a report: look up another, compare, live ticker, toggle watchlist, add to
  portfolio, save TXT / HTML / CSV, or quit
- `a` adds and `d` removes inside the Watchlist and Portfolio menus

### JSON output

`--json` prints a single JSON object to stdout (no colours or ANSI codes) and sends
errors to stderr with a non-zero exit code. Handy for scripts:

```sh
StockCrypto --json AAPL | jq .returns
StockCrypto --json --compare AAPL bitcoin
StockCrypto --json --overview
```

An asset object includes `name`, `symbol`, `kind`, `price`, `change_pct`,
`returns` (`7d`, `30d`, `90d`, `1y`), `benchmark`, `volatility`,
`max_drawdown`, `rsi`, `rsi_label`, `summary`, `news`, `fetched_at` and `stale`.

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
| `data.json` | Watchlist, paper portfolio and recent lookups |
| `data.json.bak` | Backup written before an older or damaged `data.json` gets cleaned up |
| `reports\` | Saved `.txt`, `.html` and `.csv` reports |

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
├─ tests/test_offline.py offline unit tests (no network)
├─ LICENSE               MIT
└─ README.md
```

## Tests

```bash
python tests/test_offline.py
```

The offline test suite covers formatting helpers, catalogs, the menu engine
(navigation, filtering, custom rows, inline expansion, hotkeys, numbered fallback,
`NO_COLOR`), analysis math (RSI, drawdown, volatility, Monte Carlo, sparkline,
short-history handling), report/compare/overview rendering, portfolio math, HTML
export, direct-name and ticker resolution, offline guards, cache pruning, crypto
news parsing, `data.json` migration, `--json` output and the live ticker frame —
all without touching the network. Your `data.json` is backed up and restored by the
tests.

## Disclaimer

StockCrypto is for learning and curiosity. It shows plain-English explanations and
arithmetic on past prices — no predictions, no recommendations. **Not financial
advice — prices can be delayed or wrong.**

## License

[MIT](LICENSE)
