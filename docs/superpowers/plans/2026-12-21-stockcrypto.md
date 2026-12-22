# StockCrypto Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `StockCrypto`, a single-file, Ollama-styled terminal app that looks up any cryptocurrency or stock, pulls live data, and prints a polished plain-English report with charts, fundamentals, news, Monte Carlo range, plus Market overview, Compare, Watchlist, Paper portfolio, Live ticker, Glossary, exports and offline cache.

**Architecture:** One Python file `C:\Users\kevin\StockCrypto\StockCrypto.py` organized in layers: utilities → custom ANSI TUI engine → catalogs → data layer (requests + yfinance + cache) → analysis (pandas/numpy/scipy) → rich renderers + plotext/SVG charts → feature flows → CLI entry. A 1-line `StockCrypto.cmd` shim plus a user PATH entry makes `StockCrypto` runnable from any terminal.

**Tech Stack:** Python 3.15.3, numpy, pandas, scipy, rich, plotext, yfinance, requests, pyfiglet.

**Spec:** `C:\Users\kevin\StockCrypto\DESIGN.md`

## Global Constraints

- Single file: `C:\Users\kevin\StockCrypto\StockCrypto.py`; shim `StockCrypto.cmd`; data in `data.json`, cache in `cache\`, exports in `reports\`.
- No API keys. CoinGecko for crypto; yfinance primary + Yahoo chart API fallback (UA: full Chrome UA, `range=1mo`/`1y`; `range=5d` is 404) + Stooq CSV fallback for stocks.
- Menu look: bold title, italic grey `Type to filter...`, sections `Recent`/`Recommended`/`More`, `▸` cursor on bold bg-236 row, grey descriptions indented 6, help footer `↑/↓ navigate • enter select • esc quit|cancel`, inline `More...` expansion on main menu.
- Never crash on bad input, missing optional fields, rate limits or offline; Ctrl+C restores cursor/screen.
- All user-facing prose is plain English for someone who knows nothing about stocks; every report ends with a not-financial-advice line.

## Review Focus

- Non-TTY stdin (piped input) must fall back to numbered prompts instead of hanging or crashing on `msvcrt`.
- Missing optional data (news, P/E, beta, analyst target, dividend) must omit or show `n/a`, never raise.
- CoinGecko 429 / Yahoo hiccup must retry once, then use stale cache with an `OFFLINE` banner or show a friendly Retry/Back/Quit menu.
- Unknown symbol or typo typed into the picker must return to the picker with a friendly message, not exit.
- Wide/narrow terminals and unicode symbols (`▸ ▲ ▼ ● ▁▂▃▄▅▆▇█`) must not crash on Windows console encoding.

---

### Task 1: Install dependencies & scaffold

**Files:** Create `StockCrypto.py`, `StockCrypto.cmd`.
**Produces:** `VERSION`, `BASE_DIR`, `REPORTS_DIR`, `CACHE_DIR`, `DATA_FILE`, `APP_NAME`; `fmt_money`, `fmt_pct`, `fmt_big`, `slugify`, `strip_ansi`, `load_json`, `save_json`.
- [ ] `pip install numpy pandas scipy rich plotext yfinance requests pyfiglet` → verify imports.
- [ ] Create skeleton with constants + formatting helpers; test `fmt_big(1.23e12) == "$1.23T"`, `slugify("Bitcoin (BTC)") == "bitcoin-btc"`.

### Task 2: ANSI TUI engine

**Files:** `StockCrypto.py` (TUI section). **Produces:** `read_key()`, `Menu(title, items, filter_hint=True, keys=None, out=None)`, `Menu.run() -> value|None`, `numbered_prompt(title, items)`, `alt_screen()` context manager.
- Items: dicts `{name, description, badge, section, value, custom}`; sections pinned in order Recent/Recommended/More; window 10 rows; filter switches to `Top Results`; no-match appends `Look up "<text>"`; `expand_more` for main menu `More...`.
- [ ] Scripted-key tests: down/up moves cursor, Enter returns value, Esc returns None, typing filters, Backspace edits, `More...` expands on cursor-down and collapses on cursor-up, filter no-match yields custom row.

### Task 3: Catalogs & pickers

**Files:** `StockCrypto.py` (catalogs + `pick_asset`). **Produces:** `CRYPTO_CATALOG` (~70 verified CoinGecko ids), `STOCK_CATALOG` (~150 verified tickers), `make_picker_items(kind, recent, watchlist)`, `resolve_crypto(text)`, `resolve_stock(text)`.
- Recommended 6 + More (rest, scrollable); badges `★` watchlisted; custom lookup via CoinGecko `/search` or ticker normalization (`BRK.B`→`BRK-B`).
- [ ] Tests: catalog ids non-empty/unique, picker items have sections + descriptions, filter "nvid" finds NVDA, resolve "btc" → bitcoin.

### Task 4: Data layer

**Files:** `StockCrypto.py` (data section). **Produces:** `NetworkError`, `UnknownAsset`, `http_json(url, params, cache_key, ttl)` → `(data, stale_at|None)`; `fetch_crypto(cid, force=False)`; `fetch_stock(ticker, force=False)`; `fetch_benchmark(kind)`; `fetch_overview()`; `fetch_quotes(specs)`; `fetch_live(spec)`; `search_crypto(text)`.
- Asset dict: `kind, id, symbol, name, price, prev_close, change_pct, day_high, day_low, week52_high, week52_low, currency, exchange, source, fetched_at, stale, history(DataFrame: close, volume), fundamentals{}, news[], benchmark, quote_extra{}`.
- [ ] Tests: fetch bitcoin & AAPL live; cached second call fast; unknown ticker raises `UnknownAsset`; `fetch_overview` has top10/movers/trending/fng/indexes; `fetch_quotes` returns price+change.

### Task 5: Analysis engine

**Files:** `StockCrypto.py` (analysis section). **Produces:** `analyze(asset, benchmark_history=None) -> dict` with keys `returns`, `bench_returns`, `sma50`, `sma200`, `cross`, `slope_pct`, `slope_label`, `rsi`, `rsi_zone`, `macd`, `macd_signal`, `macd_hist`, `boll_pctb`, `vol_ann`, `vol_bucket`, `avg_swing`, `best_day`, `worst_day`, `max_dd`, `current_dd`, `var95`, `skew`, `beta`, `monte_carlo{p10,p50,p90,pct10,pct50,pct90}`, `sparkline`, `summary`.
- [ ] Tests on synthetic series: RSI in [0,100], flat series → RSI ~50-ish & vol 0, monotonic up → positive slope label, drawdown -50% on halved series, sparkline length 30, MC p10<p50<p90.

### Task 6: Renderers & exports

**Files:** `StockCrypto.py` (render section). **Produces:** `render_report(asset, m, console)`, `report_to_text(asset, m)`, `plot_chart(asset, width, height) -> str`, `build_html(asset, m) -> str`, `save_report(asset, m, kind) -> path`.
- Sections: header panel, QUICK LOOK (52w bar), PERFORMANCE vs benchmark, TREND, RISK, FUNDAMENTALS, NEWS, CHART (plotext 60d + sparkline), POSSIBLE 30-DAY RANGE, LAST 10 DAYS, WHAT THIS MEANS, disclaimer.
- [ ] Tests: `report_to_text` contains all section headers for AAPL and bitcoin; HTML contains `<svg`, asset name, disclaimer; plotext string non-empty; files written to `reports\`.

### Task 7: Feature views & flows

**Files:** `StockCrypto.py` (views section). **Produces:** `render_overview(data)`, `flow_overview()`, `flow_compare()`, `flow_watchlist()`, `flow_portfolio()`, `flow_live_ticker(spec)`, `flow_glossary()`, `flow_about()`, `GLOSSARY`, `Watchlist`/`Portfolio` helpers in `data.json`.
- [ ] Tests: compare AAPL vs bitcoin returns metrics + correlation in [-1,1]; watchlist add/list/remove persists; portfolio totals & P/L math on known numbers; glossary terms render.

### Task 8: Interactive wiring & CLI

**Files:** `StockCrypto.py` (flows + `main`). **Produces:** `main(argv)`; direct mode `StockCrypto AAPL`; `--version`, `--help`, `--offline`; main menu loop; after-report menu; recent tracking; error screens.
- [ ] Tests: `python StockCrypto.py --version`; direct mode prints report for AAPL and bitcoin; `--offline` with cache shows banner; unknown direct symbol prints friendly message and exit code 0/1 (non-crash).

### Task 9: Shim, PATH, end-to-end verification

**Files:** `StockCrypto.cmd`; user PATH registry.
- [ ] `StockCrypto.cmd` calls `python "%~dp0StockCrypto.py" %*`; add folder to HKCU PATH.
- [ ] Fresh shell: `StockCrypto --version` works; direct reports for TSLA, PLTR, ethereum, dogwifhat; overview/compare/watchlist/portfolio/glossary render tests pass; menu scripted-key tests pass; save txt/html/csv verified.
