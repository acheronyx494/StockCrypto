"""Focused tests for package-level persistence primitives."""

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
from stockcrypto.storage import load_json, save_json


class CompatibilityTests(unittest.TestCase):
    def test_legacy_import_is_the_application_module(self):
        self.assertIs(StockCrypto, stockcrypto.app)

    def test_application_version(self):
        self.assertEqual(StockCrypto.VERSION, "1.3.0")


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
