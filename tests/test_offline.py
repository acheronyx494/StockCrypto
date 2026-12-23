# -*- coding: utf-8 -*-
"""Offline unit tests for StockCrypto (no network)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import StockCrypto as sc
import numpy as np
import pandas as pd
from rich.console import Console

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILS.append(name)


def make_asset(kind="stock", name="Test Corp", symbol="TEST", prices=None, chg=0.01):
    if prices is None:
        rng = np.random.default_rng(7)
        rets = rng.normal(0.0006, 0.012, 260)
        prices = 100 * np.exp(np.cumsum(rets))
    idx = pd.bdate_range(end="2026-12-21", periods=len(prices))
    df = pd.DataFrame({"close": [float(p) for p in prices], "volume": [1_000_000.0] * len(prices)}, index=idx)
    price = float(prices[-1])
    return {
        "kind": kind, "id": symbol, "symbol": symbol, "name": name,
        "price": price, "prev_close": price / (1 + chg), "change_pct": chg,
        "day_high": price * 1.01, "day_low": price * 0.99,
        "week52_high": float(max(prices)), "week52_low": float(min(prices)),
        "currency": "USD", "exchange": "NasdaqGS", "source": "Test",
        "fetched_at": "2026-12-21 10:00", "stale": False, "stale_at": None,
        "history": df,
        "fundamentals": {"market_cap": 1.23e12, "trailing_pe": 25.4, "forward_pe": 22.1,
                         "dividend_yield": 0.012, "beta": 1.1, "sector": "Technology",
                         "industry": "Software", "target_mean": price * 1.1,
                         "recommendation": "buy", "avg_volume": 5_000_000},
        "news": [{"title": "Test headline", "publisher": "Wire", "date": "2026-12-20T10:00:00Z", "url": ""}],
        "benchmark_kind": "crypto" if kind == "crypto" else "stock",
    }


print("== helpers ==")
check("fmt_big T", sc.fmt_big(1.23e12) == "$1.23T", sc.fmt_big(1.23e12))
check("fmt_big B", sc.fmt_big(4.5e9) == "$4.50B")
check("slugify", sc.slugify("Bitcoin (BTC)") == "bitcoin-btc", sc.slugify("Bitcoin (BTC)"))
check("fmt_price tiny", sc.fmt_price(0.00001234) == "$0.00001234", sc.fmt_price(0.00001234))
check("fmt_price small", sc.fmt_price(0.01234) == "$0.0123", sc.fmt_price(0.01234))
check("fmt_price big", sc.fmt_price(1234.5) == "$1,234.50")
check("fmt_pct", sc.fmt_pct(0.0123) == "+1.23%")
check("strip_ansi", sc.strip_ansi("\x1b[1mhi\x1b[0m") == "hi")

print("== catalogs ==")
cids = [c["id"] for c in sc.CRYPTO_CATALOG]
stks = [s["id"] for s in sc.STOCK_CATALOG]
check("crypto count", len(cids) >= 65, len(cids))
check("crypto unique", len(set(cids)) == len(cids))
check("stock count", len(stks) >= 130, len(stks))
check("stock unique", len(set(stks)) == len(stks))
check("crypto rec 6", sum(1 for c in sc.CRYPTO_CATALOG if c["rec"]) == 6)
check("stock rec 6", sum(1 for s in sc.STOCK_CATALOG if s["rec"]) == 6)
check("all descs", all(c["desc"] and c["symbol"] and c["name"] for c in sc.CRYPTO_CATALOG + sc.STOCK_CATALOG))
check("symbols unique crypto", len({c["symbol"] for c in sc.CRYPTO_CATALOG}) == len(cids))

print("== menus ==")
items = [sc.MenuItem(f"Item {i}", f"desc {i}", i) for i in range(5)]
out = io.StringIO()
m = sc.Menu("Pick", items, filterable=False, keys=["down", "down", "up", "enter"], out=out)
check("nav returns 1", m.run() == 1)
m = sc.Menu("Pick", items, filterable=False, keys=["esc"], out=out)
check("esc None", m.run() is None)
m = sc.Menu("Pick", items, filterable=False, keys=["j", "j", "k", "enter"], out=out)
check("jk nav", m.run() == 1)

_data_file = Path(sc.DATA_FILE)
_orig_data = _data_file.read_text(encoding="utf-8") if _data_file.exists() else None
data = sc.load_data()
for k in ("watchlist", "portfolio"):
    data[k] = []
data["recent"] = []
sc.save_data(data)
pitems = sc.make_picker_items("stock", [], [])
out = io.StringIO()
m = sc.Menu("Select stock to look up:", pitems, filterable=True, keys=list("nvid") + ["enter"], out=out)
val = m.run()
check("filter nvid -> NVDA", isinstance(val, dict) and val.get("id") == "NVDA", val)
check("filter text in render", "nvid" in m.render())
m = sc.Menu("Select stock to look up:", pitems, filterable=True, keys=list("appl") + ["backspace", "enter"], out=out)
val = m.run()
check("filter appl -> AAPL", isinstance(val, dict) and val.get("id") == "AAPL", val)
# custom factory
def fac(text):
    return sc.MenuItem(f'Look up "{text}"', "custom", {"kind": "stock", "id": text.upper(), "query": text, "name": text, "symbol": ""}, custom=True)
m = sc.Menu("Select stock to look up:", pitems, filterable=True, custom_item_factory=fac, keys=list("zzzq") + ["enter"], out=out)
val = m.run()
check("filter custom row", isinstance(val, dict) and val.get("query") == "zzzq", val)
m2 = sc.Menu("Select stock to look up:", pitems, filterable=True, keys=list("zzzq"), out=out)
m2.run()
check("no matches text", "(no matches)" in sc.strip_ansi(m2.render()), sc.strip_ansi(m2.render())[:200])

# sections, cursor bar, overflow
m = sc.Menu("Select stock to look up:", pitems, filterable=True, help_text="↑/↓ navigate • enter select • esc cancel", keys=[], out=out)
r = m.render()
plain = sc.strip_ansi(r)
check("title italic hint", "Type to filter..." in r and "\x1b[3m" in r)
check("sections", "Recommended" in plain and "More" in plain)
check("cursor glyph", "▸ " in plain)
check("selected bg 236", "\x1b[48;5;236m" in r)
check("overflow", "... and " in plain and " more" in plain, [l for l in plain.splitlines() if "more" in l])
check("help footer", "↑/↓ navigate • enter select • esc cancel" in plain)
check("window <= 10 items", sum(1 for l in plain.splitlines() if (l.startswith("  ▸ ") or l.startswith("    ")) and not l.startswith("      ")) <= 10)

# More... expansion on main menu
base = [sc.MenuItem(f"B{i}", "", f"b{i}") for i in range(6)] + [sc.MenuItem("More...", "extra", "__more__")]
expanded = base[:-1] + [sc.MenuItem("Live ticker", "", "live"), sc.MenuItem("Glossary", "", "glossary")]
m = sc.Menu("Main", base, expanded_items=expanded, keys=["down"] * 5 + ["down"], out=out)
# after 6 downs: cursor on More... (5) -> 6th down expands, cursor 6
m._move(1); m._move(1); m._move(1); m._move(1); m._move(1)
check("cursor on More", m.cursor == 5 and not m.expanded)
m._move(1)
check("expands inline", m.expanded and m.cursor == 6)
r = sc.strip_ansi(m.render())
check("expanded shows live", "Live ticker" in r and "More..." not in r, r)
m._move(-1)
check("collapses on up", (not m.expanded) and m.cursor == 5)
m2 = sc.Menu("Main", base, expanded_items=expanded, keys=["enter"], out=out)
m2.cursor = 6
check("enter on More expands", m2._select_current() == (False, None) and m2.expanded)

# hotkeys
hk_items = [sc.MenuItem("A1", "", "a1"), sc.MenuItem("A2", "", "a2"), sc.MenuItem("Add", "", "__add__")]
m = sc.Menu("WL", hk_items, hotkeys={"a": "__add__", "d": "__remove__"}, keys=["down", "a"], out=out)
check("hotkey returns + last_value", m.run() == "__add__" and m.last_value == "a2", m.last_value)

# numbered fallback
old_stdin = sys.stdin
sys.stdin = io.StringIO("2\n")
m = sc.Menu("Pick", items, filterable=False, out=out)
check("numbered pick", m.run() == 1)
sys.stdin = io.StringIO("nvid\n")
m = sc.Menu("Select stock", pitems, filterable=True, out=out)
val = m.run()
check("numbered filter unique", isinstance(val, dict) and val.get("id") == "NVDA", val)
sys.stdin = old_stdin

print("== analysis ==")
up = make_asset(prices=list(np.linspace(50, 150, 260)))
mu = sc.analyze(up, None)
check("uptrend slope label", mu["slope_label"] in ("rising steadily", "rising gently"), mu["slope_label"])
check("uptrend RSI high", mu["rsi"] is not None and mu["rsi"] > 60, mu["rsi"])
check("uptrend max_dd 0", mu["max_dd"] is not None and mu["max_dd"] > -1e-9, mu["max_dd"])
check("returns 1y ~+200%", abs(mu["returns"][365] - 2.0) < 0.02, mu["returns"][365])
check("sparkline len 30", len(mu["sparkline"]) == 30)
mc = mu["monte_carlo"]
check("MC ordered", mc and mc["p10"] < mc["p50"] < mc["p90"], mc)
mr = sc.analyze(make_asset(), None)["monte_carlo"]
check("MC pct", mr["pct10"] < 0 < mr["pct90"], mr)

half = make_asset(prices=[100.0] * 130 + [50.0] * 130)
mh = sc.analyze(half, None)
check("halved max_dd -50%", abs(mh["max_dd"] + 0.5) < 1e-6, mh["max_dd"])
flat = make_asset(prices=[100.0] * 260)
mf = sc.analyze(flat, None)
check("flat vol 0", mf["vol_ann"] is not None and mf["vol_ann"] < 1e-9, mf["vol_ann"])
check("flat rsi none/50", mf["rsi"] in (None, 50.0), mf["rsi"])
check("flat rsi label", mf["rsi_label"] == "neutral", mf["rsi_label"])
check("summary text", isinstance(mf["summary"], str) and len(mf["summary"]) > 30)
rsi = sc.compute_rsi(pd.Series([float(x) for x in np.linspace(10, 20, 40)]))
check("rsi in [0,100]", rsi is not None and 0 <= rsi <= 100, rsi)

print("== report render ==")
asset = make_asset()
bench = pd.Series(np.linspace(100, 120, 260), index=asset["history"].index)
m = sc.analyze(asset, bench)
buf = io.StringIO()
con = Console(file=buf, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_report(asset, m, con)
txt = buf.getvalue()
for h in ["QUICK LOOK", "PERFORMANCE", "TREND", "RISK", "FUNDAMENTALS", "NEWS", "CHART", "POSSIBLE 30-DAY RANGE", "LAST 10 DAYS", "Not financial advice"]:
    check(f"report has {h}", h in txt)
check("report has no WHAT THIS MEANS", "WHAT THIS MEANS" not in txt and "What this means" not in txt)
check("report has no summary text", m["summary"] not in txt)
check("report ends with disclaimer", txt.strip().splitlines()[-1] == "Not financial advice — prices can be delayed or wrong.")

print("== directional chart colours ==")
_plot_calls = []
_scatter_calls, _x_ticks, _y_limits = [], [], []
_fake_plotext = types.SimpleNamespace(
    clf=lambda: None,
    plot=lambda xs, ys, **kwargs: _plot_calls.append((list(xs), list(ys), dict(kwargs))),
    scatter=lambda xs, ys, **kwargs: _scatter_calls.append((list(xs), list(ys), dict(kwargs))),
    xticks=lambda ticks, labels: _x_ticks.append((list(ticks), list(labels))),
    ylim=lambda low, high: _y_limits.append((low, high)),
    title=lambda value: None,
    plotsize=lambda width, height: None,
    theme=lambda value: None,
    build=lambda: "fake-chart",
)
_orig_plotext = sys.modules.get("plotext")
sys.modules["plotext"] = _fake_plotext
try:
    _chart = sc.plot_chart(
        [10, 12, 9, 9, 11], title="TEST",
        time_labels=("24h ago", "12h ago", "Now"), x_values=[100.0, 200.0, 300.0, 400.0, 500.0], current_price=11.5,
    )
    check("chart draws one continuous series", len(_plot_calls) == 1 and _plot_calls[0][0] == [100.0, 200.0, 300.0, 400.0, 500.0] and _plot_calls[0][1] == [10, 12, 9, 9, 11], _plot_calls)
    check("chart colours overall direction", _plot_calls[0][2].get("color") == "green", _plot_calls)
    check("chart keeps braille line and current-price marker", _plot_calls[0][2].get("marker") == "braille" and _scatter_calls == [([500.0], [11.5], {"color": "yellow", "marker": "●"})], _scatter_calls)
    check("chart has timestamp-aligned time-axis labels", _x_ticks == [([100.0, 300.0, 500.0], ["24h ago", "12h ago", "Now"])], _x_ticks)
    check("chart uses padded local price range", len(_y_limits) == 1 and _y_limits[0][0] < 9 and _y_limits[0][1] > 12, _y_limits)
    check("chart output generated", _chart == "fake-chart")
finally:
    if _orig_plotext is None:
        sys.modules.pop("plotext", None)
    else:
        sys.modules["plotext"] = _orig_plotext

_spark = sc.colored_sparkline([10, 12, 9, 9, 11])
check("directional sparkline keeps its glyphs", str(_spark) == sc.sparkline([10, 12, 9, 9, 11]))
check("directional sparkline colours rising and falling points", [str(span.style) for span in _spark.spans] == ["dim", "bold green", "bold red", "dim", "bold green"], [str(span.style) for span in _spark.spans])

print("== _clear_screen ==")
class _FakeTtyFile:
    def __init__(self):
        self.out = io.StringIO()
    def isatty(self):
        return True
    def write(self, s):
        self.out.write(s)
    def flush(self):
        pass

_f = _FakeTtyFile()
_con_tty = Console(file=_f, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc._clear_screen(_con_tty)
check("_clear_screen clears scrollback and screen on tty console", "\x1b[3J\x1b[2J\x1b[H" in _f.out.getvalue())
_buf_ns = io.StringIO()
_con_ns = Console(file=_buf_ns, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc._clear_screen(_con_ns)
check("_clear_screen no-op on non-tty console", "\x1b[3J" not in _buf_ns.getvalue() and "\x1b[2J" not in _buf_ns.getvalue())
sc.render_report(asset, m, _con_ns)
check("render_report on non-tty does not write escape", "\x1b[3J" not in _buf_ns.getvalue() and "\x1b[2J" not in _buf_ns.getvalue())
check("report has name", "Test Corp (TEST)" in txt)
check("report has news", "Test headline" in txt)
text_export = sc.report_to_text(asset, m)
check("text export plain", "QUICK LOOK" in text_export and "\x1b[" not in text_export)

html = sc.build_html(asset, m)
check("html svg", "<svg" in html and "<polyline" in html)
check("html name", "Test Corp" in html)
check("html disclaimer", "Not financial advice" in html)
check("html news", "Test headline" in html)
check("html has no What this means", "What this means" not in html and ".summary" not in html)

crypto_asset = make_asset(kind="crypto", name="Testcoin", symbol="TST", chg=-0.03)
crypto_asset["fundamentals"] = {"market_cap": 2e11, "rank": 3, "volume_24h": 5e9, "circulating": 1e8, "max_supply": 2e8, "ath": 500.0, "ath_change_pct": -0.5}
crypto_asset["news"] = []
mc_m = sc.analyze(crypto_asset, None)
buf2 = io.StringIO()
con2 = Console(file=buf2, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_report(crypto_asset, mc_m, con2)
ct = buf2.getvalue()
check("crypto report rank", "#3 by market cap" in ct)
check("crypto report no NEWS section", "NEWS" not in ct)
check("crypto report ATH", "All-time high" in ct)

print("== portfolio math ==")
pm = sc.portfolio_math([
    {"qty": 10, "avg_cost": 100.0, "price": 150.0, "change_pct": 0.02},
    {"qty": 5, "avg_cost": 200.0, "price": 100.0, "change_pct": -0.01},
])
check("total value", abs(pm["total_value"] - 2000.0) < 1e-9, pm["total_value"])
check("total cost", abs(pm["total_cost"] - 2000.0) < 1e-9)
check("total pnl 0", abs(pm["total_pnl"]) < 1e-9)
check("weights", abs(pm["rows"][0]["weight"] - 0.75) < 1e-9 and abs(pm["rows"][1]["weight"] - 0.25) < 1e-9)
check("row pnl", abs(pm["rows"][0]["pnl"] - 500.0) < 1e-9 and abs(pm["rows"][1]["pnl"] + 500.0) < 1e-9)
check("row pnl pct", abs(pm["rows"][0]["pnl_pct"] - 0.5) < 1e-9 and abs(pm["rows"][1]["pnl_pct"] + 0.5) < 1e-9)
check("today pct sign", pm["today_pct"] is not None)

print("== compare ==")
a = make_asset(name="Alpha", symbol="ALP", chg=0.01)
b = make_asset(name="Beta", symbol="BET", chg=-0.01, prices=[float(x) for x in np.linspace(80, 90, 260)])
res = sc.compare_assets(a, b)
check("compare corr range", res["corr"] is not None and -1.0 <= res["corr"] <= 1.0, res["corr"])
check("compare verdict names", "Alpha" in res["verdict"] and "Beta" in res["verdict"])
check("compare norm", len(res["norm_a"]) == 260 and abs(res["norm_a"][0] - 100.0) < 1e-9)
buf3 = io.StringIO()
con3 = Console(file=buf3, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_compare(a, b, res, con3)
ct3 = buf3.getvalue()
for h in ["GROWTH OF $100", "HEAD TO HEAD", "Daily correlation", "Not financial advice"]:
    check(f"compare has {h}", h in ct3)
check("compare has no WHAT THIS MEANS", "WHAT THIS MEANS" not in ct3 and "What this means" not in ct3)

print("== overview render ==")
ov = {
    "top10": [{"rank": i + 1, "id": f"c{i}", "symbol": f"C{i}", "name": f"Coin{i}", "price": 100.0 + i, "chg24": 0.01 * (-1) ** i, "chg7": 0.05, "mcap": 1e11} for i in range(10)],
    "gainers": [{"name": "Pump", "symbol": "PMP", "price": 1.23, "chg24": 0.55}],
    "losers": [{"name": "Dump", "symbol": "DMP", "price": 0.45, "chg24": -0.4}],
    "trending": [{"id": "x", "name": "Trendy", "symbol": "TRD", "rank": 42, "price": 2.5, "chg24": 0.12}],
    "fng": {"value": 72, "label": "Greed"},
    "indexes": [{"symbol": "^GSPC", "name": "S&P 500", "desc": "The 500 biggest US companies", "price": 6000.0, "change_pct": 0.004}],
    "fetched_at": "2026-12-21 10:00",
}
buf4 = io.StringIO()
con4 = Console(file=buf4, width=110, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_overview(ov, con4)
ot = buf4.getvalue()
for h in ["CRYPTO TOP 10", "BIGGEST MOVERS", "TRENDING", "FEAR & GREED", "72/100", "BIG STOCK INDEXES", "S&P 500", "Not financial advice"]:
    check(f"overview has {h}", h in ot)
buf5 = io.StringIO()
con5 = Console(file=buf5, width=76, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_overview(ov, con5)
check("overview narrow ok", "FEAR & GREED" in buf5.getvalue())

print("== glossary ==")
check("glossary >= 12", len(sc.GLOSSARY) >= 12, len(sc.GLOSSARY))
gitems = [sc.MenuItem(g["term"], g["short"], g["term"]) for g in sc.GLOSSARY]
check("glossary items", len(gitems) == len(sc.GLOSSARY) and all(g["definition"] and g["example"] for g in sc.GLOSSARY))

print("== resolve_direct ==")
check("resolve AAPL", sc.resolve_direct("AAPL")["id"] == "AAPL" and sc.resolve_direct("AAPL")["kind"] == "stock")
check("resolve bitcoin", sc.resolve_direct("bitcoin")["id"] == "bitcoin" and sc.resolve_direct("bitcoin")["kind"] == "crypto")
check("resolve dogwifhat", sc.resolve_direct("dogwifhat")["id"] == "dogwifcoin")
check("resolve apple", sc.resolve_direct("apple")["id"] == "AAPL")
check("resolve eth", sc.resolve_direct("eth")["id"] == "ethereum")
check("resolve brk.b", sc.resolve_direct("brk.b")["id"] == "BRK-B", sc.resolve_direct("brk.b"))

print("== live ticker non-interactive ==")
_orig_fetch_live = sc.fetch_live
_orig_fetch_live_history_points = sc.fetch_live_history_points
sc.fetch_live = lambda spec: {"price": 123.45, "change_pct": 0.0234, "day_high": 125.0, "day_low": 119.0}
sc.fetch_live_history_points = lambda spec: [(1000.0, 120.0), (2000.0, 121.0), (3000.0, 122.0)]
buf6 = io.StringIO()
con6 = Console(file=buf6, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
try:
    sc.flow_live_ticker({"kind": "stock", "id": "TEST", "name": "Test Corp", "symbol": "TEST"}, con6)
finally:
    sc.fetch_live = _orig_fetch_live
    sc.fetch_live_history_points = _orig_fetch_live_history_points
lt = buf6.getvalue()
check("live ticker renders", "Test Corp (TEST)" in lt and "$123.45" in lt and "+2.34%" in lt and "today" in lt and "Not financial advice" in lt, lt[:300])
check("live ticker snapshot wording", "As of" in lt and "Press any key" not in lt and "refreshes" not in lt, lt[-200:])
check("live ticker includes price history chart", "PRICE HISTORY" in lt and "HIGH" in lt and "LOW" in lt and "NOW" in lt and "Today" in lt, lt[-500:])
check("interval label", sc._interval_label(60) == "every minute" and sc._interval_label(30) == "every 30s" and sc._interval_label(120) == "every 2 min")
check("cli interval default 60", sc.build_parser().parse_args(["--live", "AAPL"]).interval == 60.0)
check("cli interval override", sc.build_parser().parse_args(["--live", "AAPL", "--interval", "15"]).interval == 15.0)

print("== inline menus (no alternate screen) ==")
check("menu inline by default", sc.Menu("Pick", items, filterable=False).inline is True)
buf_inline = io.StringIO()
m_inline = sc.Menu("What next?", items, filterable=False)
m_inline._draw(buf_inline)
first = buf_inline.getvalue()
m_inline._draw(buf_inline)
both = buf_inline.getvalue()
check("inline draw uses relative redraw", "\x1b[?1049" not in both and "\x1b[2J" not in both and "\x1b[J" in both and "\x1b[" in both[len(first):], repr(both[:120]))


class _FakeTTY(io.StringIO):
    def isatty(self):
        return True


old_in, old_out, old_rk = sys.stdin, sys.stdout, sc.read_key
fake_in, fake_out = _FakeTTY(), _FakeTTY()
_key_seq = iter(["down", "enter"])
sc.read_key = lambda: next(_key_seq, "enter")
sys.stdin, sys.stdout = fake_in, fake_out
try:
    m_tty = sc.Menu("Pick", items, filterable=False)
    val_tty = m_tty.run()
finally:
    sys.stdin, sys.stdout, sc.read_key = old_in, old_out, old_rk
tty_out = fake_out.getvalue()
check("interactive inline menu value", val_tty == 1, val_tty)
check("interactive inline no alt screen", "\x1b[?1049" not in tty_out and "\x1b[?25l" in tty_out and "\x1b[J" in tty_out and "\x1b[?25h" in tty_out, repr(tty_out[:160]))

captured = {}


class _StubMenu:
    def __init__(self, title, items, **kw):
        captured.update(kw)
        captured["title"] = title

    def run(self):
        return None


orig_menu = sc.Menu
sc.Menu = _StubMenu
try:
    res_after = sc.flow_after_report(asset, m, con)
finally:
    sc.Menu = orig_menu
check("after-report menu inline", captured.get("inline") is True and res_after == "back", captured)

# ---------------------------------------------------------------------------
# Regression tests for the 1.1.0 fixes (all offline / monkeypatched)
# ---------------------------------------------------------------------------
print("== ticker normalization & direct resolution ==")
check("normalize 7203.T keeps dot", sc._normalize_ticker("7203.T") == "7203.T", sc._normalize_ticker("7203.T"))
check("normalize 0700.HK keeps dot", sc._normalize_ticker("0700.HK") == "0700.HK", sc._normalize_ticker("0700.HK"))
check("normalize VOD.L keeps dot", sc._normalize_ticker("VOD.L") == "VOD.L", sc._normalize_ticker("VOD.L"))
check("normalize SHOP.TO keeps dot", sc._normalize_ticker("shop.to") == "SHOP.TO", sc._normalize_ticker("shop.to"))
check("normalize BRK.B -> BRK-B", sc._normalize_ticker("BRK.B") == "BRK-B" and sc._normalize_ticker("brk.b") == "BRK-B", sc._normalize_ticker("BRK.B"))
check("normalize $AAPL", sc._normalize_ticker(" $aapl ") == "AAPL", sc._normalize_ticker(" $aapl "))
check("DASH resolves to DoorDash stock", sc.resolve_direct("DASH")["kind"] == "stock" and sc.resolve_direct("DASH")["id"] == "DASH", sc.resolve_direct("DASH"))
check("dash resolves to Dash crypto", sc.resolve_direct("dash")["kind"] == "crypto" and sc.resolve_direct("dash")["id"] == "dash", sc.resolve_direct("dash"))
check("Coca Cola resolves to KO", sc.resolve_direct("Coca Cola")["id"] == "KO" and sc.resolve_direct("Coca Cola")["kind"] == "stock", sc.resolve_direct("Coca Cola"))
check("Johnson & Johnson resolves to JNJ", sc.resolve_direct("Johnson & Johnson")["id"] == "JNJ", sc.resolve_direct("Johnson & Johnson"))
check("7203.T resolves as stock", sc.resolve_direct("7203.T")["kind"] == "stock" and sc.resolve_direct("7203.T")["id"] == "7203.T", sc.resolve_direct("7203.T"))
check("spaced company name -> stock query", sc.resolve_direct("Some New Company")["kind"] == "stock" and sc.resolve_direct("Some New Company")["id"] is None, sc.resolve_direct("Some New Company"))

print("== resolve_spec / picker custom row ==")
check("resolve_spec company name via search", True)  # replaced below with fake search
_orig_search_stock = sc.search_stock
sc.search_stock = lambda q: [{"symbol": "KO", "name": "The Coca-Cola Company", "exchange": "NYSE", "type": "EQUITY", "rank": 0}]
try:
    rs = sc.resolve_spec({"kind": "stock", "id": None, "query": "Coca Cola", "name": "Coca Cola", "symbol": ""})
    check("resolve_spec stock query -> search result", rs["id"] == "KO" and rs["name"] == "The Coca-Cola Company" and rs["symbol"] == "KO", rs)
    rs2 = sc.resolve_spec({"kind": "stock", "id": "ZZZZ", "query": "ZZZZ", "name": "ZZZZ", "symbol": "ZZZZ"})
    check("resolve_spec ticker row skips search", rs2["id"] == "ZZZZ" and rs2["symbol"] == "ZZZZ", rs2)
finally:
    sc.search_stock = _orig_search_stock
# picker custom row for a company name is a search row, not a mashed ticker
_menu_out = io.StringIO()
_m = sc.Menu("Select stock to look up:", pitems, filterable=True, out=_menu_out)
_m.filter = "coca cola"
_items = _m._filtered_items()
check("picker company name row matches catalog", len(_items) == 0, [(i.name, i.value) for i in _items])
_custom_co = sc.make_custom_item("stock", "coca cola")
check("picker company name row", _custom_co is not None and _custom_co.value.get("id") is None and _custom_co.value.get("query") == "coca cola" and "Search Yahoo Finance" in _custom_co.description, _custom_co and (_custom_co.name, _custom_co.description, _custom_co.value))
_custom_tk = sc.make_custom_item("stock", "7203.t")
check("picker ticker row keeps suffix", _custom_tk is not None and _custom_tk.value.get("id") == "7203.T" and "(7203.T)" in _custom_tk.name, _custom_tk and (_custom_tk.name, _custom_tk.value))
_m3 = sc.Menu("Select stock to look up:", pitems, filterable=True, custom_item_factory=lambda t: sc.make_custom_item("stock", t), out=_menu_out)
_m3.filter = "coca cola"
_items3 = _m3._filtered_items()
check("picker shows company lookup row", len(_items3) == 1 and _items3[0].value.get("id") is None, [(i.name, i.value) for i in _items3])
_custom_cr = sc.make_custom_item("crypto", "newcoin")
check("picker crypto row searches CoinGecko", _custom_cr is not None and _custom_cr.value.get("kind") == "crypto" and _custom_cr.value.get("id") is None, _custom_cr and _custom_cr.value)

print("== period_return & short history ==")
_full = make_asset(prices=[100.0] * 200 + [120.0] * 60)
check("period_return 1y full history", sc.period_return(_full["history"]["close"], 365) is not None)
_short_prices = [float(x) for x in np.linspace(100, 110, 40)]
_short = make_asset(prices=_short_prices)
_sr = sc.analyze(_short, _full["history"]["close"])
check("short history 1y return None", _sr["returns"][365] is None, _sr["returns"])
check("short history 90d return None", _sr["returns"][90] is None, _sr["returns"])
check("short history 7d return present", _sr["returns"][7] is not None, _sr["returns"])
check("short history benchmark 1y present", _sr["bench_returns"][365] is not None, _sr["bench_returns"])
check("short history summary no year beat claim", "Over the past year" not in _sr["summary"], _sr["summary"])
check("period_return too-short series None", sc.period_return(pd.Series([1.0, 2.0, 3.0]), 7) is None)
_short_asset2 = make_asset(prices=_short_prices)
check("build_html short history n/a", "n/a" in sc.build_html(_short_asset2, sc.analyze(_short_asset2, None)))

print("== offline guard ==")
_orig_get = sc.requests.get
def _no_network(*a, **kw):
    raise AssertionError("network call attempted while OFFLINE")
sc.requests.get = _no_network
sc.OFFLINE = True
try:
    for label, fn in [
        ("_get_json offline", lambda: sc._get_json("https://example.com")),
        ("_stock_yahoo_chart offline", lambda: sc._stock_yahoo_chart("AAPL")),
        ("search_crypto offline", lambda: sc.search_crypto("zzzznotacoin")),
        ("search_stock offline", lambda: sc.search_stock("Coca Cola")),
        ("fetch_live offline no cache", lambda: sc.fetch_live({"kind": "stock", "id": "NOPE", "name": "Nope", "symbol": "NOPE"})),
    ]:
        try:
            fn()
            check(label, False, "no error")
        except sc.NetworkError:
            check(label, True)
        except Exception as exc:
            check(label, False, repr(exc))
    check("rss news offline empty", sc._fetch_rss_news("bitcoin") == [])
    _tmp_cache = tempfile.TemporaryDirectory()
    _old_cache_dir = sc.CACHE_DIR
    sc.CACHE_DIR = Path(_tmp_cache.name)
    try:
        sc._write_cache("stock_cached", {"meta": {"name": "Cached Co", "symbol": "CACH", "price": 12.5, "prev_close": 12.0, "source": "Test"}, "history": {"dates": ["2026-12-18", "2026-12-21"], "close": [12.0, 12.5], "volume": [1, 1]}})
        tick = sc.fetch_live({"kind": "stock", "id": "CACHED", "name": "Cached Co", "symbol": "CACH"})
        check("offline fetch_live uses cache", tick["price"] == 12.5 and tick.get("stale") is True, tick)
        buf_off = io.StringIO()
        con_off = Console(file=buf_off, width=100, force_terminal=False, color_system=None, highlight=False, soft_wrap=False)
        sc.flow_live_ticker({"kind": "stock", "id": "CACHED", "name": "Cached Co", "symbol": "CACH"}, con_off)
        off_txt = buf_off.getvalue()
        check("offline ticker shows saved price", "$12.50" in off_txt and "OFFLINE" in off_txt and "Press any key" not in off_txt, off_txt[:400])
    finally:
        sc.CACHE_DIR = _old_cache_dir
        _tmp_cache.cleanup()
finally:
    sc.OFFLINE = False
    sc.requests.get = _orig_get

print("== NO_COLOR menus ==")
os.environ["NO_COLOR"] = "1"
try:
    _nc_items = [sc.MenuItem("Alpha", "first", "a", section="Recommended", badge="★"), sc.MenuItem("Beta", "second", "b", section="Recommended")]
    _nc = sc.Menu("Pick one", _nc_items, filterable=True, filter_hint="Type to filter...")
    _nc_r = _nc.render()
    check("no-color has no 256-colour codes", "38;5;" not in _nc_r and "48;5;" not in _nc_r, repr(_nc_r[:200]))
    check("no-color keeps cursor/bold/reverse", "▸ " in _nc_r and "\x1b[1m" in _nc_r and "\x1b[7m" in _nc_r, repr(_nc_r[:200]))
    check("no-color keeps text", "Type to filter..." in sc.strip_ansi(_nc_r) and "first" in sc.strip_ansi(_nc_r))
finally:
    os.environ.pop("NO_COLOR", None)
_col_r = sc.Menu("Pick one", _nc_items, filterable=False).render()
check("colour menus still use 236 bar", "\x1b[48;5;236m" in _col_r)

print("== POSIX key decoding ==")
_posix_cases = [
    (b"\x1b[A", "up"), (b"\x1b[B", "down"), (b"\x1b[C", "right"), (b"\x1b[D", "left"),
    (b"\x1bOA", "up"), (b"\x1bOB", "down"), (b"\x1b[H", "home"), (b"\x1b[F", "end"),
    (b"\x1b[5~", "pgup"), (b"\x1b[6~", "pgdn"), (b"\x1b", "esc"), (b"\r", "enter"),
    (b"\n", "enter"), (b"\x7f", "backspace"), (b"\x08", "backspace"), (b"a", "a"),
    (b" ", "space"), (b"\x03", "ctrl_c"), (b"\x1b[1;5C", "right"), (b"\x1b[3~", "delete"),
]
for seq, expected in _posix_cases:
    got = sc._decode_posix_key(seq)
    check(f"decode {seq!r}", got == expected, got)

print("== cache pruning ==")
_tmp_cache2 = tempfile.TemporaryDirectory()
_old_cache_dir2 = sc.CACHE_DIR
sc.CACHE_DIR = Path(_tmp_cache2.name)
try:
    sc._write_cache("fresh", {"x": 1})
    old_path = sc._cache_file("stale")
    old_path.write_text(json.dumps({"fetched_at": "2020-01-01T00:00:00+00:00", "data": {}}), encoding="utf-8")
    old_time = time.time() - 40 * 86400
    os.utime(old_path, (old_time, old_time))
    sc._prune_cache()
    check("old cache file pruned", not old_path.exists())
    check("fresh cache file kept", sc._cache_file("fresh").exists())
    # touch on read
    p_fresh = sc._cache_file("fresh")
    os.utime(p_fresh, (old_time + 30 * 86400, old_time + 30 * 86400))  # 10 days ago
    before_mtime = p_fresh.stat().st_mtime
    _ = sc._read_cache("fresh")
    check("cache hit refreshes mtime", p_fresh.stat().st_mtime > before_mtime)
    # cap count
    for p in list(sc.CACHE_DIR.glob("*.json")):
        p.unlink()
    base = time.time() - 1000
    for i in range(sc.CACHE_MAX_FILES + 5):
        fp = sc.CACHE_DIR / f"cap-{i:03d}.json"
        fp.write_text(json.dumps({"fetched_at": "2026-12-20T00:00:00+00:00", "data": {"i": i}}), encoding="utf-8")
        os.utime(fp, (base + i, base + i))
    sc._prune_cache()
    remaining = sorted(p.name for p in sc.CACHE_DIR.glob("*.json"))
    check("cache capped to max files", len(remaining) == sc.CACHE_MAX_FILES, len(remaining))
    check("oldest cache files removed", "cap-000.json" not in remaining and f"cap-{sc.CACHE_MAX_FILES + 4:03d}.json" in remaining)
    # write triggers prune
    old2 = sc.CACHE_DIR / "ancient.json"
    old2.write_text("{}", encoding="utf-8")
    os.utime(old2, (old_time, old_time))
    sc._write_cache("fresh2", {"y": 2})
    check("write triggers prune", not old2.exists())
finally:
    sc.CACHE_DIR = _old_cache_dir2
    _tmp_cache2.cleanup()

print("== crypto news (Google News RSS) ==")
_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title>Bitcoin Price Today - CoinSite</title><source url="https://x">CoinSite</source><pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate><link>https://x/1</link></item>
<item><title>Bitcoin ETF sees fresh inflows - CoinDesk</title><source url="https://x">CoinDesk</source><pubDate>Mon, 21 Dec 2026 12:30:00 GMT</pubDate><link>https://x/2</link></item>
</channel></rss>"""
class _FakeResp:
    status_code = 200
    content = _RSS
    text = _RSS.decode("utf-8")
