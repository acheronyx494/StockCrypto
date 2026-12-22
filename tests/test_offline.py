# -*- coding: utf-8 -*-
"""Offline unit tests for StockCrypto (no network)."""
import io
import sys
import tempfile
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
    idx = pd.bdate_range("2026-01-05", periods=len(prices))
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
for h in ["QUICK LOOK", "PERFORMANCE", "TREND", "RISK", "FUNDAMENTALS", "NEWS", "CHART", "POSSIBLE 30-DAY RANGE", "LAST 10 DAYS", "WHAT THIS MEANS", "Not financial advice"]:
    check(f"report has {h}", h in txt)
check("report has name", "Test Corp (TEST)" in txt)
check("report has news", "Test headline" in txt)
text_export = sc.report_to_text(asset, m)
check("text export plain", "QUICK LOOK" in text_export and "\x1b[" not in text_export)

html = sc.build_html(asset, m)
check("html svg", "<svg" in html and "<polyline" in html)
check("html name", "Test Corp" in html)
check("html disclaimer", "Not financial advice" in html)
check("html news", "Test headline" in html)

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
for h in ["GROWTH OF $100", "HEAD TO HEAD", "WHAT THIS MEANS", "Daily correlation", "Not financial advice"]:
    check(f"compare has {h}", h in ct3)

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
sc.fetch_live = lambda spec: {"price": 123.45, "change_pct": 0.0234, "day_high": 125.0, "day_low": 119.0}
buf6 = io.StringIO()
con6 = Console(file=buf6, width=100, force_terminal=False, color_system=None, legacy_windows=False, highlight=False, soft_wrap=False)
sc.flow_live_ticker({"kind": "stock", "id": "TEST", "name": "Test Corp", "symbol": "TEST"}, con6)
lt = buf6.getvalue()
check("live ticker renders", "Test Corp (TEST)" in lt and "$123.45" in lt and "+2.34%" in lt and "today" in lt and "Not financial advice" in lt, lt[:300])
check("live ticker snapshot wording", "As of" in lt and "Press any key" not in lt and "refreshes" not in lt, lt[-200:])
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

if _orig_data is None:
    _data_file.unlink(missing_ok=True)
else:
    _data_file.write_text(_orig_data, encoding="utf-8")

print()
if FAILS:
    print(f"FAILED {len(FAILS)}: {FAILS}")
    sys.exit(1)
print("ALL OFFLINE TESTS PASSED")
