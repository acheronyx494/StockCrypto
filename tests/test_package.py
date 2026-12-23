"""Focused tests for package-level persistence primitives."""

import io
import json
import StockCrypto
import stockcrypto.app
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from stockcrypto.analysis import compute_rsi, monte_carlo, period_return
from stockcrypto.errors import NetworkError, UnknownAsset
from stockcrypto.models import AssetSpec, PortfolioHolding
from stockcrypto.providers.http import get_json
from stockcrypto.providers.normalize import _df_from_payload
from stockcrypto.storage import load_json, save_json


class CompatibilityTests(unittest.TestCase):
    def test_legacy_import_is_the_application_module(self):
        self.assertIs(StockCrypto, stockcrypto.app)

    def test_application_version(self):
        self.assertEqual(StockCrypto.VERSION, "1.3.4")


class LiveTickerTests(unittest.TestCase):
    def test_crypto_history_is_extracted_with_real_timestamps(self):
        payload = {"prices": [[1000, 10.0], [2000, 11.5], [3000, None], [4000, float("nan")], [5000, 12.0]]}
        with patch("stockcrypto.app._get_json", return_value=payload):
            self.assertEqual(
                StockCrypto.fetch_live_history_points({"kind": "crypto", "id": "bitcoin"}),
                [(1.0, 10.0), (2.0, 11.5), (5.0, 12.0)],
            )
            self.assertEqual(StockCrypto.fetch_live_history({"kind": "crypto", "id": "bitcoin"}), [10.0, 11.5, 12.0])

    def test_stock_history_is_extracted_with_real_timestamps(self):
        payload = {"chart": {"result": [{
            "timestamp": [100, 200, 300],
            "indicators": {"quote": [{"close": [20.0, None, 21.5]}]},
        }]}}
        with patch("stockcrypto.app._get_json", return_value=payload):
            self.assertEqual(
                StockCrypto.fetch_live_history_points({"kind": "stock", "id": "AAPL"}),
                [(100.0, 20.0), (300.0, 21.5)],
            )

    def test_history_failure_does_not_break_ticker(self):
        with patch("stockcrypto.app._get_json", side_effect=NetworkError("history unavailable")):
            self.assertEqual(
                StockCrypto.fetch_live_history({"kind": "crypto", "id": "bitcoin"}),
                [],
            )

    def test_compat_history_helper_handles_invalid_limit(self):
        with patch("stockcrypto.app.fetch_live_history_points", return_value=[(1.0, 10.0)]):
            self.assertEqual(StockCrypto.fetch_live_history({"kind": "crypto", "id": "bitcoin"}, limit="bad"), [])

    def test_live_frame_renders_chart_when_history_exists(self):
        output = io.StringIO()
        console = stockcrypto.app.make_console(file=output, force_terminal=False)
        with patch("stockcrypto.app.plot_chart", return_value="sample chart") as chart:
            StockCrypto.render_live_frame(
                {"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"},
                {"price": 100.0, "change_pct": 0.01},
                0,
                console,
                interactive=False,
                history=[98.0, 99.0, 100.0],
            )
        self.assertIn("PRICE HISTORY", output.getvalue())
        self.assertIn("sample chart", output.getvalue())
        self.assertEqual(chart.call_args.args[0], [98.0, 99.0, 100.0])

    def test_each_noninteractive_refresh_extends_the_chart(self):
        output = io.StringIO()
        console = stockcrypto.app.make_console(file=output, force_terminal=False)
        prices = iter([101.0, 102.0, 103.0])
        with patch("stockcrypto.app.fetch_live_history_points", return_value=[(1000.0, 100.0)]), \
             patch("stockcrypto.app.fetch_live", side_effect=lambda spec: {
                 "price": next(prices), "change_pct": 0.01,
             }), \
             patch("stockcrypto.app.plot_chart", return_value="chart") as chart:
            StockCrypto.flow_live_ticker(
                {"kind": "stock", "id": "AAPL", "name": "Apple", "symbol": "AAPL"},
                console,
                max_ticks=3,
                interval=0,
            )
        plotted = [call.args[0] for call in chart.call_args_list]
        self.assertEqual(plotted, [[100.0, 101.0], [100.0, 101.0, 102.0], [100.0, 101.0, 102.0, 103.0]])