_orig_get2 = sc.requests.get
sc.requests.get = lambda *a, **kw: _FakeResp()
try:
    raw_news = sc._fetch_rss_news("bitcoin crypto", limit=5)
    check("rss parses items", len(raw_news) == 2 and raw_news[1]["title"] == "Bitcoin ETF sees fresh inflows" and raw_news[1]["publisher"] == "CoinDesk", raw_news)
    check("rss date iso", raw_news[1]["date"].startswith("2026-12-21"), raw_news[1]["date"])
    clean_news = sc._crypto_news("Bitcoin", "BTC")
    check("crypto news filters price pages", len(clean_news) == 1 and clean_news[0]["title"] == "Bitcoin ETF sees fresh inflows", clean_news)
finally:
    sc.requests.get = _orig_get2
check("build_crypto_asset keeps news", sc._build_crypto_asset("bitcoin", {"coin": {"name": "Bitcoin", "symbol": "btc", "market_data": {"current_price": {"usd": 100}}}, "chart": {"prices": []}, "news": [{"title": "Hello"}]})["news"] == [{"title": "Hello"}])

print("== adjusted stock history ==")
def _chart_json():
    return {"chart": {"result": [{
        "meta": {"regularMarketPrice": 101.0, "symbol": "TEST", "shortName": "Test", "currency": "USD", "fullExchangeName": "NasdaqGS"},
        "timestamp": [1766361600, 1766448000],
        "indicators": {
            "quote": [{"close": [100.0, 101.0], "volume": [1000, 2000]}],
            "adjclose": [{"adjclose": [90.0, 101.0]}],
        },
    }], "error": None}}
