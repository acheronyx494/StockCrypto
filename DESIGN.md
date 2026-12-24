# StockCrypto — Design

Last updated: 2026-12-23
Status: StockCrypto 1.3.6

## Intent

A beginner-friendly terminal app: type `StockCrypto`, pick **Crypto** or **Stock**, pick a coin/company (or type any), and get a polished, plain-English report on live data — price, whether it's up or down, how bumpy the ride has been, and what it means. Menus mimic `ollama launch` and its model picker. The user knows nothing about stocks, so every number gets a short plain-English explanation. Scope is deliberately maximal: every useful feature and library that makes it feel top-tier.

## Goals

- A maintainable `stockcrypto/` Python package with a thin `StockCrypto.py` compatibility launcher, plus small launchers/installers for Windows, macOS and Linux (`StockCrypto.cmd`, `StockCrypto.sh`, `install.ps1`, `install.sh`); folder added to PATH so typing `StockCrypto` in any terminal runs it.
- Ollama-style TUI menus (visual grammar taken from Ollama's bubbletea/lipgloss code).
- Top-tier report: rich-styled terminal output (green up / red down), braille charts, fundamentals, news, benchmark comparison, Monte Carlo range.
- Features: Market overview (top 10, movers, trending, Fear & Greed, indexes), Daily digest, Price alerts, Compare (with year-to-date), Watchlist, Paper portfolio with value history, Live ticker, Glossary, HTML/CSV/TXT export, watchlist/portfolio CSV import-export, offline cache, recent lookups, market status in headers, USD conversion for non-USD stocks.
- Live data with no API keys: CoinGecko (crypto), yfinance/Yahoo Finance (stocks, indices, news, fundamentals), Stooq fallback, alternative.me Fear & Greed.
- Python analysis and orchestration; the optional PyO3 Rust extension handles provider-history normalization directly on NumPy arrays (sorted-input fast path, compact-index sort for unsorted input), with a semantics-matching Python/pandas fallback. SciPy remains in the dependency set, while the two `scipy.stats` calls used for skew and the VaR normal quantile now have stdlib/NumPy equivalents to keep startup lazy.
- Startup path: `stockcrypto/cli.py` answers `--version`/`--help` and `upgrade` before importing `app`; `stockcrypto/options.py` builds the shared parser and caches the formatted help; `stockcrypto/_lazy.py` defers NumPy, pandas, SciPy, requests, Rich and plotext until first use. `StockCrypto.py` remains a script/import compatibility shim. `stockcrypto/upgrade.py` adds the `upgrade` self-update command.

## Non-goals

- No real trading, order placement, predictions presented as fact, or financial advice. No API keys or accounts.
- No web server, no GUI toolkit, no database. Keep the terminal-first experience and existing command surface while separating internal responsibilities into testable modules.

## Approaches considered

1. **Python package + compatibility launcher + custom ANSI TUI (Ollama look) + rich report + plotext charts + yfinance/CoinGecko** — picked. Exact Ollama menu look, polished report, real charts, rich data.
2. Pure stdlib only — rejected: no braille charts, no fundamentals, thinner report.
3. `textual` app framework — rejected: heavy, changes the Ollama-style look.

## Stack & dependencies (all verified as wheels on Python 3.15.3)

| Package | Version | Use |
|---|---|---|
| numpy | 2.5.5 | returns, volatility, drawdown, regression, sparkline, Monte Carlo |
| pandas | 3.1.2 | time-series DataFrames, rolling windows, movers sorting, CSV export |
| scipy | 1.18.1 | optional compatibility (`app.sps`); VaR normal quantile and skew use stdlib/NumPy equivalents |
| rich | 15.0.0 | report panels, tables, colors, spinners |
| plotext | 5.3.2 | braille line charts in the terminal (6.x changed the API and breaks charts) |
| yfinance | 1.9.0 | stock history, fundamentals, news, indexes |
| requests | 2.34.2 | CoinGecko, Yahoo, Google News RSS + alternative.me REST calls |

## Files & install

- `StockCrypto.py` — thin compatibility launcher; imported legacy callers are aliased to the application module to preserve mutable globals.
- `stockcrypto/app.py` — application orchestration and the remaining interactive feature flows.
- `stockcrypto/` — internal package, split by responsibility; package modules must not depend on terminal rendering unless they own presentation.
- `stockcrypto/providers/` — provider HTTP and raw-payload normalization; provider adapters return normalized records rather than rendering terminal output.
- `rust/` — optional PyO3 extension for deterministic history-array normalization; Python remains the fallback and public interface.
- `stockcrypto/analysis.py` — calculation layer with no terminal UI dependencies.
- `stockcrypto/state.py` — data migration and validation, with compatibility wrappers in the app module.
- `stockcrypto/interface/` — reusable terminal UI components.
- `StockCrypto.cmd` / `StockCrypto.sh` — launchers (prefer `.venv`, then `python` / `py -3` / `python3`).
- `install.ps1` / `install.sh` — create `.venv`, install dependencies, add `StockCrypto` to PATH.
- `reports/` — saved `.txt`, `.html`, `-history.csv`.
- `cache/` — cached raw JSON per asset (offline fallback, TTL 10 min; files unused for 30 days are pruned, max 200 files).
- `data.json` — watchlist, paper portfolio holdings, recent lookups, price alerts (`alerts`) and daily portfolio value snapshots (`portfolio_history`, kept for 366 days); a damaged or legacy file is backed up to `data.json.bak` before cleanup. Missing new fields are filled in silently without a backup.
- CLI flags: `--version`, `--help`, direct lookup `StockCrypto AAPL` / `StockCrypto bitcoin`, `--compare A B`, `--overview`, `--digest`, `--portfolio`, `--alert ...`, `--export-watchlist FILE`, `--import-watchlist FILE`, `--export-portfolio FILE`, `--import-portfolio FILE`, `--live ASSET [--interval SECONDS]`, `--offline`, `--no-color`, `--json`.

## Menu system (custom ANSI TUI, pure stdlib)

Visual grammar copied from Ollama's `cmd/tui/tui.go` + `selector.go`:

- Bold title line; pickers append italic grey `Type to filter...` (or typed filter).
- Section headers `Recent` / `Recommended` / `More` (bold, grey, indented 2).
- Selected row: `▸ Name` bold on dark-grey background bar (ANSI bg 236). Unselected rows indented 2 spaces. Optional grey `(badge)` suffix (rank, exchange, `★` watchlist). With `NO_COLOR` / `--no-color`, colour codes are dropped but `▸`, bold and reverse stay.
- Description line under each item, indented 6, grey (ANSI 246).
- Overflow `... and N more` (italic grey, indented 6).
- Help footer grey (ANSI 244): `↑/↓ navigate • enter select • esc quit` / `↑/↓ navigate • enter select • esc cancel`.
- Keys: ↑/↓ and k/j move, Enter select, Esc or ← cancel/back, printable chars filter, Backspace edits filter.
- Filter mode: header `Top Results`; matches on name and symbol. No match → final row `Look up "<text>"`.
- Scroll window 10 items, cursor always visible.
- Main menu has Ollama's inline **`More...`** item: when the cursor reaches it, extra tools expand inline; moving up collapses it.
- Menus draw inline (no alternate screen buffer) and clear themselves; the live ticker uses the alternate screen buffer and hides the cursor, restored in `finally`. VT processing via ctypes `SetConsoleMode`; POSIX uses termios raw mode + `select` for key decoding.
- Non-interactive fallback: stdin not a TTY → numbered prompt read from stdin.

## Menus & flows

### Main menu — title `StockCrypto 1.3.0  ·  US market <open|closed|pre-market|after-hours>`

```
StockCrypto 1.2.0  ·  US market open

  Crypto
    Look up a coin — price, trend, risk and plain-English summary
  Stock
    Look up a company — price, fundamentals and plain-English summary
  Daily digest
    Your watchlist, portfolio, alerts and movers in one screen
  Market overview
    Crypto market, fear & greed, movers and the big stock indexes
  Compare
    Put two assets head-to-head — returns, risk, correlation
  Watchlist
    Your saved assets with live prices
  Portfolio
    Your pretend holdings — total value, profit/loss, allocation
▸ More...
    Show extra tools — price alerts, live ticker, glossary, about
```

Cursor on `More...` expands inline to: `Price alerts`, `Live ticker`, `Glossary`, `About & disclaimer`.

### Asset picker — `Select crypto to look up:` / `Select stock to look up:` + `Type to filter...`

- **Recent** (pinned, up to 3, if non-empty).
- **Crypto Recommended (6):** Bitcoin (BTC), Ethereum (ETH), Solana (SOL), Dogecoin (DOGE), XRP (XRP), BNB (BNB).
- **Crypto More:** ~65 more verified coins — Cardano (ADA), Litecoin (LTC), Chainlink (LINK), Avalanche (AVAX), Shiba Inu (SHIB), Tron (TRX), Polkadot (DOT), Monero (XMR), Hyperliquid (HYPE), Sui (SUI), Chainlink, Uniswap, Aave, NEAR, Aptos, Kaspa, BONK, dogwifhat, Ondo, Bittensor, Ethena, Trump coin, Pudgy Penguins, … `... and N more` (all 70 ids verified live against CoinGecko).
- **Stock Recommended (6):** Apple (AAPL), Microsoft (MSFT), Nvidia (NVDA), Tesla (TSLA), Amazon (AMZN), Alphabet (GOOGL).
- **Stock More:** ~140 more verified tickers — Meta (META), Netflix (NFLX), AMD (AMD), Intel (INTC), Palantir (PLTR), Walmart (WMT), JPMorgan (JPM), Coca-Cola (KO), Disney (DIS), Boeing (BA), Broadcom (AVGO), TSMC (TSM), Oracle (ORCL), Salesforce (CRM), Adobe (ADBE), Qualcomm (QCOM), Micron (MU), ASML (ASML), Berkshire Hathaway (BRK-B), Visa (V), Mastercard (MA), McDonald's (MCD), Nike (NKE), Starbucks (SBUX), Costco (COST), Home Depot (HD), Exxon (XOM), Chevron (CVX), Pfizer (PFE), Johnson & Johnson (JNJ), Eli Lilly (LLY), UnitedHealth (UNH), Ford (F), GM (GM), Uber (UBER), Airbnb (ABNB), Spotify (SPOT), Shopify (SHOP), Coinbase (COIN), Robinhood (HOOD), CrowdStrike (CRWD), Snowflake (SNOW), Dell (DELL), IBM (IBM), Goldman Sachs (GS), Bank of America (BAC), American Express (AXP), Target (TGT), PepsiCo (PEP), Procter & Gamble (PG), Lockheed Martin (LMT), RTX (RTX), Caterpillar (CAT), Deere (DE), GE (GE), 3M (MMM), AT&T (T), Verizon (VZ), Comcast (CMCSA), T-Mobile (TMUS), Alibaba (BABA), JD.com (JD), Baidu (BIDU), Toyota (TM), Sony (SONY), Shell (SHEL), BP (BP), AstraZeneca (AZN), Novartis (NVS), Novo Nordisk (NVO), Ferrari (RACE), Rivian (RIVN), Snap (SNAP), Pinterest (PINS), Reddit (RDDT), Roblox (RBLX), Zoom (ZM), PayPal (PYPL), Intuit (INTU), ServiceNow (NOW), Workday (WDAY), Atlassian (TEAM), MongoDB (MDB), Datadog (DDOG), Cloudflare (NET), Palo Alto Networks (PANW), Fortinet (FTNT), Cisco (CSCO), Texas Instruments (TXN), Applied Materials (AMAT), Lam Research (LRCX), KLA (KLAC), Arm (ARM), Super Micro (SMCI), Rocket Lab (RKLB), SoFi (SOFI), Lucid (LCID), Marathon Digital (MARA), Riot Platforms (RIOT), MicroStrategy (MSTR), GameStop (GME), Delta (DAL), United (UAL), FedEx (FDX), UPS (UPS), Lululemon (LULU), Chipotle (CMG), Domino's (DPZ), Booking (BKNG), Expedia (EXPE), Marriott (MAR), Hilton (HLT), DoorDash (DASH), DraftKings (DKNG), Block (XYZ), Flutter (FLUT), Warner Bros (WBD), NYT (NYT), Carvana (CVNA), AppLovin (APP), Constellation Energy (CEG), NextEra (NEE), Duke Energy (DUK), Realty Income (O), Verizon, Amgen (AMGN), Gilead (GILD), Vertex (VRTX), Regeneron (REGN), Moderna (MRNA), … `... and N more` (all verified against Yahoo Finance).
- One-line plain-English description per item; badges: `★` if watchlisted, `#rank` for crypto.
- No match → `Look up "<text>"` (stock: ticker if it looks like one, otherwise Yahoo Finance name search; crypto: CoinGecko search). An all-caps stock ticker like `DASH` wins over a crypto coin with the same letters; `dash` is the coin. Exchange suffixes like `7203.T` are kept, while `BRK.B` becomes `BRK-B`.

### Report screen

Rich-rendered terminal report (green up / red down / neutral grey, rounded panels):

1. **Header panel** — `Apple Inc. (AAPL)` · Stock · USD · NasdaqGS · fetched time · source · ★ if watchlisted.
2. **QUICK LOOK** — price now, ▲/▼ today ($ and %), day range, 52-week range bar with `●` marker and "% below high".
3. **PERFORMANCE** — 7d / 30d / 90d / 1y returns vs S&P 500 (stocks) or Bitcoin (crypto), colored, with relative edge.
4. **TREND** — price vs 50/200-day averages in words; golden/death cross; 30-day regression slope; RSI(14) + zone; MACD(12,26,9) line vs signal; Bollinger %B position.
5. **RISK** — annualized volatility + bucket (calm/moderate/choppy/wild), average daily swing, biggest 1-day gain/drop, max drawdown, beta (stocks), 1-day 95% VaR, skew.
6. **FUNDAMENTALS** — stocks: market cap, trailing & forward P/E, dividend yield, sector/industry, analyst target + consensus (best-effort yfinance); crypto: market cap, rank, 24h volume, circulating supply, ATH and % below it.
7. **NEWS** — up to 3 recent headlines with source + date (best-effort; omitted if none).
8. **CHART** — 60-day braille line chart (plotext, green if up over period else red) + 30-day sparkline with low/high labels.
9. **POSSIBLE 30-DAY RANGE** — Monte Carlo (1,000 paths, numpy normal draws from historical drift/vol) showing 10th / 50th / 90th percentile end values and % change; labeled "simulation, not a forecast".
10. **LAST 10 DAYS** — date / close / change % table.
The report ends with the `Not financial advice` footer.

### After-report menu — `What next?`

`Look up another` · `Compare with this asset` · `Live ticker` · `Add to watchlist` / `Remove from watchlist` (toggle label) · `Add to portfolio` · `Set price alert` · `Save report (.txt)` · `Save HTML report` · `Save history CSV` · `Quit`.

- **Save .txt** — plain text (ANSI stripped) → `reports\<slug>-YYYY-MM-DD.txt`, prints path.
- **Save HTML** — self-contained dark HTML with inline SVG price chart + all stats + news + summary → `reports\<slug>-YYYY-MM-DD.html` (file only; nothing is opened in a browser).
- **Save CSV** — full 1-year history via `DataFrame.to_csv` → `reports\<slug>-history.csv`.
- **Live ticker** — full-screen (alternate screen buffer, restored on exit): price shown as plain text colored by direction (green up, red down, white flat), ▲/▼ today $ and %, day range, elapsed time, refresh every minute by default (`--interval SECONDS` to change), any key stops; graceful message if network drops.

### Menu rendering

All interactive menus draw **inline** on the normal screen (no alternate screen buffer) and clear themselves when closed. `render_report` clears the visible screen first (`\x1b[2J\x1b[H`), so every report starts alone on a clean screen instead of stacking on top of the previous one.

### Market overview

One screen:
- **Crypto top 10** table (CoinGecko `/coins/markets`): rank, name, price, 24h %, 7d %, market cap.
- **Top gainers / losers** among top 100 (same call, sorted with pandas): 5 each.
- **Trending coins** (`/search/trending`, top 5).
- **Fear & Greed** (alternative.me `/fng/?limit=1`): value, label, colored gauge.
- **Big indexes** (yfinance `^GSPC`, `^IXIC`, `^DJI`, `^VIX`, Yahoo chart fallback): value + day %.
- Footer: Enter = look up an asset, Esc = back.

### Compare

Pick A, pick B (any mix) → the two assets load in parallel (`ThreadPoolExecutor`), then a two-line normalized 1-year performance chart (plotext), table of 7d/30d/90d/1y + year-to-date returns, volatility, max drawdown, RSI, correlation of daily returns (NumPy). The old "WHAT THIS MEANS" verdict panel was removed; the report ends with the disclaimer. Then: Compare again / Back.

### Watchlist

- Saved assets with live price + today's % (one CoinGecko markets call for all crypto ids + parallel per-stock quote fetches).
- Active price alerts are checked against the fetched quotes; triggered alerts appear in a yellow banner. Ends with the disclaimer.
- Enter opens full report; `a` adds via picker; `d` removes; Export CSV / Import CSV actions; Esc back. Friendly empty state.

### Portfolio (paper holdings)

- `data.json` holds `{asset_key: {qty, avg_cost, name, symbol}}`.
- Table: asset, qty, avg cost, price now, value, weight %, P/L $ and %, today %. Totals row + allocation bar.
- `compute_portfolio()` fetches quotes, builds the math, records one value snapshot per day in `portfolio_history` and returns the quote map so alerts are checked in the same pass.
- **Value history** — once there are 2+ days of snapshots, a cyan sparkline with day count and % change is shown under the table (366-day cap).
- Actions: `a` add/update holding (pick asset → enter quantity → enter average cost, Enter = today's price), `d` remove, Export CSV / Import CSV, Enter view report, Esc back. `--portfolio` prints the summary non-interactively; `--json --portfolio` returns the math + history.

### Daily digest

`--digest` (or the main menu's Daily digest) fetches quotes once for the deduplicated union of watchlist, portfolio and alert assets, then shows on one screen:

1. Header panel with timestamp and market status.
2. Triggered-alert banner (if any).
3. **WATCHLIST** table — asset, price, today's %.
4. **PAPER PORTFOLIO** — totals line (value, cost, P/L, today), each holding, history sparkline.
5. **ALERTS** — active alerts (up to 8, then `... and N more`) and previously triggered alerts (up to 5, marked ✓ with their trigger time).
6. **WHAT MOVED TODAY** — biggest gainer and loser among your assets.
7. Disclaimer.

`build_digest(record=True)` returns the data (also used by `--json --digest`) and records the daily portfolio snapshot.

### Price alerts

- Stored in `data.json` as `{kind, id, name, symbol, direction, threshold, created_at, triggered_at}`.
- Directions: `above` / `below` (price target in USD) and `up` / `down` (today's % move).
- `check_alerts(quote_map=None)` fetches quotes for active alerts when no map is supplied, marks newly triggered alerts with `triggered_at` (so they don't fire twice), saves, and returns the newly triggered list.
- Checked automatically by Watchlist, Portfolio and Digest, and on demand with `--alert check`. Managed from the Price alerts menu (More...) or `--alert AAPL above 200`, `--alert list`, `--alert remove N`.
- Malformed/duplicate alert entries are cleaned on load (with a `data.json.bak` backup).

### Market status

`market_status(now=None)` converts to US Eastern (EST/EDT via `timezone(timedelta(hours=-5/-4))` with US DST rules) and returns `label` (`open`, `pre-market`, `after-hours`, `closed`), `short` (`US market <label>`), `detail` (e.g. `US market open · closes 4:00 PM ET`) and `et_time`. Shown in the main menu title, report header sub-line and overview panel.

### Currency conversion

Non-USD stocks show a rough `≈ $… USD` line in the report and `price_usd` in JSON. `convert_to_usd(amount, currency)` uses a cached (1 hour TTL) Yahoo Finance `{CUR}USD=X` rate, handles GBp/GBX as 1/100 GBP, skips conversion for USD-pegged currencies, and reads the cache when `--offline`. Unknown currencies return `None` and the line is omitted.

### CSV import / export

- Watchlist CSV: `kind,id,name,symbol`. Portfolio CSV: `kind,id,name,symbol,qty,avg_cost`.
- `export_watchlist_csv` / `export_portfolio_csv` write UTF-8 CSV (parent dirs created) and return `(path, count)`.
- `import_watchlist_csv` merges, skipping duplicates and malformed rows; `import_portfolio_csv` merges, updating existing holdings and skipping rows with bad kind/qty/avg_cost. Both return counts and save only when something changed.
- Available from the Watchlist/Portfolio menus and as `--export-watchlist`, `--import-watchlist`, `--export-portfolio`, `--import-portfolio` (with `--json` variants).

### Glossary

Ollama-style menu of ~12 terms (Stock, Crypto, Market cap, P/E ratio, Dividend, Volatility, RSI, Moving average, Drawdown, Bull/Bear market, All-time high, Volume). Selecting one shows a plain-English definition + example in a rich panel, then returns.

### About & disclaimer

Version, data sources, "not financial advice", author line.

## Data layer

All HTTP via `requests` (15 s timeout, UA header). `_get_json` retries up to 3 attempts with exponential backoff (`0.7 * 2**attempt` seconds) on connection errors, 5xx and 429, honouring `Retry-After` (capped at 5 s) before raising `RateLimited`. Stock quotes in Watchlist/Portfolio/Digest run in parallel via `ThreadPoolExecutor`, and Compare loads both assets in parallel (`fetch_assets_parallel`). Raw responses cached to `cache/<type>_<slug>.json` with timestamp (TTL 10 min; stale used with banner when offline). Cache files refresh their mtime on a hit, unused files older than 30 days are removed, and the cache is capped at 200 files. `OFFLINE` is enforced in the HTTP helpers, so `--offline` never touches the network. Stock history uses adjusted closes (`Adj Close` / chart `adjclose`); latest price and previous close stay raw. FX rates use the same cache (`fx_<PAIR>`, 1 hour TTL).

### Crypto — CoinGecko (all verified reachable)

- `/coins/{id}?localization=false&tickers=false&community_data=false&developer_data=false&sparkline=false` → name, symbol, price, market cap, rank, 24h change, 24h high/low, ATH + % below, circulating supply, 24h volume.
- `/coins/{id}/market_chart?vs_currency=usd&days=365&interval=daily` → daily closes.
- `/search?query=` → resolve typed names/symbols to ids.
- `/coins/markets?vs_currency=usd&...` → watchlist, overview, movers, benchmark.
- `/search/trending`, `/simple/price`.
- Headlines: Google News RSS query (`<coin> crypto`, no API key), filtered to skip auto-generated price pages.
- Fear & Greed: `api.alternative.me/fng/?limit=1` (verified).

### Stocks — yfinance primary, direct Yahoo chart API fallback (verified), Stooq CSV fallback (verified)

- `yf.Ticker(ticker)`: `.history(period="1y", interval="1d")`; `.info` (best-effort: longName, currency, exchange, marketCap, trailingPE, forwardPE, dividendYield, beta, sector, industry, targetMeanPrice, recommendationKey); `.news` headlines.
- Fallback: `query1.finance.yahoo.com/v8/finance/chart/{TICKER}?range=1y&interval=1d&events=split`; then `stooq.com/q/d/l/?s={ticker.lower()}.us&i=d`.
- Name search: `query2.finance.yahoo.com/v1/finance/search?q=...` (used for typed company names like "Coca Cola").
- Indexes via yfinance / Yahoo chart (`%5EGSPC`, `%5EIXIC`, `%5EDJI`, `%5EVIX`); stock benchmark `^GSPC`.
- Unknown symbol → `UnknownAsset` → friendly message, back to picker.

### Offline cache

Fetch fails + cached copy exists → report with amber banner `OFFLINE — showing cached data from <time>`. Otherwise friendly error screen with `Retry` / `Back` / `Quit`. `--offline` flag forces cache.

## Analysis (NumPy + pandas + stdlib helpers, with optional Rust history normalization)

DataFrame indexed by date with `close`, `volume`; invalid closes are dropped before duplicate-date resolution (last valid row per date wins) in both the Rust core and the Python fallback. The history index keeps the provider/input timestamp unit and timezone.

- Today's move: live price vs previous close.
- Period returns 7d/30d/90d/1y over calendar days (nearest available row); if the history is too short for a period it shows `n/a` instead of pretending the first day was a year ago. Benchmark uses the same window.
- SMA 50/200, price-vs-SMA50 words, golden/death cross detection.
- 30-day log-price slope (`numpy.polyfit`) → rising/falling/flat label.
- RSI(14) Wilder → number + zone (≤30 oversold, ≥70 overbought, else neutral).
- MACD(12,26,9): EMA line, signal, histogram.
- Bollinger(20,2) %B.
- Annualized volatility (std daily returns × √252 stocks / √365 crypto) + bucket; avg daily swing; largest 1-day gain/drop; max drawdown from running peak; beta (stocks); 95% 1-day VaR (normal 5% quantile via stdlib `statistics.NormalDist`, matching `scipy.stats.norm.ppf(0.05, loc, scale)`); skew (Fisher-Pearson moment skew matching `scipy.stats.skew`).
- Monte Carlo: 1,000 paths × 30 days, lognormal via drift (mean daily log return clipped) + std, seeded; percentiles 10/50/90.
- Correlation matrix (`numpy.corrcoef`) for Compare.
- Sparkline: NumPy min-max scale into `▁▂▃▄▅▆▇█`.
- The old "What this means" summary is no longer rendered in the report, HTML or Compare panels; it is still produced in JSON output (`summary`) for scripts.

## Error handling

- No internet / timeout → friendly message + Retry / Back / Quit, or cached-data banner.
- Rate limited (429) → up to 3 attempts with backoff (honouring `Retry-After`), then friendly message.
- Unknown symbol → "Couldn't find 'XYZ' — check the spelling or pick from the list."
- Ctrl+C anywhere → clean exit, cursor and screen restored (try/finally).
- Missing optional data (news, P/E, beta) → section omitted or `n/a`; never crashes.

## Verification

- `pip install numpy pandas scipy rich plotext==5.3.2 yfinance requests` succeeds on Python 3.15.3.
- `--json` output: `StockCrypto --json AAPL`, `--json --compare A B`, `--json --overview`, `--json --digest`, `--json --portfolio`, `--json --alert list/check`, `--json --export-watchlist/--export-portfolio FILE` print a single JSON document (no ANSI) to stdout; errors go to stderr with a non-zero exit code.
- 1.2.0 CLI: `--digest`, `--portfolio`, `--alert AAPL above 200` / `list` / `check` / `remove N`, CSV export/import round-trip; alert/digest/portfolio views all end with the disclaimer.
- Offline suite `python tests/test_offline.py` (350+ checks) passes without network; CI runs it on Windows, macOS and Linux.
- `python -m unittest tests.test_package` (34 tests) covers Rust/Python history parity, timestamp units/timezones, lazy startup imports, CLI fast paths, the cached help text and the `upgrade` command; `cargo test --manifest-path rust/Cargo.toml` runs 8 normalization tests. Startup/history benchmark methodology and recorded results are in `benchmarks/README.md`.
- Direct mode: `StockCrypto AAPL`, `StockCrypto TSLA`, `StockCrypto bitcoin`, `StockCrypto ethereum`, `StockCrypto PLTR`, typed coin name "dogwifhat" — complete reports.
- Market overview, Compare (AAPL vs bitcoin), Watchlist add/list/remove, Portfolio add/list/remove, Live ticker (one refresh cycle), Glossary, About, Save .txt + .html + .csv.
- Menu render states: sections, cursor bar, filter, no-match row, scroll overflow, More... expansion, empty states.
- Offline path: `--offline` with cache → banner; no cache → friendly error.
- `StockCrypto` typed in a fresh shell runs via the `.cmd` shim on PATH; non-TTY numbered fallback works.
