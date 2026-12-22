# StockCrypto

A friendly, **terminal-only** Python app for looking up any cryptocurrency or stock.
Type `StockCrypto` in a terminal, pick Crypto or Stock, pick an asset, and get a
polished plain-English report — live price, direction, trend, risk, fundamentals,
news, charts, and a "possible 30-day range" simulation.

No API keys. No browser. No GUI. Everything runs right in your terminal.

> Not financial advice — prices can be delayed or wrong.

---

## Highlights

- **Ollama-style picker** — bold title, `Type to filter...`, `Recent` / `Recommended` / `More`
  sections, `▸` cursor bar, scroll window, inline `More...` expansion, and a numbered
  fallback when stdin isn't a terminal.
- **70 crypto coins** (CoinGecko ids) and **150+ US stocks** verified by hand, plus a
  free-text "Look up …" row so you can search for anything else.
- **Rich report** for every asset:
  - Header panel (name, ticker, kind, currency, exchange, source, fetch time)
  - **Quick look** — price, today's move, day range, 52-week range bar
  - **Performance** vs a benchmark (S&P 500 for stocks, Bitcoin for crypto)
  - **Trend** — 50/200-day averages, golden/death cross, 30-day slope, RSI, MACD, Bollinger %B
  - **Risk** — volatility bucket, average daily swing, best/worst day, max drawdown, VaR 95%, skew, beta
  - **Fundamentals** — market cap, P/E, dividend, sector, analyst target (stocks) or
    rank, supply, ATH (crypto)
  - **News** headlines (stocks)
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
- **Offline cache** — lookups are cached for 10 minutes; `--offline` uses only
  saved data and makes zero network requests.
- **Recent lookups** — your last few lookups appear at the top of the picker.

## Requirements

- Python 3.10+ (developed and tested on Python 3.15.3, Windows)
- Internet connection for live data
- Packages in [`requirements.txt`](requirements.txt)

> **Note:** `plotext` is pinned to `5.3.2`. Version 6.x changed its plotting API and
> breaks the charts in this app.

## Quick start

### Windows (one command, after installing dependencies)

```powershell
pip install -r requirements.txt
.\StockCrypto.cmd
```

To make `StockCrypto` available from any terminal, add this folder to your user `PATH`
(Windows Settings → System → About → Advanced system settings → Environment Variables,
or run once in PowerShell):

```powershell
$dir = (Resolve-Path .).Path
$old = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($old -notlike "*$dir*") { [Environment]::SetEnvironmentVariable('Path', "$old;$dir", 'User') }
```

Open a **new** terminal, then type:

```text
StockCrypto
```

`StockCrypto.cmd` simply runs `python "%~dp0StockCrypto.py" %*`, so the script can live
anywhere.

### Any OS

```bash
pip install -r requirements.txt
python StockCrypto.py
```

## Usage

```text
StockCrypto                  open the interactive menu
StockCrypto AAPL             report for Apple
StockCrypto bitcoin          report for Bitcoin
StockCrypto tesla            name lookup → TSLA
StockCrypto --compare AAPL bitcoin
StockCrypto --overview       market overview
StockCrypto --live ethereum  live ticker, refreshes every minute (any key to stop)
StockCrypto --live AAPL --interval 30   refresh every 30 seconds
StockCrypto --offline AAPL   use saved data only, no network
StockCrypto --no-color       turn off colours
StockCrypto --version
StockCrypto --help
```

### Interactive menu

- `↑` / `↓` (or `j` / `k`) to move, `enter` to select, `esc` to go back / quit
- Type to filter in pickers; the first row becomes `Look up "…"` when nothing matches
- `More...` on the main menu expands inline to show Live ticker, Glossary, and About
- Menus draw inline and clear themselves, so reports and tables stay on screen above
  the follow-up menu and remain in scrollback after you quit
- After a report: look up another, compare, live ticker, toggle watchlist, add to
  portfolio, save TXT / HTML / CSV, or quit
- `a` adds and `d` removes inside the Watchlist and Portfolio menus

## Data sources

No API keys are required.

| What | Source |
| --- | --- |
| Crypto prices, market cap, supply, ATH, 1-year history | [CoinGecko](https://www.coingecko.com/en/api) public API |
| Crypto search, top 10, gainers/losers, trending | CoinGecko |
| Crypto Fear & Greed index | [alternative.me](https://alternative.me/crypto/fear-and-greed-index/) |
| Stock prices, fundamentals, news, 1-year history | Yahoo Finance via `yfinance`, with the Yahoo chart API and Stooq CSV as fallbacks |
| Stock indexes (^GSPC, ^IXIC, ^DJI, ^VIX) | Yahoo Finance chart API |

Prices may be delayed (crypto by a few minutes, stocks by up to 15–20 minutes).

## Files the app creates

| Path | Purpose |
| --- | --- |
| `cache\` | 10-minute response cache; also powers `--offline` |
| `data.json` | Watchlist, paper portfolio and recent lookups |
| `reports\` | Saved `.txt`, `.html` and `.csv` reports |

All three are git-ignored and safe to delete.

## Project layout

```text
StockCrypto/
├─ StockCrypto.py        single-file app (menus, data, analysis, rendering, CLI)
├─ StockCrypto.cmd       Windows launcher shim
├─ requirements.txt      pinned dependencies
├─ DESIGN.md             design spec
├─ docs/superpowers/plans/2026-12-21-stockcrypto.md
├─ tests/test_offline.py offline unit tests (no network)
├─ LICENSE               MIT
└─ README.md
```

## Tests

```bash
python tests/test_offline.py
```

The offline test suite covers formatting helpers, catalogs, the menu engine
(navigation, filtering, custom rows, inline expansion, hotkeys, numbered fallback),
analysis math (RSI, drawdown, volatility, Monte Carlo, sparkline), report/compare/
overview rendering, portfolio math, HTML export, direct-name resolution and the live
ticker frame — all without touching the network. Your `data.json` is backed up and
restored by the tests.

## Disclaimer

StockCrypto is for learning and curiosity. It shows plain-English explanations and
arithmetic on past prices — no predictions, no recommendations. **Not financial
advice — prices can be delayed or wrong.**

## License

[MIT](LICENSE)
