# StockCrypto — Design

Last updated: 2026-12-21
Status: working design notes

## Intent

A beginner-friendly terminal app: type `StockCrypto`, pick **Crypto** or **Stock**, pick a coin/company (or type any), and get a polished, plain-English report on live data — price, whether it's up or down, how bumpy the ride has been, and what it means. Menus mimic `ollama launch` and its model picker. The user knows nothing about stocks, so every number gets a short plain-English explanation. Scope is deliberately maximal: every useful feature and library that makes it feel top-tier.

## Goals

- One Python file `StockCrypto.py` plus small launchers/installers for Windows, macOS and Linux (`StockCrypto.cmd`, `StockCrypto.sh`, `install.ps1`, `install.sh`); folder added to PATH so typing `StockCrypto` in any terminal runs it.
- Ollama-style TUI menus (visual grammar taken from Ollama's bubbletea/lipgloss code).
- Top-tier report: rich-styled terminal output (green up / red down), braille charts, fundamentals, news, benchmark comparison, Monte Carlo range, plain-English verdict.
- Features: Market overview (top 10, movers, trending, Fear & Greed, indexes), Compare, Watchlist, Paper portfolio, Live ticker, Glossary, HTML/CSV/TXT export, offline cache, recent lookups.
- Live data with no API keys: CoinGecko (crypto), yfinance/Yahoo Finance (stocks, indices, news, fundamentals), Stooq fallback, alternative.me Fear & Greed.
- NumPy + pandas + SciPy for all analysis.

## Non-goals

- No real trading, order placement, predictions presented as fact, or financial advice. No API keys or accounts.
- Not a multi-file package; one script as requested. No web server, no GUI toolkit, no database.

## Approaches considered

1. **Single script + custom ANSI TUI (Ollama look) + rich report + plotext charts + yfinance/CoinGecko** — picked. Exact Ollama menu look, polished report, real charts, rich data.
2. Pure stdlib only — rejected: no braille charts, no fundamentals, thinner report.
3. `textual` app framework — rejected: heavy, changes the Ollama-style look.

## Stack & dependencies (all verified as wheels on Python 3.15.3)

| Package | Version | Use |
|---|---|---|
| numpy | 2.5.5 | returns, volatility, drawdown, regression, sparkline, Monte Carlo |
| pandas | 3.1.2 | time-series DataFrames, rolling windows, movers sorting, CSV export |
| scipy | 1.18.1 | skew, kurtosis, normal quantiles for VaR / Monte Carlo |
| rich | 15.0.0 | report panels, tables, colors, spinners |
| plotext | 5.3.2 | braille line charts in the terminal (6.x changed the API and breaks charts) |
| yfinance | 1.9.0 | stock history, fundamentals, news, indexes |
| requests | 2.34.2 | CoinGecko, Yahoo, Google News RSS + alternative.me REST calls |

## Files & install

- `StockCrypto.py` — the whole program (one file; the app itself uses only the stdlib plus `requirements.txt`).
- `StockCrypto.cmd` / `StockCrypto.sh` — launchers (prefer `.venv`, then `python` / `py -3` / `python3`).
- `install.ps1` / `install.sh` — create `.venv`, install dependencies, add `StockCrypto` to PATH.
- `reports/` — saved `.txt`, `.html`, `-history.csv`.
- `cache/` — cached raw JSON per asset (offline fallback, TTL 10 min; files unused for 30 days are pruned, max 200 files).
- `data.json` — watchlist, portfolio holdings, recent lookups; a damaged or legacy file is backed up to `data.json.bak` before cleanup.
- CLI flags: `--version`, `--help`, direct lookup `StockCrypto AAPL` / `StockCrypto bitcoin`, `--compare A B`, `--overview`, `--live ASSET [--interval SECONDS]`, `--offline`, `--no-color`, `--json`.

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

### Main menu — title `StockCrypto 1.1.0`

```
StockCrypto 1.1.0

  Crypto
    Look up a coin — price, trend, risk and plain-English summary
  Stock
    Look up a company — price, fundamentals and plain-English summary
  Market overview
    Crypto market, fear & greed, movers and the big stock indexes
  Compare
    Put two assets head-to-head — returns, risk, correlation
  Watchlist
    Your saved assets with live prices
  Portfolio
    Your pretend holdings — total value, profit/loss, allocation
▸ More...
    Show extra tools — live ticker, glossary, about
```

Cursor on `More...` expands inline to: `Live ticker`, `Glossary`, `About & disclaimer`.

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
11. **WHAT THIS MEANS** — 2–4 plain-English sentences from rules (momentum, trend, RSI zone, volatility, drawdown, relative performance) + `Not financial advice` footer.

### After-report menu — `What next?`

`Look up another` · `Compare with this asset` · `Live ticker` · `Add to watchlist` / `Remove from watchlist` (toggle label) · `Add to portfolio` · `Save report (.txt)` · `Save HTML report` · `Save history CSV` · `Quit`.

- **Save .txt** — plain text (ANSI stripped) → `reports\<slug>-YYYY-MM-DD.txt`, prints path.
- **Save HTML** — self-contained dark HTML with inline SVG price chart + all stats + news + summary → `reports\<slug>-YYYY-MM-DD.html` (file only; nothing is opened in a browser).
- **Save CSV** — full 1-year history via `DataFrame.to_csv` → `reports\<slug>-history.csv`.
- **Live ticker** — full-screen (alternate screen buffer, restored on exit): price shown as plain text colored by direction (green up, red down, white flat), ▲/▼ today $ and %, day range, elapsed time, refresh every minute by default (`--interval SECONDS` to change), any key stops; graceful message if network drops.

### Menu rendering

All interactive menus draw **inline** on the normal screen (no alternate screen buffer) and clear themselves when closed, so nothing flashes or disappears: a report, table or panel printed before a follow-up menu stays visible above it. Reports remain in terminal scrollback after quitting.

### Market overview

One screen:
- **Crypto top 10** table (CoinGecko `/coins/markets`): rank, name, price, 24h %, 7d %, market cap.
- **Top gainers / losers** among top 100 (same call, sorted with pandas): 5 each.
- **Trending coins** (`/search/trending`, top 5).
- **Fear & Greed** (alternative.me `/fng/?limit=1`): value, label, colored gauge.
- **Big indexes** (yfinance `^GSPC`, `^IXIC`, `^DJI`, `^VIX`, Yahoo chart fallback): value + day %.
- Footer: Enter = look up an asset, Esc = back.

### Compare

Pick A, pick B (any mix) → two-line normalized 1-year performance chart (plotext), table of 30d/90d/1y returns, volatility, max drawdown, RSI, correlation of daily returns (NumPy), plain-English verdict. Then: Compare again / Back.

### Watchlist

- Saved assets with live price + today's % (one CoinGecko markets call for all crypto ids + yfinance batch for stocks).
- Enter opens full report; `D` removes; `A` adds via picker; Esc back. Friendly empty state.

### Portfolio (paper holdings)

- `data.json` holds `{asset_key: {qty, avg_cost}}`.
- Table: asset, qty, avg cost, price now, value, weight %, P/L $ and %, today %. Totals row + allocation bar.
- Actions: `A` add/update holding (pick asset → enter quantity → enter average cost, Enter = today's price), `D` remove, Enter view report, Esc back.

### Glossary

Ollama-style menu of ~12 terms (Stock, Crypto, Market cap, P/E ratio, Dividend, Volatility, RSI, Moving average, Drawdown, Bull/Bear market, All-time high, Volume). Selecting one shows a plain-English definition + example in a rich panel, then returns.

### About & disclaimer

Version, data sources, "not financial advice", author line.

## Data layer

All HTTP via `requests` (15 s timeout, UA header, retry once on 429/5xx with short sleep). Raw responses cached to `cache/<type>_<slug>.json` with timestamp (TTL 10 min; stale used with banner when offline). Cache files refresh their mtime on a hit, unused files older than 30 days are removed, and the cache is capped at 200 files. `OFFLINE` is enforced in the HTTP helpers, so `--offline` never touches the network. Stock history uses adjusted closes (`Adj Close` / chart `adjclose`); latest price and previous close stay raw.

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

## Analysis (NumPy + pandas + SciPy)

DataFrame indexed by date with `close`, `volume`; NaN rows dropped.

- Today's move: live price vs previous close.
- Period returns 7d/30d/90d/1y over calendar days (nearest available row); if the history is too short for a period it shows `n/a` instead of pretending the first day was a year ago. Benchmark uses the same window.
- SMA 50/200, price-vs-SMA50 words, golden/death cross detection.
- 30-day log-price slope (`numpy.polyfit`) → rising/falling/flat label.
- RSI(14) Wilder → number + zone (≤30 oversold, ≥70 overbought, else neutral).
- MACD(12,26,9): EMA line, signal, histogram.
- Bollinger(20,2) %B.
- Annualized volatility (std daily returns × √252 stocks / √365 crypto) + bucket; avg daily swing; largest 1-day gain/drop; max drawdown from running peak; beta (stocks); 95% 1-day VaR (SciPy norm); skew.
- Monte Carlo: 1,000 paths × 30 days, lognormal via drift (mean daily log return clipped) + std, seeded; percentiles 10/50/90.
- Correlation matrix (`numpy.corrcoef`) for Compare.
- Sparkline: NumPy min-max scale into `▁▂▃▄▅▆▇█`.
- "What this means": deterministic rule-based paragraph; never a prediction; always followed by disclaimer.

## Error handling

- No internet / timeout → friendly message + Retry / Back / Quit, or cached-data banner.
- Rate limited (429) → one retry after 1.5 s, then friendly message.
- Unknown symbol → "Couldn't find 'XYZ' — check the spelling or pick from the list."
- Ctrl+C anywhere → clean exit, cursor and screen restored (try/finally).
- Missing optional data (news, P/E, beta) → section omitted or `n/a`; never crashes.

## Verification

- `pip install numpy pandas scipy rich plotext==5.3.2 yfinance requests` succeeds on Python 3.15.3.
- `--json` output: `StockCrypto --json AAPL`, `--json --compare A B`, `--json --overview` print a single JSON document (no ANSI) to stdout; errors go to stderr with a non-zero exit code.
- Direct mode: `StockCrypto AAPL`, `StockCrypto TSLA`, `StockCrypto bitcoin`, `StockCrypto ethereum`, `StockCrypto PLTR`, typed coin name "dogwifhat" — complete reports.
- Market overview, Compare (AAPL vs bitcoin), Watchlist add/list/remove, Portfolio add/list/remove, Live ticker (one refresh cycle), Glossary, About, Save .txt + .html + .csv.
- Menu render states: sections, cursor bar, filter, no-match row, scroll overflow, More... expansion, empty states.
- Offline path: `--offline` with cache → banner; no cache → friendly error.
- `StockCrypto` typed in a fresh shell runs via the `.cmd` shim on PATH; non-TTY numbered fallback works.