class _ChartResp:
    status_code = 200
    def json(self):
        return _chart_json()
_orig_get3 = sc.requests.get
sc.requests.get = lambda *a, **kw: _ChartResp()
try:
    payload = sc._stock_yahoo_chart("TEST")
    check("chart uses adjusted closes for history", payload["history"]["close"] == [90.0, 101.0], payload["history"])
    check("chart keeps raw price/prev close", payload["meta"]["price"] == 101.0 and payload["meta"]["prev_close"] == 100.0, payload["meta"])
finally:
    sc.requests.get = _orig_get3
# fake yfinance module
_fake_yf = types.ModuleType("yfinance")
class _FakeTicker:
    def __init__(self, ticker):
        self.ticker = ticker
        self.info = {"longName": "Fake Inc", "symbol": ticker, "currency": "USD", "exchange": "NMS", "currentPrice": 101.0, "previousClose": 100.0}
        self.news = []
    def history(self, **kw):
        idx = pd.to_datetime(["2026-12-18", "2026-12-21"])
        return pd.DataFrame({"Close": [100.0, 101.0], "Adj Close": [88.0, 101.0], "Volume": [1000, 2000]}, index=idx)
_fake_yf.Ticker = _FakeTicker
_old_yf = sys.modules.get("yfinance")
sys.modules["yfinance"] = _fake_yf
try:
    yp = sc._stock_yfinance("FAKE")
    check("yfinance uses Adj Close for history", yp["history"]["close"] == [88.0, 101.0], yp["history"])
    check("yfinance keeps raw price/prev close", yp["meta"]["price"] == 101.0 and yp["meta"]["prev_close"] == 100.0, yp["meta"])
