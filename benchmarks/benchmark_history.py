#!/usr/bin/env python3
"""Compare provider-history normalization: Rust core vs Python/pandas fallback.

Examples:
    python benchmarks/benchmark_history.py
    python benchmarks/benchmark_history.py --json benchmarks/results/history.json

Rows are synthetic but shaped like StockCrypto's provider payloads (ISO dates,
positive closes, non-negative volumes). The "unsorted" variant shuffles rows so
the sort path is exercised; duplicate dates and invalid values are covered by
the unit tests, while this script measures throughput.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import stockcrypto.providers.normalize as norm  # noqa: E402

SIZES = (365, 1500, 10000, 100000)
REPEATS = {365: 25, 1500: 15, 10000: 7, 100000: 3}


def make_payload(n: int, *, unsorted: bool, seed: int = 42) -> dict[str, list]:
    rng = random.Random(seed)
    dates = pd.bdate_range(end="2026-12-21", periods=n)
    price = 100.0
    closes: list[float] = []
    volumes: list[float] = []
    for _ in range(n):
        price *= 1.0 + rng.gauss(0.0004, 0.015)
        closes.append(price)
        volumes.append(float(rng.randint(100_000, 2_000_000)))
    date_strings = [d.strftime("%Y-%m-%d") for d in dates]
    if unsorted:
        order = list(range(n))
        rng.shuffle(order)
        date_strings = [date_strings[i] for i in order]
        closes = [closes[i] for i in order]
        volumes = [volumes[i] for i in order]
    return {"dates": date_strings, "close": closes, "volume": volumes}


def python_reference(dates: list[int], closes: list[float], volumes: list[float]):
    """Pure-Python equivalent of the Rust core (list in, lists out)."""
    aligned = len(volumes) == len(closes)
    rows: list[tuple[int, int, float, float]] = []
    for position, (date, close) in enumerate(zip(dates, closes)):
        if not math.isfinite(close) or close <= 0.0:
            continue
        volume = volumes[position] if aligned else math.nan
        if not math.isfinite(volume) or volume < 0.0:
            volume = math.nan
        rows.append((date, position, close, volume))
    rows.sort(key=lambda row: (row[0], row[1]))
    out_dates: list[int] = []
    out_closes: list[float] = []
    out_volumes: list[float] = []
    for date, _position, close, volume in rows:
        if out_dates and out_dates[-1] == date:
            out_closes[-1] = close
            out_volumes[-1] = volume
        else:
            out_dates.append(date)
            out_closes.append(close)
            out_volumes.append(volume)
    return out_dates, out_closes, out_volumes


def _equal_float_lists(a: list[float], b: list[float]) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if math.isnan(x) and math.isnan(y):
            continue
        if x != y:
            return False
    return True


def _frame_digest(frame: pd.DataFrame) -> tuple:
    index_us = frame.index.as_unit("us").asi8.tolist()
    closes = frame["close"].tolist()
    volumes = frame["volume"].tolist()
    return (index_us, closes, volumes)


def _median_ms(fn: Callable[[], Any], repeats: int) -> tuple[float, Any]:
    fn()  # warm-up
    samples = []
    result = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = fn()
        samples.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(samples), result


def benchmark_payload_roundtrip(*, rust_available: bool) -> dict[str, Any]:
    results: dict[str, Any] = {}
    original = norm._rust_normalize_history
    try:
        for n in SIZES:
            for unsorted in (False, True):
                label = f"n={n} {'unsorted' if unsorted else 'sorted'}"
                payload = make_payload(n, unsorted=unsorted)
                repeats = REPEATS[n]

                norm._rust_normalize_history = None
                py_ms, py_frame = _median_ms(lambda: norm._df_from_payload(payload), repeats)
                py_digest = _frame_digest(py_frame)

                entry: dict[str, Any] = {
                    "rows": n,
                    "unsorted": unsorted,
                    "repeats": repeats,
                    "python_fallback_ms": round(py_ms, 3),
                }
                if rust_available:
                    norm._rust_normalize_history = original
                    rust_ms, rust_frame = _median_ms(lambda: norm._df_from_payload(payload), repeats)
                    rust_digest = _frame_digest(rust_frame)
                    entry["rust_ms"] = round(rust_ms, 3)
                    entry["speedup_python_over_rust"] = round(py_ms / rust_ms, 3)
                    entry["parity"] = rust_digest == py_digest
                results[label] = entry
    finally:
        norm._rust_normalize_history = original
    return results


def benchmark_direct_core(*, rust_available: bool) -> dict[str, Any]:
    if not rust_available:
        return {}
    uses_arrays = bool(getattr(norm, "RUST_NUMPY_INTERFACE", False))
    results: dict[str, Any] = {}
    for n in SIZES:
        for unsorted in (True, False):
            payload = make_payload(n, unsorted=unsorted)
            idx = pd.to_datetime(payload["dates"])
            dates_list = idx.asi8.tolist()
            closes_list = payload["close"]
            volumes_list = payload["volume"]
            repeats = REPEATS[n]

            if uses_arrays:
                dates_arg = np.ascontiguousarray(idx.asi8, dtype=np.int64)
                closes_arg = np.ascontiguousarray(closes_list, dtype=np.float64)
                volumes_arg = np.ascontiguousarray(volumes_list, dtype=np.float64)
                rust_fn = lambda: norm._rust_normalize_history(dates_arg, closes_arg, volumes_arg)
            else:
                rust_fn = lambda: norm._rust_normalize_history(dates_list, closes_list, volumes_list)
            py_fn = lambda: python_reference(dates_list, closes_list, volumes_list)

            rust_ms, rust_out = _median_ms(rust_fn, repeats)
            py_ms, py_out = _median_ms(py_fn, repeats)
            rust_dates = list(rust_out[0])
            rust_closes = [float(x) for x in rust_out[1]]
            rust_volumes = [float(x) for x in rust_out[2]]
            parity = (
                rust_dates == py_out[0]
                and _equal_float_lists(rust_closes, py_out[1])
                and _equal_float_lists(rust_volumes, py_out[2])
            )
            results[f"n={n} {'unsorted' if unsorted else 'sorted'}"] = {
                "rows": n,
                "unsorted": unsorted,
                "repeats": repeats,
                "rust_interface": "numpy-arrays" if uses_arrays else "python-lists",
                "rust_core_ms": round(rust_ms, 3),
                "python_lists_ms": round(py_ms, 3),
                "speedup": round(py_ms / rust_ms, 3),
                "parity": parity,
            }
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    rust_available = norm.RUST_ACCELERATION_AVAILABLE
    roundtrip = benchmark_payload_roundtrip(rust_available=rust_available)
    direct = benchmark_direct_core(rust_available=rust_available)
    results = {
        "rust_available": rust_available,
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "payload_roundtrip": roundtrip,
        "direct_core": direct,
    }

    print(f"Rust accelerator available: {rust_available}")
    print("\n_df_from_payload (date parsing + validation + normalization + DataFrame)")
    print(f"{'case':20s} {'Rust ms':>9s} {'Python ms':>10s} {'speedup':>8s} {'parity':>7s}")
    for label, entry in roundtrip.items():
        rust = f"{entry.get('rust_ms', float('nan')):.3f}" if "rust_ms" in entry else "n/a"
        speedup = f"{entry.get('speedup_python_over_rust', float('nan')):.2f}x" if "rust_ms" in entry else "n/a"
        parity = "yes" if entry.get("parity", "n/a") is True else str(entry.get("parity", "n/a"))
        print(f"{label:20s} {rust:>9s} {entry['python_fallback_ms']:10.3f} {speedup:>8s} {parity:>7s}")
    if direct:
        print("\nDirect Rust core vs pure-Python list reference")
        print(f"{'case':20s} {'Rust ms':>9s} {'Python ms':>10s} {'speedup':>8s} {'parity':>7s} interface")
        for label, entry in direct.items():
            print(
                f"{label:20s} {entry['rust_core_ms']:9.3f} {entry['python_lists_ms']:10.3f}"
                f" {entry['speedup']:7.2f}x {'yes' if entry['parity'] else 'NO':>7s} {entry['rust_interface']}"
            )

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\nWrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
