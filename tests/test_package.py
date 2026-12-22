"""Focused tests for package-level persistence primitives."""

import json
import tempfile
import unittest
from pathlib import Path

from stockcrypto.models import AssetSpec, PortfolioHolding
from stockcrypto.storage import load_json, save_json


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


if __name__ == "__main__":
    unittest.main()