finally:
    if _old_yf is None:
        sys.modules.pop("yfinance", None)
    else:
        sys.modules["yfinance"] = _old_yf

print("== data.json migration ==")
_orig_data_file = sc.DATA_FILE
with tempfile.TemporaryDirectory() as td:
    td_path = Path(td)
    sc.DATA_FILE = td_path / "data.json"
    legacy = {
        "watchlist": [{"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}, "junk", {"kind": "weird", "id": "X"}],
        "portfolio": [
            {"kind": "stock", "id": "AAPL", "qty": 2, "avg_cost": 150.0, "name": "Apple", "symbol": "AAPL"},
            {"kind": "crypto", "id": "bitcoin", "qty": "0.5", "avg_cost": 40000},
            {"kind": "stock", "id": "BAD", "qty": "nope", "avg_cost": 10},
            "garbage",
        ],
        "recent": [{"kind": "crypto", "id": "bitcoin", "name": "Bitcoin", "symbol": "BTC"}],
    }
    sc.DATA_FILE.write_text(json.dumps(legacy), encoding="utf-8")
    loaded = sc.load_data()
    check("legacy portfolio list migrated", isinstance(loaded["portfolio"], dict) and "stock:AAPL" in loaded["portfolio"] and "crypto:bitcoin" in loaded["portfolio"], loaded["portfolio"])
    check("legacy portfolio numbers converted", loaded["portfolio"]["crypto:bitcoin"]["qty"] == 0.5 and loaded["portfolio"]["crypto:bitcoin"]["avg_cost"] == 40000.0, loaded["portfolio"])
    check("malformed watchlist entries skipped", len(loaded["watchlist"]) == 1 and loaded["watchlist"][0]["id"] == "AAPL", loaded["watchlist"])
    check("backup written before reset", (td_path / "data.json.bak").exists() and json.loads((td_path / "data.json.bak").read_text(encoding="utf-8")) == legacy)
    # clean file -> no new backup
    (td_path / "data.json.bak").unlink()
    sc.DATA_FILE.write_text(json.dumps(loaded), encoding="utf-8")
    sc.load_data()
    check("clean data no backup", not (td_path / "data.json.bak").exists())
    # wrong portfolio type
    bad = {"watchlist": [], "portfolio": "oops", "recent": []}
    sc.DATA_FILE.write_text(json.dumps(bad), encoding="utf-8")
    loaded2 = sc.load_data()
    check("non-dict portfolio reset to empty", loaded2["portfolio"] == {} and (td_path / "data.json.bak").exists())
sc.DATA_FILE = _orig_data_file

print("== picker esc & watchlist/portfolio another ==")
_orig_pick_kind, _orig_pick_asset = sc.pick_kind, sc.pick_asset
_calls = {"kind": 0}
sc.pick_kind = lambda *a, **kw: (_calls.__setitem__("kind", _calls["kind"] + 1) or "stock")
sc.pick_asset = lambda *a, **kw: None
try:
    check("_pick_any_asset esc returns None", sc._pick_any_asset(con) is None)
    check("_pick_any_asset doesn't loop kind picker", _calls["kind"] == 1, _calls)
finally:
    sc.pick_kind, sc.pick_asset = _orig_pick_kind, _orig_pick_asset

_orig_data_file2 = sc.DATA_FILE
_orig_load_data, _orig_fetch_quotes, _orig_flow_lookup, _orig_run_pick = sc.load_data, sc.fetch_quotes, sc.flow_lookup, sc.run_pick_and_report
_orig_menu_cls = sc.Menu
with tempfile.TemporaryDirectory() as td:
    sc.DATA_FILE = Path(td) / "data.json"
    sc.save_data({"watchlist": [{"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}], "portfolio": {}, "recent": []})
    _flows: list[str] = []
    class _StubMenu2:
        responses: list = []
        def __init__(self, title, items, **kw):
            pass
        def run(self):
            return self.responses.pop(0) if self.responses else None
    sc.Menu = _StubMenu2
    sc.fetch_quotes = lambda specs: [{"ok": True, "price": 100.0, "change_pct": 0.01, "name": s.get("name")} for s in specs]
    sc.flow_lookup = lambda target, console: "another"
    sc.run_pick_and_report = lambda kind, console: _flows.append(kind)
    try:
        _StubMenu2.responses = ["stock:AAPL", None]
        sc.flow_watchlist(con)
        check("watchlist 'another' opens picker", _flows == ["stock"], _flows)
        _flows.clear()
        sc.save_data({"watchlist": [], "portfolio": {"stock:AAPL": {"qty": 1, "avg_cost": 100.0, "name": "Apple", "symbol": "AAPL"}}, "recent": []})
        _StubMenu2.responses = ["stock:AAPL", None]
        sc.flow_portfolio(con)
        check("portfolio 'another' opens picker", _flows == ["stock"], _flows)
    finally:
        sc.Menu = _orig_menu_cls
        sc.load_data, sc.fetch_quotes, sc.flow_lookup, sc.run_pick_and_report = _orig_load_data, _orig_fetch_quotes, _orig_flow_lookup, _orig_run_pick
sc.DATA_FILE = _orig_data_file2

print("== watchlist ticker validation ==")
_orig_cached_call = sc._cached_call
try:
    def _bad_cached(key, fetcher, ttl=600, force=False):
        raise sc.UnknownAsset("nope")
    sc._cached_call = _bad_cached
    try:
        sc._validate_stock_spec({"kind": "stock", "id": "ZZZZ", "name": "ZZZZ", "symbol": "ZZZZ"})
        check("validate unknown ticker raises", False, "no error")
    except sc.UnknownAsset:
        check("validate unknown ticker raises", True)
    sc._cached_call = lambda key, fetcher, ttl=600, force=False: ({"meta": {"name": "Zeta Corp", "symbol": "ZETA", "price": 10.0}}, None)
    vs = sc._validate_stock_spec({"kind": "stock", "id": "ZETA", "name": "ZETA", "symbol": "ZETA"})
    check("validate fills company name", vs["name"] == "Zeta Corp" and vs["symbol"] == "ZETA", vs)
finally:
    sc._cached_call = _orig_cached_call

print("== --json mode ==")
_orig_load_direct = sc._load_direct
_orig_benchmark_for = sc.benchmark_for
_orig_fetch_overview = sc.fetch_overview
_json_asset = make_asset(name="JSON Corp", symbol="JSON", chg=0.02)
_json_bench = pd.Series(np.linspace(100, 120, 260), index=_json_asset["history"].index)
sc._load_direct = lambda text, console: _json_asset
sc.benchmark_for = lambda asset: _json_bench
sc.fetch_overview = lambda force=False: (ov, None)
try:
    check("parser --json flag", sc.build_parser().parse_args(["--json", "AAPL"]).json is True)
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = sc.main(["--json", "JSON"])
    check("json asset exit 0", rc == 0, rc)
    check("json asset stdout no ansi", "\x1b[" not in out_buf.getvalue(), repr(out_buf.getvalue()[:100]))
    jd = json.loads(out_buf.getvalue())
    for key in ("name", "symbol", "kind", "price", "change_pct", "returns", "volatility", "max_drawdown", "rsi", "rsi_label", "summary", "fetched_at", "stale"):
        check(f"json asset has {key}", key in jd, list(jd.keys()))
    check("json asset values", jd["name"] == "JSON Corp" and jd["symbol"] == "JSON" and jd["kind"] == "stock" and set(jd["returns"]) == {"7d", "30d", "90d", "1y"}, jd)
    check("json asset returns numbers", jd["returns"]["1y"] is not None and jd["volatility"] is not None and jd["max_drawdown"] is not None, jd)

    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = sc.main(["--json", "--overview"])
    check("json overview exit 0", rc == 0, rc)
    jo = json.loads(out_buf.getvalue())
    check("json overview fields", "top10" in jo and "fng" in jo and jo.get("disclaimer") == sc.DISCLAIMER and "\x1b[" not in out_buf.getvalue(), list(jo.keys()))

    def _load_pair(text, console):
        return _json_asset if text == "A" else make_asset(name="Other Co", symbol="OTHR", chg=-0.01)
    sc._load_direct = _load_pair
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = sc.main(["--json", "--compare", "A", "B"])
    check("json compare exit 0", rc == 0, rc)
    jc = json.loads(out_buf.getvalue())
    check("json compare fields", jc["a"]["name"] == "JSON Corp" and jc["b"]["name"] == "Other Co" and "comparison" in jc and "correlation" in jc["comparison"] and "verdict" in jc["comparison"], list(jc.keys()))

    def _load_fail(text, console):
        raise sc.UnknownAsset("nope")
    sc._load_direct = _load_fail
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = sc.main(["--json", "NOPE"])
    check("json error exit non-zero", rc != 0, rc)
    check("json error goes to stderr", out_buf.getvalue() == "" and "Error:" in err_buf.getvalue(), (out_buf.getvalue(), err_buf.getvalue()))
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = sc.main(["--json"])
    check("json missing target exit 2", rc == 2 and "Error:" in err_buf.getvalue() and out_buf.getvalue() == "", (rc, err_buf.getvalue()))
finally:
    sc._load_direct = _orig_load_direct
    sc.benchmark_for = _orig_benchmark_for
    sc.fetch_overview = _orig_fetch_overview
    sc.OFFLINE = False

# ---------------------------------------------------------------------------
# Tests for 1.3.0 features (all offline / monkeypatched)
# ---------------------------------------------------------------------------
print("== 1.3.0 version & help ==")
check("version uses the current 1.3.x release", sc.VERSION.startswith("1.3."), sc.VERSION)
_help = sc.build_parser().format_help()
for _flag in ("--digest", "--portfolio", "--alert", "--export-watchlist", "--import-watchlist", "--export-portfolio", "--import-portfolio"):
    check(f"help lists {_flag}", _flag in _help)

print("== market status ==")
_ms_open = sc.market_status(datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc))   # Mon 10:00 EST
check("market open weekday", _ms_open["label"] == "open" and "closes 4:00 PM ET" in _ms_open["detail"], _ms_open)
check("market short label", _ms_open["short"] == "US market open", _ms_open)
_ms_pre = sc.market_status(datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc))    # Mon 08:00 EST
check("market pre-market", _ms_pre["label"] == "pre-market", _ms_pre)
_ms_after = sc.market_status(datetime(2026, 12, 21, 22, 0, tzinfo=timezone.utc))  # Mon 17:00 EST
check("market after-hours", _ms_after["label"] == "after-hours", _ms_after)
_ms_early = sc.market_status(datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc))    # Mon 03:00 EST
check("market closed early", _ms_early["label"] == "closed" and "opens today" in _ms_early["detail"], _ms_early)
_ms_sat = sc.market_status(datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc))
check("market closed weekend", _ms_sat["label"] == "closed" and "opens Monday" in _ms_sat["detail"], _ms_sat)
_ms_dst = sc.market_status(datetime(2026, 7, 15, 13, 30, tzinfo=timezone.utc))    # Wed 09:30 EDT
check("market DST open at 9:30 ET", _ms_dst["label"] == "open", _ms_dst)
_ms_dst_pre = sc.market_status(datetime(2026, 7, 15, 13, 0, tzinfo=timezone.utc))  # Wed 09:00 EDT
check("market DST pre-market at 9:00 ET", _ms_dst_pre["label"] == "pre-market", _ms_dst_pre)
_ms_win = sc.market_status(datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc))     # Thu 09:30 EST
check("market winter open at 9:30 ET", _ms_win["label"] == "open", _ms_win)
check("market et_time label", _ms_win["et_time"] == "09:30 ET", _ms_win)

_orig_menu_cls_main = sc.Menu
_main_captured = {}
class _StubMainMenu:
    def __init__(self, title, items, **kw):
        _main_captured["title"] = title
        _main_captured["items"] = items
        _main_captured["kw"] = kw
    def run(self):
        return None
sc.Menu = _StubMainMenu
try:
    sc.main_menu()
finally:
    sc.Menu = _orig_menu_cls_main
_base_vals = [i.value for i in _main_captured["items"]]
_exp_vals = [i.value for i in _main_captured["kw"].get("expanded_items", [])]
check("main menu title has version + market", f"StockCrypto {sc.VERSION}" in _main_captured["title"] and "US market" in _main_captured["title"], _main_captured["title"])
check("main menu has daily digest", "digest" in _base_vals, _base_vals)
check("main menu more has price alerts", "alerts" in _exp_vals, _exp_vals)

print("== _get_json retry/backoff ==")
_orig_get_retry, _orig_sleep = sc.requests.get, sc.time.sleep
class _RetryResp:
    def __init__(self, code, payload=None, headers=None):
        self.status_code = code
        self._payload = payload if payload is not None else {"ok": True}
        self.headers = headers or {}
        self.text = json.dumps(self._payload)
    def json(self):
        return self._payload
_sleeps = []
sc.time.sleep = lambda s: _sleeps.append(s)
try:
    calls = {"n": 0}
    def _flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] < 3:
            return _RetryResp(503)
        return _RetryResp(200, {"hello": "world"})
    sc.requests.get = _flaky
    check("retry 5xx eventually succeeds", sc._get_json("https://example.com") == {"hello": "world"} and calls["n"] == 3, calls)
    check("retry slept with backoff", len(_sleeps) == 2 and _sleeps[0] < _sleeps[1], _sleeps)
    _sleeps.clear()
    calls2 = {"n": 0}
    def _always_429(*a, **kw):
        calls2["n"] += 1
        return _RetryResp(429, headers={"Retry-After": "2"})
    sc.requests.get = _always_429
    try:
        sc._get_json("https://example.com")
        check("429 always raises RateLimited", False, "no error")
    except sc.RateLimited:
        check("429 always raises RateLimited", calls2["n"] == 3 and _sleeps[:1] == [2.0], (calls2, _sleeps))
    calls3 = {"n": 0}
    def _not_found(*a, **kw):
        calls3["n"] += 1
        return _RetryResp(404)
    sc.requests.get = _not_found
    try:
        sc._get_json("https://example.com")
        check("404 raises UnknownAsset", False, "no error")
    except sc.UnknownAsset:
        check("404 raises UnknownAsset no retry", calls3["n"] == 1, calls3)
    calls4 = {"n": 0}
    def _conn_err(*a, **kw):
        calls4["n"] += 1
        raise sc.requests.ConnectionError("boom")
    sc.requests.get = _conn_err
    try:
        sc._get_json("https://example.com")
        check("connection error raises NetworkError", False, "no error")
    except sc.NetworkError:
        check("connection error retries 3 times", calls4["n"] == 3, calls4)
    class _BigResp:
        status_code = 200
        headers = {}
        text = "x" * (sc.MAX_RESPONSE_BYTES + 1)
    def _big(*a, **kw):
        return _BigResp()
    sc.requests.get = _big
    try:
        sc._get_json("https://example.com")
        check("oversized response raises NetworkError", False, "no error")
    except sc.NetworkError:
        check("oversized response raises NetworkError", True)
