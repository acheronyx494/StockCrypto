"""Focused tests for package-level persistence primitives."""

import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from statistics import NormalDist
from unittest.mock import Mock, patch
from pathlib import Path

import StockCrypto
import stockcrypto.app
import stockcrypto.providers.normalize as normalize_provider
from stockcrypto.analysis import compute_rsi, monte_carlo, period_return
from stockcrypto.config import APP_NAME, VERSION
from stockcrypto.errors import NetworkError, UnknownAsset
from stockcrypto.models import AssetSpec, PortfolioHolding
from stockcrypto.providers.http import get_json
from stockcrypto.providers.normalize import _df_from_payload
from stockcrypto.storage import load_json, save_json

REPO_ROOT = Path(__file__).resolve().parent.parent


class CompatibilityTests(unittest.TestCase):
    def test_legacy_import_is_the_application_module(self):
        self.assertIs(StockCrypto, stockcrypto.app)

    def test_application_version(self):
        self.assertEqual(StockCrypto.VERSION, "1.3.7")
        self.assertEqual(VERSION, "1.3.7")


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
    def _normalize(self, index, closes, volumes, *, use_rust: bool):
        original = normalize_provider._rust_normalize_history
        if use_rust and original is None:
            self.skipTest("Rust extension is not installed")
        with patch.object(
            normalize_provider, "_rust_normalize_history", original if use_rust else None
        ):
            return normalize_provider._history_frame(index, closes, volumes)

    @staticmethod
    def _modes():
        yield False
        if normalize_provider.RUST_ACCELERATION_AVAILABLE:
            yield True

    def test_history_is_sorted_deduplicated_and_invalid_closes_removed(self):
        frame = _df_from_payload({
            "dates": ["2026-01-02", "2026-01-01", "2026-01-02", "2026-01-03"],
            "close": [20.0, 10.0, 21.0, None],
            "volume": [200.0, 100.0, 210.0, 300.0],
        })
        self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-02"])
        self.assertEqual(frame["close"].tolist(), [10.0, 21.0])
        self.assertEqual(frame["volume"].tolist(), [100.0, 210.0])

    def test_history_frame_preserves_time_unit_and_timezone(self):
        import pandas as pd

        for unit in ("s", "ms", "us", "ns"):
            base = pd.to_datetime(
                ["2026-01-02 10:00:00.123456", "2026-01-01 09:30:00.000001"]
            ).as_unit(unit)
            for tz in (None, "UTC", "America/New_York"):
                index = base.tz_localize(tz) if tz else base
                expected = index.sort_values()
                for use_rust in self._modes():
                    with self.subTest(unit=unit, tz=tz, rust=use_rust):
                        frame = self._normalize(index, [20.0, 10.0], [200.0, 100.0], use_rust=use_rust)
                        self.assertEqual(frame.index.unit, unit)
                        self.assertEqual(frame.index.tz, index.tz)
                        self.assertEqual(frame.index.name, "date")
                        self.assertEqual(frame.index.asi8.tolist(), expected.asi8.tolist())
                        self.assertEqual(frame["close"].tolist(), [10.0, 20.0])
                        self.assertEqual(frame["volume"].tolist(), [100.0, 200.0])

    def test_invalid_close_on_later_duplicate_keeps_earlier_valid_row(self):
        import pandas as pd

        index = pd.to_datetime(["2026-01-02", "2026-01-01", "2026-01-02"])
        for use_rust in self._modes():
            with self.subTest(rust=use_rust):
                frame = self._normalize(index, [20.0, 10.0, None], [200.0, 100.0, 300.0], use_rust=use_rust)
                self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-02"])
                self.assertEqual(frame["close"].tolist(), [10.0, 20.0])
                self.assertEqual(frame["volume"].tolist(), [100.0, 200.0])

    def test_empty_and_mismatched_inputs_match_across_modes(self):
        import pandas as pd

        cases = [
            (pd.DatetimeIndex([]), [], []),
            (pd.to_datetime(["2026-01-02", "2026-01-01"]), [2.0, 1.0], [10.0]),
            (
                pd.to_datetime(["2026-01-03", "2026-01-01", "2026-01-03", "2026-01-02"]),
                [3.0, 1.0, 4.0, 0.0],
                [30.0, 10.0, 40.0, 20.0],
            ),
        ]
        for index, closes, volumes in cases:
            for use_rust in self._modes():
                with self.subTest(rows=len(index), rust=use_rust):
                    frame = self._normalize(index, closes, volumes, use_rust=use_rust)
                    if len(index) == 0:
                        self.assertTrue(frame.empty)
                        self.assertEqual(frame.index.name, "date")
                    elif len(index) == 2:
                        self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-02"])
                        self.assertTrue(frame["volume"].isna().all())
                    else:
                        self.assertEqual(frame.index.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-03"])
                        self.assertEqual(frame["close"].tolist(), [1.0, 4.0])
                        self.assertEqual(frame["volume"].tolist(), [10.0, 40.0])

    @unittest.skipUnless(normalize_provider.RUST_ACCELERATION_AVAILABLE, "Rust extension is not installed")
    def test_rust_and_python_fallback_frames_are_identical(self):
        import pandas as pd

        us_index = pd.to_datetime(["2026-01-03 10:00:00.123456", "2026-01-01 09:30:00.000001"]).as_unit("us")
        cases = [
            (
                pd.to_datetime(["2026-01-03", "2026-01-01", "2026-01-03", "2026-01-02"]),
                [3.0, 1.0, float("nan"), 2.0],
                [30.0, 10.0, 40.0, 20.0],
            ),
            (us_index.tz_localize("America/New_York"), [2.0, 1.0], [20.0, 10.0]),
            (pd.DatetimeIndex([]), [], []),
            (pd.to_datetime(["2026-01-01", "2026-01-02"]), [1.0, 2.0], [5.0]),
        ]
        for index, closes, volumes in cases:
            with self.subTest(rows=len(index), unit=getattr(index, "unit", None), tz=getattr(index, "tz", None)):
                rust = self._normalize(index, closes, volumes, use_rust=True)
                python = self._normalize(index, closes, volumes, use_rust=False)
                self.assertEqual(str(rust.index.dtype), str(python.index.dtype))
                pd.testing.assert_frame_equal(rust, python, check_exact=True, check_index_type=True)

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
        self.assertTrue(frame["volume"].isna().iloc[1])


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

    def test_normal_quantile_and_skew_match_scipy_semantics(self):
        self.assertAlmostEqual(
            stockcrypto.app._normal_quantile_5pct(10.0, 2.0),
            10.0 + 2.0 * NormalDist().inv_cdf(0.05),
            places=12,
        )
        self.assertTrue(math.isnan(stockcrypto.app._normal_quantile_5pct(10.0, 0.0)))
        self.assertTrue(math.isnan(stockcrypto.app._normal_quantile_5pct(10.0, -1.0)))
        self.assertAlmostEqual(stockcrypto.app._sample_skew([1.0, 2.0, 3.0, 4.0]), 0.0, places=12)
        self.assertGreater(stockcrypto.app._sample_skew([1.0, 2.0, 3.0, 4.0, 100.0]), 1.0)
        self.assertTrue(math.isnan(stockcrypto.app._sample_skew([5.0, 5.0, 5.0])))


class StartupPathTests(unittest.TestCase):
    def _run_python(self, code: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_cli_version_fast_path_skips_app_and_heavy_imports(self):
        result = self._run_python(
            "import sys\n"
            "from stockcrypto import cli\n"
            "rc = cli.main(['--version'])\n"
            "assert rc == 0, rc\n"
            "assert 'stockcrypto.app' not in sys.modules\n"
            "heavy = [m for m in ('numpy', 'pandas', 'scipy', 'requests', 'rich') if m in sys.modules]\n"
            "assert not heavy, heavy\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"{APP_NAME} {VERSION}")

    def test_cli_help_fast_path_skips_app_and_heavy_imports(self):
        result = self._run_python(
            "import sys\n"
            "from stockcrypto import cli\n"
            "rc = cli.main(['--help'])\n"
            "assert rc == 0, rc\n"
            "assert 'stockcrypto.app' not in sys.modules\n"
            "assert 'numpy' not in sys.modules\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage:", result.stdout)
        self.assertIn("--live", result.stdout)

    def test_script_entry_version_fast_path(self):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(REPO_ROOT / "StockCrypto.py"), "--version"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"{APP_NAME} {VERSION}")

    def test_importing_app_defers_third_party_modules(self):
        result = self._run_python(
            "import sys\n"
            "import stockcrypto.app\n"
            "heavy = [m for m in ('numpy', 'pandas', 'scipy', 'requests', 'rich', 'plotext') if m in sys.modules]\n"
            "assert not heavy, heavy\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class UpgradeAndHelpTests(unittest.TestCase):
    def test_format_help_is_cached(self):
        import stockcrypto.options as options

        first = options.format_help()
        second = options.format_help()
        self.assertEqual(first, second)
        self.assertIs(first, second)

    def test_cli_upgrade_invokes_run_upgrade(self):
        from stockcrypto import cli

        with patch("stockcrypto.upgrade.run_upgrade", return_value=0) as mock:
            rc = cli.main(["upgrade"])
        self.assertEqual(rc, 0)
        mock.assert_called_once_with()

    def test_run_upgrade_already_current(self):
        from stockcrypto import upgrade

        with patch.object(upgrade, "_fetch_latest_tag", return_value=VERSION):
            rc = upgrade.run_upgrade()
        self.assertEqual(rc, 0)

    def test_is_newer_compares_versions(self):
        from stockcrypto import upgrade

        self.assertTrue(upgrade.is_newer("v1.3.8", "1.3.7"))
        self.assertFalse(upgrade.is_newer("v1.3.7", "1.3.7"))
        self.assertFalse(upgrade.is_newer("v1.3.6", "1.3.7"))


if __name__ == "__main__":
    unittest.main()