class HistoryNormalizationTests(unittest.TestCase):
    def test_history_is_sorted_deduplicated_and_invalid_closes_removed(self):
        frame = _df_from_payload({
            "dates": ["2026-01-02", "2026-01-01", "2026-01-02", "2026-01-03"],
            "close": [20.0, 10.0, 21.0, None],
            "volume": [200.0, 100.0, 210.0, 300.0],
        })
        self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-02"])
        self.assertEqual(frame["close"].tolist(), [10.0, 21.0])
        self.assertEqual(frame["volume"].tolist(), [100.0, 210.0])

    def test_mismatched_volume_length_becomes_missing_values(self):
        frame = _df_from_payload({
            "dates": ["2026-01-01", "2026-01-02"],
            "close": [10.0, 11.0],
            "volume": [100.0],
        })
        self.assertTrue(frame["volume"].isna().all())

    def test_nonpositive_closes_are_removed_and_invalid_volumes_become_missing(self):
        frame = _df_from_payload({
            "dates": ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
            "close": [10.0, 0.0, -1.0, 12.0],
            "volume": [100.0, 200.0, 300.0, -5.0],
        })
        self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-04"])
        self.assertEqual(frame["close"].tolist(), [10.0, 12.0])
        self.assertEqual(frame["volume"].iloc[0], 100.0)
        self.assertTrue(pd.isna(frame["volume"].iloc[1]))


class StorageTests(unittest.TestCase):
    def test_round_trip_creates_parent_directory(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "nested" / "state.json"
            payload = {"watchlist": [{"kind": "stock", "id": "AAPL"}]}
            save_json(target, payload)
            self.assertEqual(load_json(target, {}), payload)

    def test_invalid_json_returns_default(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "broken.json"
            target.write_text("{not json", encoding="utf-8")
            default = {"safe": True}
            self.assertIs(load_json(target, default), default)

    def test_missing_file_returns_default(self):
        with tempfile.TemporaryDirectory() as root:
            default = []
            self.assertIs(load_json(Path(root) / "missing.json", default), default)

    def test_write_replaces_existing_document(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "state.json"
            target.write_text(json.dumps({"old": True}), encoding="utf-8")
            save_json(target, {"new": True})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"new": True})
            self.assertEqual(list(Path(root).glob("*.tmp")), [])


class ProviderTests(unittest.TestCase):
    def test_offline_request_never_calls_network(self):
        with patch("stockcrypto.providers.http.requests.get") as request:
            with self.assertRaises(NetworkError):
                get_json("https://example.invalid", offline=True)
            request.assert_not_called()

    def test_successful_json_response(self):
        response = Mock(status_code=200, text='{"ok": true}', headers={})
        with patch("stockcrypto.providers.http.requests.get", return_value=response):
            self.assertEqual(get_json("https://example.invalid"), {"ok": True})

    def test_404_maps_to_unknown_asset(self):
        response = Mock(status_code=404, text="", headers={})
        with patch("stockcrypto.providers.http.requests.get", return_value=response):
            with self.assertRaises(UnknownAsset):
                get_json("https://example.invalid")


class AnalysisTests(unittest.TestCase):
    def test_rsi_requires_sufficient_history(self):
        import pandas as pd
        self.assertIsNone(compute_rsi(pd.Series([1.0, 2.0, 3.0])))

    def test_monte_carlo_rejects_short_history(self):
        import pandas as pd
        self.assertIsNone(monte_carlo(pd.Series([1.0, 1.1, 1.2]), 1.2))

    def test_period_return_rejects_invalid_window(self):
        import pandas as pd
        self.assertIsNone(period_return(pd.Series([1.0, 1.1]), 0))


if __name__ == "__main__":
    unittest.main()