finally:
    sc.requests.get = _orig_get_retry
    sc.time.sleep = _orig_sleep

print("== parallel fetch_quotes & fetch_assets_parallel ==")
_orig_stock_entry, _orig_crypto_quotes, _orig_load_asset = sc._stock_quote_entry, sc._crypto_quotes, sc.load_asset
_par_lock = threading.Lock()
_par_active = {"n": 0, "max": 0}
def _par_stock_entry(spec):
    with _par_lock:
        _par_active["n"] += 1
        _par_active["max"] = max(_par_active["max"], _par_active["n"])
    time.sleep(0.12)
    with _par_lock:
        _par_active["n"] -= 1
    if spec["id"] == "BAD":
        raise sc.NetworkError("nope")
    price = {"AAA": 10.0, "BBB": 20.0, "CCC": 30.0}.get(spec["id"], 1.0)
    return {"spec": spec, "ok": True, "price": price, "change_pct": 0.01, "name": spec.get("name") or spec["id"]}
def _par_crypto(ids):
    with _par_lock:
        _par_active["n"] += 1
        _par_active["max"] = max(_par_active["max"], _par_active["n"])
    time.sleep(0.12)
    with _par_lock:
        _par_active["n"] -= 1
    return {"bitcoin": {"price": 50000.0, "change_pct": 0.02, "name": "Bitcoin"}}
try:
    sc._stock_quote_entry = _par_stock_entry
    sc._crypto_quotes = _par_crypto
    _specs_par = [
        {"kind": "stock", "id": "AAA", "name": "Alpha", "symbol": "AAA"},
        {"kind": "crypto", "id": "bitcoin", "name": "Bitcoin", "symbol": "BTC"},
        {"kind": "stock", "id": "BBB", "name": "Beta", "symbol": "BBB"},
        {"kind": "stock", "id": "CCC", "name": "Gamma", "symbol": "CCC"},
    ]
    _t0 = time.time()
    _qres = sc.fetch_quotes(_specs_par)
    _elapsed = time.time() - _t0
    check("fetch_quotes keeps order + crypto", [q["spec"]["id"] for q in _qres] == ["AAA", "bitcoin", "BBB", "CCC"] and _qres[1]["ok"] and _qres[1]["price"] == 50000.0, _qres)
    check("fetch_quotes runs in parallel", _par_active["max"] >= 2 and _elapsed < 0.5, (_par_active, _elapsed))
    _specs_par2 = _specs_par + [{"kind": "stock", "id": "BAD", "name": "Bad", "symbol": "BAD"}]
    _qres2 = sc.fetch_quotes(_specs_par2)
    check("fetch_quotes isolates failures", [q["ok"] for q in _qres2] == [True, True, True, True, False] and _qres2[4]["price"] is None, _qres2)
    check("fetch_quotes empty", sc.fetch_quotes([]) == [])

    _load_calls = []
    def _par_load(spec, force=False):
        _load_calls.append(spec["id"])
        time.sleep(0.05)
        if spec["id"] == "BAD":
            raise sc.UnknownAsset("bad")
        return {"id": spec["id"], "spec": spec}
    sc.load_asset = _par_load
    _loaded = sc.fetch_assets_parallel([{"kind": "stock", "id": "X"}, {"kind": "stock", "id": "Y"}])
    check("fetch_assets_parallel preserves order", [a["id"] for a in _loaded] == ["X", "Y"] and sorted(_load_calls) == ["X", "Y"], _loaded)
    try:
        sc.fetch_assets_parallel([{"kind": "stock", "id": "X"}, {"kind": "stock", "id": "BAD"}, {"kind": "stock", "id": "Y"}])
        check("fetch_assets_parallel raises first error", False, "no error")
    except sc.UnknownAsset:
        check("fetch_assets_parallel raises first error", True)
    check("fetch_assets_parallel empty", sc.fetch_assets_parallel([]) == [])
finally:
    sc._stock_quote_entry, sc._crypto_quotes, sc.load_asset = _orig_stock_entry, _orig_crypto_quotes, _orig_load_asset

print("== YTD return & compare ==")
_idx_ytd = pd.to_datetime(["2025-12-30", "2025-12-31", "2026-01-02", "2026-06-01", "2026-12-21"])
_ser_ytd = pd.Series([90.0, 95.0, 100.0, 110.0, 125.0], index=_idx_ytd)
check("ytd_return from first trading day", abs(sc.ytd_return(_ser_ytd) - 0.25) < 1e-9, sc.ytd_return(_ser_ytd))
check("ytd_return explicit year", abs(sc.ytd_return(_ser_ytd, 2025) - (95.0 / 90.0 - 1.0)) < 1e-9)
check("ytd_return single point None", sc.ytd_return(pd.Series([100.0], index=pd.to_datetime(["2026-12-21"]))) is None)
check("ytd_return non-datetime None", sc.ytd_return(pd.Series([1.0, 2.0, 3.0])) is None)
_ytd_a = make_asset(name="Alpha", symbol="ALP", prices=[float(x) for x in np.linspace(100, 150, 260)])
_ytd_b = make_asset(name="Beta", symbol="BET", prices=[float(x) for x in np.linspace(100, 120, 260)])
_ytd_res = sc.compare_assets(_ytd_a, _ytd_b)
check("compare returns has ytd", "ytd" in _ytd_res["returns"] and _ytd_res["returns"]["ytd"][0] is not None, _ytd_res["returns"].keys())
buf_ytd = io.StringIO()
con_ytd = Console(file=buf_ytd, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.render_compare(_ytd_a, _ytd_b, _ytd_res, con_ytd)
check("compare render shows Year to date", "Year to date" in buf_ytd.getvalue())

print("== currency conversion ==")
_orig_cached_call_fx, _orig_chart_fx = sc._cached_call, sc._stock_yahoo_chart
def _fake_chart_fx(ticker):
    _rates = {"EURUSD=X": 1.25, "GBPUSD=X": 1.25, "JPYUSD=X": 0.0067}
    if ticker in _rates:
        return {"meta": {"price": _rates[ticker], "symbol": ticker}}
    raise sc.UnknownAsset(ticker)
def _fake_cached_call_fx(key, fetcher, ttl=600, force=False):
    if key.startswith("fx_"):
        return fetcher(), None
    return _orig_cached_call_fx(key, fetcher, ttl=ttl, force=force)
try:
    sc._cached_call = _fake_cached_call_fx
    sc._stock_yahoo_chart = _fake_chart_fx
    check("USD passes through", sc.convert_to_usd(100.0, "USD") == 100.0)
    check("EUR converts to USD", abs(sc.convert_to_usd(100.0, "EUR") - 125.0) < 1e-9)
    check("GBp pence converts", abs(sc.convert_to_usd(100.0, "GBp") - 1.25) < 1e-9, sc.convert_to_usd(100.0, "GBp"))
    check("JPY converts", abs(sc.convert_to_usd(10000.0, "JPY") - 67.0) < 1e-6)
    check("unknown currency None", sc.convert_to_usd(100.0, "XYZ") is None and sc.convert_to_usd(100.0, "EURO") is None)
    check("convert None amount None", sc.convert_to_usd(None, "EUR") is None)
    _eur_asset = make_asset(name="Euro Corp", symbol="EURC")
    _eur_asset["currency"] = "EUR"
    _orig_df_fx = sc.DATA_FILE
    with tempfile.TemporaryDirectory() as _td_fx:
        sc.DATA_FILE = Path(_td_fx) / "data.json"
        try:
            buf_fx = io.StringIO()
            con_fx = Console(file=buf_fx, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
            sc.render_report(_eur_asset, sc.analyze(_eur_asset, None), con_fx, show_chart=False)
            check("report shows USD equivalent", "≈ $" in buf_fx.getvalue() and "USD" in buf_fx.getvalue(), buf_fx.getvalue()[:400])
        finally:
            sc.DATA_FILE = _orig_df_fx
    _tmp_cache_fx = tempfile.TemporaryDirectory()
    _old_cache_fx = sc.CACHE_DIR
    sc.CACHE_DIR = Path(_tmp_cache_fx.name)
    try:
        sc._write_cache("fx_EURUSD", {"meta": {"price": 1.1}})
        sc.OFFLINE = True
        _orig_get_fx = sc.requests.get
        sc.requests.get = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("network in offline fx"))
        try:
            check("offline FX uses cached rate", abs(sc.convert_to_usd(10.0, "EUR") - 11.0) < 1e-9, sc.convert_to_usd(10.0, "EUR"))
            check("offline FX missing rate None", sc.convert_to_usd(10.0, "CAD") is None)
        finally:
            sc.requests.get = _orig_get_fx
    finally:
        sc.OFFLINE = False
        sc.CACHE_DIR = _old_cache_fx
        _tmp_cache_fx.cleanup()
finally:
    sc._cached_call, sc._stock_yahoo_chart = _orig_cached_call_fx, _orig_chart_fx

# ---- alerts / digest / history / CSV all share a temp data file ----
_orig_data_file_new = sc.DATA_FILE
_td_new = tempfile.TemporaryDirectory()
_td_new_path = Path(_td_new.name)
sc.DATA_FILE = _td_new_path / "data.json"
try:
    print("== price alerts (core) ==")
    check("describe above", sc.describe_alert({"name": "Apple", "symbol": "AAPL", "direction": "above", "threshold": 200.0}) == "Apple (AAPL) above $200.00")
    check("describe below", sc.describe_alert({"name": "Bitcoin", "symbol": "BTC", "direction": "below", "threshold": 60000.0}) == "Bitcoin (BTC) below $60,000.00")
    check("describe up", sc.describe_alert({"name": "Apple", "symbol": "AAPL", "direction": "up", "threshold": 5.0}) == "Apple (AAPL) up 5% today")
    check("describe down", sc.describe_alert({"name": "Solana", "symbol": "SOL", "direction": "down", "threshold": 3.0}) == "Solana (SOL) down 3% today")
    _a_above = {"kind": "stock", "id": "AAPL", "direction": "above", "threshold": 200.0}
    _a_below = {"kind": "stock", "id": "AAPL", "direction": "below", "threshold": 150.0}
    _a_up = {"kind": "stock", "id": "AAPL", "direction": "up", "threshold": 5.0}
    _a_down = {"kind": "stock", "id": "AAPL", "direction": "down", "threshold": 3.0}
    check("evaluate above", sc.evaluate_alert(_a_above, 200.0, 0.0) and not sc.evaluate_alert(_a_above, 199.99, 0.0) and not sc.evaluate_alert(_a_above, None, 0.0))
    check("evaluate below", sc.evaluate_alert(_a_below, 150.0, 0.0) and not sc.evaluate_alert(_a_below, 150.01, 0.0))
    check("evaluate up %", sc.evaluate_alert(_a_up, 100.0, 0.05) and not sc.evaluate_alert(_a_up, 100.0, 0.049))
    check("evaluate down %", sc.evaluate_alert(_a_down, 100.0, -0.03) and not sc.evaluate_alert(_a_down, 100.0, 0.03))
    check("triggered alert never refires", not sc.evaluate_alert({**_a_above, "triggered_at": "2026-12-21 10:00"}, 300.0, 0.0))

    _after_items = []
    class _StubMenuSave:
        def __init__(self, title, items, **kw):
            _after_items.extend(items)
        def run(self):
            return None
    _orig_menu_save = sc.Menu
    sc.Menu = _StubMenuSave
    try:
        _after_asset = make_asset(name="Apple", symbol="AAPL")
        sc.flow_after_report(_after_asset, sc.analyze(_after_asset, None), con)
    finally:
        sc.Menu = _orig_menu_save
    check("after-report menu has price alert", any(getattr(i, "value", None) == "alert" for i in _after_items), [getattr(i, "value", None) for i in _after_items])

    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    try:
        sc.add_alert({"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}, "sideways", 10)
        check("add_alert rejects bad direction", False, "no error")
    except ValueError:
        check("add_alert rejects bad direction", True)
    try:
        sc.add_alert({"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}, "above", -5)
        check("add_alert rejects negative threshold", False, "no error")
    except ValueError:
        check("add_alert rejects negative threshold", True)
    _al1 = sc.add_alert({"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}, "above", 200.0)
    _al2 = sc.add_alert({"kind": "crypto", "id": "bitcoin", "name": "Bitcoin", "symbol": "BTC"}, "down", 4.0)
    _al3 = sc.add_alert({"kind": "crypto", "id": "ethereum", "name": "Ethereum", "symbol": "ETH"}, "up", 5.0)
    check("alerts saved", len(sc.load_data()["alerts"]) == 3 and _al1["direction"] == "above" and _al2["threshold"] == 4.0)
    _qmap_al = {
        "stock:AAPL": {"spec": {"kind": "stock", "id": "AAPL"}, "ok": True, "price": 205.0, "change_pct": 0.01},
        "crypto:bitcoin": {"spec": {"kind": "crypto", "id": "bitcoin"}, "ok": True, "price": 50000.0, "change_pct": -0.05},
        "crypto:ethereum": {"spec": {"kind": "crypto", "id": "ethereum"}, "ok": True, "price": 3000.0, "change_pct": 0.01},
    }
    _trig1 = sc.check_alerts(_qmap_al)
    check("check_alerts triggers matching", sorted(a["id"] for a in _trig1) == ["AAPL", "bitcoin"], _trig1)
    _saved_al = sc.load_data()["alerts"]
    check("triggered alerts persisted", all(a.get("triggered_at") for a in _saved_al if a["id"] in ("AAPL", "bitcoin")) and not _saved_al[2].get("triggered_at"), _saved_al)
    check("check_alerts second pass no repeats", sc.check_alerts(_qmap_al) == [])
    _removed_al = sc.remove_alert(3)
    check("remove_alert removes by number", _removed_al is not None and _removed_al["id"] == "ethereum" and len(sc.load_data()["alerts"]) == 2)
    check("remove_alert out of range None", sc.remove_alert(99) is None and sc.remove_alert(0) is None)

    print("== alerts data cleaning ==")
    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [], "portfolio": {}, "recent": [],
        "alerts": [
            "junk",
            {"kind": "stock", "id": "AAPL", "direction": "above", "threshold": 200},
            {"kind": "stock", "id": "AAPL", "direction": "above", "threshold": 200},
            {"kind": "stock", "id": "AAPL", "direction": "sideways", "threshold": 200},
            {"kind": "stock", "id": "AAPL", "direction": "below", "threshold": "nope"},
        ],
        "portfolio_history": {"2026-12-20": {"value": 1000, "cost": 900}, "bad-day": {"value": 1}, "2026-12-19": {"value": "x"}},
    }), encoding="utf-8")
    _clean = sc.load_data()
    check("malformed alerts cleaned + deduped", len(_clean["alerts"]) == 1 and _clean["alerts"][0]["threshold"] == 200.0, _clean["alerts"])
    check("malformed history cleaned", list(_clean["portfolio_history"]) == ["2026-12-20"], _clean["portfolio_history"])
    check("alerts/history cleanup backs up", (_td_new_path / "data.json.bak").exists())
    (_td_new_path / "data.json.bak").unlink()

    print("== alerts CLI ==")
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "AAPL", "above", "200"])
    check("cli --alert add stock", _rc == 0 and "Alert saved: Apple (AAPL) above $200.00" in _buf_o.getvalue() and sc.DISCLAIMER in _buf_o.getvalue(), (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "bitcoin", "down", "4%"])
    check("cli --alert add crypto percent", _rc == 0 and "Bitcoin (BTC) down 4% today" in _buf_o.getvalue() and len(sc.load_data()["alerts"]) == 2, (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "AAPL", "sideways", "10"])
    check("cli --alert bad direction exit 2", _rc == 2, _rc)
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "AAPL", "above", "abc"])
    check("cli --alert bad number exit 2", _rc == 2, _rc)
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "list"])
    check("cli --alert list", _rc == 0 and "Apple (AAPL) above $200.00" in _buf_o.getvalue() and "watching" in _buf_o.getvalue() and sc.DISCLAIMER in _buf_o.getvalue(), (_rc, _buf_o.getvalue()))

    _orig_fetch_quotes_al = sc.fetch_quotes
    def _fake_quotes_al(specs):
        out = []
        for s in specs:
            if s["kind"] == "stock":
                out.append({"spec": s, "ok": True, "price": 210.0, "change_pct": 0.01, "name": "Apple"})
            else:
                out.append({"spec": s, "ok": True, "price": 50000.0, "change_pct": -0.02, "name": "Bitcoin"})
        return out
    sc.fetch_quotes = _fake_quotes_al
    try:
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--alert", "check"])
        _txt_check = _buf_o.getvalue()
        check("cli --alert check triggers", _rc == 0 and "PRICE ALERT" in _txt_check and "TRIGGERED" in _txt_check and sc.DISCLAIMER in _txt_check, (_rc, _txt_check[:400]))
        check("cli --alert check persisted trigger", sc.load_data()["alerts"][0].get("triggered_at") is not None)
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--json", "--alert", "list"])
        _j_al = json.loads(_buf_o.getvalue())
        check("json alert list", _rc == 0 and len(_j_al["alerts"]) == 2 and _j_al["disclaimer"] == sc.DISCLAIMER, _j_al)
    finally:
        sc.fetch_quotes = _orig_fetch_quotes_al
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "remove", "2"])
    check("cli --alert remove", _rc == 0 and len(sc.load_data()["alerts"]) == 1 and "Removed alert" in _buf_o.getvalue(), (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--alert", "remove", "9"])
    check("cli --alert remove missing exit 1", _rc == 1, _rc)

    print("== portfolio history ==")
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    check("snapshot rejects zero", sc.record_portfolio_snapshot(0, 0) is False and sc.record_portfolio_snapshot(None, 0) is False)
    sc.record_portfolio_snapshot(1000.0, 900.0, date(2026, 12, 19))
    sc.record_portfolio_snapshot(1100.0, 900.0, date(2026, 12, 20))
    sc.record_portfolio_snapshot(1050.0, 900.0, date(2026, 12, 21))
    _hist_saved = sc.load_data()["portfolio_history"]
    _hstats = sc.portfolio_history_stats(_hist_saved)
    check("history stats days/first/last", _hstats["days"] == 3 and _hstats["first_value"] == 1000.0 and _hstats["last_value"] == 1050.0, _hstats)
    check("history stats change", abs(_hstats["change"] - 50.0) < 1e-9 and abs(_hstats["change_pct"] - 0.05) < 1e-9 and _hstats["points"] == [1000.0, 1100.0, 1050.0], _hstats)
    check("history stats empty", sc.portfolio_history_stats({})["days"] == 0 and sc.portfolio_history_stats(None)["change"] is None)
    _pm_hist = sc.portfolio_math([{"qty": 10, "avg_cost": 100.0, "price": 105.0, "change_pct": 0.01}])
    _buf_ph = io.StringIO()
    _con_ph = Console(file=_buf_ph, width=110, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
    sc.render_portfolio(_pm_hist, _con_ph, history=_hist_saved)
    _txt_ph = _buf_ph.getvalue()
    check("portfolio render shows value history", "Value history" in _txt_ph and "3 days" in _txt_ph and sc.DISCLAIMER in _txt_ph, _txt_ph[-400:])
    _buf_ph2 = io.StringIO()
    _con_ph2 = Console(file=_buf_ph2, width=110, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
    sc.render_portfolio(_pm_hist, _con_ph2)
    check("portfolio render single day hides history", "Value history" not in _buf_ph2.getvalue() and sc.DISCLAIMER in _buf_ph2.getvalue())
    # prune to 366 days
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    _start_day = date(2025, 1, 1)
    for _i in range(370):
        sc.record_portfolio_snapshot(100.0 + _i, 100.0, _start_day + timedelta(days=_i))
    _hist_pruned = sc.load_data()["portfolio_history"]
    check("history pruned to 366 days", len(_hist_pruned) == sc.PORTFOLIO_HISTORY_DAYS and "2025-01-01" not in _hist_pruned and "2026-01-05" in _hist_pruned, (len(_hist_pruned), min(_hist_pruned), max(_hist_pruned)))

    print("== digest ==")
    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [{"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}],
        "portfolio": {
            "stock:AAPL": {"qty": 2, "avg_cost": 100.0, "name": "Apple", "symbol": "AAPL"},
            "crypto:bitcoin": {"qty": 0.1, "avg_cost": 40000.0, "name": "Bitcoin", "symbol": "BTC"},
        },
        "recent": [],
        "alerts": [{"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL", "direction": "above", "threshold": 150.0, "created_at": "2026-12-20 10:00"}],
    }), encoding="utf-8")
    _orig_fetch_quotes_dg = sc.fetch_quotes
    _dg_specs_seen = []
    def _fake_quotes_dg(specs):
        _dg_specs_seen.extend(spec_key for spec_key in (sc.spec_key(s) for s in specs))
        out = []
        for s in specs:
            if s["kind"] == "stock" and s["id"] == "AAPL":
                out.append({"spec": s, "ok": True, "price": 160.0, "change_pct": 0.02, "name": "Apple"})
            elif s["kind"] == "crypto" and s["id"] == "bitcoin":
                out.append({"spec": s, "ok": True, "price": 50000.0, "change_pct": 0.03, "name": "Bitcoin"})
            else:
                out.append({"spec": s, "ok": False, "price": None, "change_pct": None, "name": s.get("name")})
        return out
    sc.fetch_quotes = _fake_quotes_dg
    try:
        _dig = sc.build_digest()
        check("digest dedupes specs", sorted(_dg_specs_seen) == ["crypto:bitcoin", "stock:AAPL"], _dg_specs_seen)
        check("digest watchlist row", len(_dig["watchlist"]) == 1 and _dig["watchlist"][0]["price"] == 160.0 and _dig["watchlist"][0]["change_pct"] == 0.02, _dig["watchlist"])
        check("digest portfolio totals", abs(_dig["portfolio"]["total_value"] - 5320.0) < 1e-6 and abs(_dig["portfolio"]["total_cost"] - 4200.0) < 1e-6, _dig["portfolio"]["total_value"])
        check("digest triggered alert", len(_dig["alerts_triggered"]) == 1 and _dig["alerts_triggered"][0]["id"] == "AAPL" and _dig["alerts_active"] == [] and len(_dig["alerts_done"]) == 1, (_dig["alerts_triggered"], _dig.get("alerts_done")))
        check("digest top gainer", _dig["top_gainer"] is not None and _dig["top_gainer"]["symbol"] == "BTC" and _dig["top_loser"] is None, (_dig["top_gainer"], _dig["top_loser"]))
        check("digest records snapshot", _dig["history"].get(date.today().isoformat(), {}).get("value") == 5320.0, _dig["history"])
        _buf_dg = io.StringIO()
        _con_dg = Console(file=_buf_dg, width=110, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
        sc.render_digest(_dig, _con_dg)
        _txt_dg = _buf_dg.getvalue()
        for _h in ("Daily digest", "WATCHLIST", "PAPER PORTFOLIO", "ALERTS", "WHAT MOVED TODAY", "PRICE ALERT", "Biggest gainer", sc.DISCLAIMER):
            check(f"digest render has {_h}", _h in _txt_dg)
        _dig2 = sc.build_digest(record=False)
        check("digest second run no repeat alert", _dig2["alerts_triggered"] == [] and _dig2["alerts_active"] == [] and len(_dig2["alerts_done"]) == 1, _dig2["alerts_triggered"])
        _buf_dg2 = io.StringIO()
        _con_dg2 = Console(file=_buf_dg2, width=110, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
        sc.render_digest(_dig2, _con_dg2)
        check("digest shows previously triggered alert", "✓" in _buf_dg2.getvalue() and "triggered" in _buf_dg2.getvalue() and "No active price alerts" not in _buf_dg2.getvalue())

        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--digest"])
        check("cli --digest", _rc == 0 and "Daily digest" in _buf_o.getvalue() and "WATCHLIST" in _buf_o.getvalue() and sc.DISCLAIMER in _buf_o.getvalue(), (_rc, _buf_o.getvalue()[:300]))
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--json", "--digest"])
        _j_dg = json.loads(_buf_o.getvalue())
        check("json digest", _rc == 0 and "watchlist" in _j_dg and "portfolio" in _j_dg and "alerts_active" in _j_dg and _j_dg["disclaimer"] == sc.DISCLAIMER and "\x1b[" not in _buf_o.getvalue(), list(_j_dg.keys()))
    finally:
        sc.fetch_quotes = _orig_fetch_quotes_dg

    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    sc.fetch_quotes = lambda specs: []
    try:
        _empty_dig = sc.build_digest(record=False)
        _buf_ed = io.StringIO()
        _con_ed = Console(file=_buf_ed, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
        sc.render_digest(_empty_dig, _con_ed)
        _txt_ed = _buf_ed.getvalue()
        check("empty digest friendly", "Nothing on your watchlist yet" in _txt_ed and "No pretend holdings yet" in _txt_ed and "No active price alerts" in _txt_ed and sc.DISCLAIMER in _txt_ed, _txt_ed[:500])
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--portfolio"])
        check("cli --portfolio empty", _rc == 0 and "empty" in _buf_o.getvalue().lower() and sc.DISCLAIMER in _buf_o.getvalue(), (_rc, _buf_o.getvalue()))
    finally:
        sc.fetch_quotes = _orig_fetch_quotes_dg

    print("== compute_portfolio + --portfolio ==")
    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [],
        "portfolio": {"stock:AAPL": {"qty": 2, "avg_cost": 100.0, "name": "Apple", "symbol": "AAPL"}},
        "recent": [],
    }), encoding="utf-8")
    sc.fetch_quotes = lambda specs: [{"spec": s, "ok": True, "price": 150.0, "change_pct": 0.01, "name": "Apple"} for s in specs]
    try:
        _pm_c, _hist_c, _qmap_c = sc.compute_portfolio()
        check("compute_portfolio totals", abs(_pm_c["total_value"] - 300.0) < 1e-9 and "stock:AAPL" in _qmap_c, _pm_c["total_value"])
        check("compute_portfolio records history", _hist_c.get(date.today().isoformat(), {}).get("value") == 300.0, _hist_c)
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--portfolio"])
        check("cli --portfolio renders", _rc == 0 and "Paper portfolio" in _buf_o.getvalue() and "$300.00" in _buf_o.getvalue() and sc.DISCLAIMER in _buf_o.getvalue(), (_rc, _buf_o.getvalue()[:400]))
        _buf_o, _buf_e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
            _rc = sc.main(["--json", "--portfolio"])
        _j_pf = json.loads(_buf_o.getvalue())
        check("json portfolio", _rc == 0 and _j_pf["total_value"] == 300.0 and len(_j_pf["rows"]) == 1 and _j_pf["disclaimer"] == sc.DISCLAIMER, _j_pf)
    finally:
        sc.fetch_quotes = _orig_fetch_quotes_dg

    print("== CSV import / export ==")
    _csv_dir = _td_new_path / "csv"
    _csv_dir.mkdir(exist_ok=True)
    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [
            {"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"},
            {"kind": "crypto", "id": "bitcoin", "name": "Bitcoin", "symbol": "BTC"},
        ],
        "portfolio": {
            "stock:AAPL": {"qty": 2.0, "avg_cost": 150.0, "name": "Apple", "symbol": "AAPL"},
            "crypto:bitcoin": {"qty": 0.5, "avg_cost": 40000.0, "name": "Bitcoin", "symbol": "BTC"},
        },
        "recent": [],
    }), encoding="utf-8")
    _wl_csv = _csv_dir / "watchlist.csv"
    _out_wl, _cnt_wl = sc.export_watchlist_csv(_wl_csv)
    _wl_txt = _wl_csv.read_text(encoding="utf-8").splitlines()
    check("watchlist export file + count", _out_wl == _wl_csv and _cnt_wl == 2 and _wl_txt[0] == "kind,id,name,symbol" and any("bitcoin" in ln for ln in _wl_txt), _wl_txt)
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    _added_wl, _skipped_wl = sc.import_watchlist_csv(_wl_csv)
    check("watchlist import adds", _added_wl == 2 and _skipped_wl == 0 and len(sc.load_data()["watchlist"]) == 2, (_added_wl, _skipped_wl))
    _added_wl2, _skipped_wl2 = sc.import_watchlist_csv(_wl_csv)
    check("watchlist import skips duplicates", _added_wl2 == 0 and _skipped_wl2 == 2, (_added_wl2, _skipped_wl2))
    _bad_wl_csv = _csv_dir / "bad_wl.csv"
    _bad_wl_csv.write_text("name,price\nApple,100\n", encoding="utf-8")
    try:
        sc.import_watchlist_csv(_bad_wl_csv)
        check("watchlist import rejects missing columns", False, "no error")
    except ValueError:
        check("watchlist import rejects missing columns", True)
    _partial_wl_csv = _csv_dir / "partial_wl.csv"
    _partial_wl_csv.write_text("kind,id,name,symbol\nstock,MSFT,Microsoft,MSFT\nweird,X,Bad,X\ncrypto,ethereum,,ETH\n", encoding="utf-8")
    _added_p, _skipped_p = sc.import_watchlist_csv(_partial_wl_csv)
    check("watchlist import skips malformed rows", _added_p == 2 and _skipped_p == 1 and len(sc.load_data()["watchlist"]) == 4, (_added_p, _skipped_p))

    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [],
        "portfolio": {
            "stock:AAPL": {"qty": 2.0, "avg_cost": 150.0, "name": "Apple", "symbol": "AAPL"},
            "crypto:bitcoin": {"qty": 0.5, "avg_cost": 40000.0, "name": "Bitcoin", "symbol": "BTC"},
        },
        "recent": [],
    }), encoding="utf-8")
    _pf_csv = _csv_dir / "portfolio.csv"
    _out_pf, _cnt_pf = sc.export_portfolio_csv(_pf_csv)
    _pf_txt = _pf_csv.read_text(encoding="utf-8").splitlines()
    check("portfolio export file + count", _out_pf == _pf_csv and _cnt_pf == 2 and _pf_txt[0] == "kind,id,name,symbol,qty,avg_cost", _pf_txt)
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    _a_pf, _u_pf, _s_pf = sc.import_portfolio_csv(_pf_csv)
    _pf_loaded = sc.load_data()["portfolio"]
    check("portfolio import adds", (_a_pf, _u_pf, _s_pf) == (2, 0, 0) and _pf_loaded["stock:AAPL"]["qty"] == 2.0 and _pf_loaded["crypto:bitcoin"]["avg_cost"] == 40000.0, _pf_loaded)
    _pf_csv2 = _csv_dir / "portfolio2.csv"
    _pf_csv2.write_text("kind,id,name,symbol,qty,avg_cost\nstock,AAPL,Apple,AAPL,3,160\nstock,BAD,Bad,BAD,-1,10\ncrypto,bitcoin,Bitcoin,BTC,0.25,50000\n", encoding="utf-8")
    _a2, _u2, _s2 = sc.import_portfolio_csv(_pf_csv2)
    _pf_loaded2 = sc.load_data()["portfolio"]
    check("portfolio import updates + skips", (_a2, _u2, _s2) == (0, 2, 1) and _pf_loaded2["stock:AAPL"]["qty"] == 3.0 and _pf_loaded2["crypto:bitcoin"]["qty"] == 0.25, (_a2, _u2, _s2, _pf_loaded2))
    try:
        sc.import_portfolio_csv(_bad_wl_csv)
        check("portfolio import rejects missing columns", False, "no error")
    except ValueError:
        check("portfolio import rejects missing columns", True)
    try:
        sc.import_watchlist_csv(_csv_dir / "missing.csv")
        check("import missing file raises", False, "no error")
    except FileNotFoundError:
        check("import missing file raises", True)

    # CLI CSV round trip
    sc.DATA_FILE.write_text(json.dumps({
        "watchlist": [{"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"}],
        "portfolio": {"stock:AAPL": {"qty": 1.0, "avg_cost": 100.0, "name": "Apple", "symbol": "AAPL"}},
        "recent": [],
    }), encoding="utf-8")
    _cli_wl_csv, _cli_pf_csv = _csv_dir / "cli_wl.csv", _csv_dir / "cli_pf.csv"
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--export-watchlist", str(_cli_wl_csv)])
    check("cli --export-watchlist", _rc == 0 and "Exported 1 watchlist" in _buf_o.getvalue() and _cli_wl_csv.exists(), (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--export-portfolio", str(_cli_pf_csv)])
    check("cli --export-portfolio", _rc == 0 and "Exported 1 holding" in _buf_o.getvalue() and _cli_pf_csv.exists(), (_rc, _buf_o.getvalue()))
    sc.DATA_FILE.write_text(json.dumps({"watchlist": [], "portfolio": {}, "recent": []}), encoding="utf-8")
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--import-watchlist", str(_cli_wl_csv)])
    check("cli --import-watchlist", _rc == 0 and "Imported 1 watchlist" in _buf_o.getvalue() and len(sc.load_data()["watchlist"]) == 1, (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--import-portfolio", str(_cli_pf_csv)])
    check("cli --import-portfolio", _rc == 0 and "1 added" in _buf_o.getvalue() and "stock:AAPL" in sc.load_data()["portfolio"], (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--import-watchlist", str(_csv_dir / "missing.csv")])
    check("cli import missing exit 1", _rc == 1 and "Couldn't import" in _buf_o.getvalue(), (_rc, _buf_o.getvalue()))
    _buf_o, _buf_e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(_buf_o), contextlib.redirect_stderr(_buf_e):
        _rc = sc.main(["--json", "--export-watchlist", str(_csv_dir / "cli_wl.json.csv")])
    _j_csv = json.loads(_buf_o.getvalue())
    check("json export watchlist", _rc == 0 and _j_csv["exported"] == 1 and _j_csv["disclaimer"] == sc.DISCLAIMER, _j_csv)
finally:
    sc.DATA_FILE = _orig_data_file_new
    _td_new.cleanup()

print("== clean startup screen ==")
class _FakeCleanScreenTTY(io.StringIO):
    def isatty(self):
        return True

_clean_out = _FakeCleanScreenTTY()
_clean_console = sc.Console(file=_clean_out, force_terminal=False)
# Simulate a Windows console handle that cannot be cleared (e.g. redirected CI).
_orig_win_clear = sc._clear_windows_console_buffer
sc._clear_windows_console_buffer = lambda: False
try:
    sc._clear_startup_screen(_clean_console)
finally:
    sc._clear_windows_console_buffer = _orig_win_clear
check(
    "startup uses ANSI fallback when native console clearing is unavailable",
    _clean_out.getvalue() == "\x1b[3J\x1b[2J\x1b[H",
    repr(_clean_out.getvalue()),
)

# A successful Win32 buffer clear must still clear the terminal host's own
# scrollback (e.g. Windows Terminal), which is separate from the Win32 buffer.
_clean_out_native = _FakeCleanScreenTTY()
_clean_console_native = sc.Console(file=_clean_out_native, force_terminal=False)
_orig_os_name = sc.os.name
_orig_win_clear = sc._clear_windows_console_buffer
sc.os.name = "nt"
sc._clear_windows_console_buffer = lambda: True
try:
    sc._clear_startup_screen(_clean_console_native)
finally:
    sc._clear_windows_console_buffer = _orig_win_clear
    sc.os.name = _orig_os_name
check(
    "startup clears terminal-host scrollback after successful native clearing",
    _clean_out_native.getvalue() == "\x1b[3J\x1b[2J\x1b[H",
    repr(_clean_out_native.getvalue()),
)

print("== crypto quote range validation ==")
_bad_range_data = {
    "coin": {"name": "Range Test", "symbol": "RNG", "market_data": {
        "current_price": {"usd": 105.0},
        "high_24h": {"usd": 100.0},
        "low_24h": {"usd": 110.0},
        "market_cap": {"usd": 1000000.0},
    }},
    "chart": {"prices": [], "total_volumes": []},
    "news": [],
}
_range_asset = sc._build_crypto_asset("range-test", _bad_range_data)
check(
    "crypto 24h range always contains current price",
    _range_asset["day_low"] <= _range_asset["price"] <= _range_asset["day_high"]
    and _range_asset["fundamentals"]["low_24h"] <= _range_asset["price"] <= _range_asset["fundamentals"]["high_24h"],
    (_range_asset["day_low"], _range_asset["price"], _range_asset["day_high"]),
)

print("== launcher files ==")
_repo = Path(__file__).resolve().parent.parent
_cmd_bytes = (_repo / "StockCrypto.cmd").read_bytes()
check("StockCrypto.cmd has CRLF", b"\r\n" in _cmd_bytes and b"\n" not in _cmd_bytes.replace(b"\r\n", b""))
check("StockCrypto.cmd tries py -3", b"py -3" in _cmd_bytes and b"python" in _cmd_bytes)
check("StockCrypto.cmd asks for Python 3.12+", b"Python 3.12" in _cmd_bytes)
check("StockCrypto.cmd checks packages before launching", b"importlib.util" in _cmd_bytes and b"missing_deps" in _cmd_bytes and b"broken_venv" in _cmd_bytes)
check("StockCrypto.cmd runs the app in UTF-8 mode", b"-X utf8" in _cmd_bytes and b"chcp 65001" in _cmd_bytes)
check(".gitattributes exists", (_repo / ".gitattributes").exists())
_sh_text = (_repo / "StockCrypto.sh").read_text(encoding="utf-8")
check("StockCrypto.sh exists", (_repo / "StockCrypto.sh").exists())
check("StockCrypto.sh asks for Python 3.12+", "(3, 12)" in _sh_text)
check("StockCrypto.sh runs the app in UTF-8 mode", "-X utf8" in _sh_text)
_ps1_text = (_repo / "install.ps1").read_text(encoding="utf-8")
check("install.ps1 exists", (_repo / "install.ps1").exists())
check("install.ps1 asks for Python 3.12+", "(3, 12)" in _ps1_text)
check("install.ps1 verifies install", "import numpy, pandas, scipy" in _ps1_text and "--version" in _ps1_text and "StockCrypto.py" in _ps1_text)
_install_sh_text = (_repo / "install.sh").read_text(encoding="utf-8")
check("install.sh exists", (_repo / "install.sh").exists())
check("install.sh asks for Python 3.12+", "(3, 12)" in _install_sh_text)
check("install.sh verifies install", "import numpy, pandas, scipy" in _install_sh_text and "--version" in _install_sh_text and "StockCrypto.py" in _install_sh_text)

if _orig_data is None:
    _data_file.unlink(missing_ok=True)
else:
    _data_file.write_text(_orig_data, encoding="utf-8")

print()
if FAILS:
    print(f"FAILED {len(FAILS)}: {FAILS}")
    sys.exit(1)
print("ALL OFFLINE TESTS PASSED")
