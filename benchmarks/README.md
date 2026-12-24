# StockCrypto benchmarks

Reproducible local benchmarks for startup latency and provider-history
normalization. All numbers below were measured on the same Windows machine with
Python 3.15.3, NumPy 2.5.5, pandas 3.1.2 and the stable Rust toolchain
(release profile, `opt-level=3`). They are single-machine measurements, not
universal guarantees.

## Commands

```powershell
python -X utf8 benchmarks\benchmark_startup.py --json benchmarks\results\after-startup.json
python -X utf8 benchmarks\benchmark_history.py --json benchmarks\results\after-history.json
```

Both scripts run a warm-up pass before recording samples. Startup results are
medians of 7 fresh-process runs (`reps=7`).

## Artifacts

| File | Meaning |
| --- | --- |
| `results/baseline-startup.json` | Startup before the optimization work (commit `1fa1267`). Invalid early Windows RSS/CPU samples were removed; wall times are unchanged. |
| `results/after-startup.json` | Startup after the lazy-import/fast-CLI changes (current tree, release Rust extension installed editable). |
| `results/baseline-history.json` | Original history baseline captured with the default editable debug Rust build. Kept for provenance; parity was `false` because of the old timestamp-unit reconstruction bug. |
| `results/baseline-history-release.json` | Re-run of the old code (`1fa1267`) with a release Rust build in a detached worktree, giving an apples-to-apples release comparison against `after-history.json`. |
| `results/after-history.json` | Current NumPy-array Rust interface and aligned Python fallback, release Rust build. |

## Startup results (median wall ms, 7 runs)

| Case | Baseline (`1fa1267`) | After | Speedup |
| --- | ---: | ---: | ---: |
| interpreter baseline | 39.4 | 37.4 | 1.1x |
| `import stockcrypto.cli` | 52.2 | 48.6 | 1.1x |
| `import stockcrypto.app` | 1613.4 | 141.8 | 11.4x |
| `StockCrypto.py --version` | 1607.2 | 48.7 | 33.0x |
| `StockCrypto.py --help` | 1622.1 | 91.0 | 17.8x |
| `python -m stockcrypto --version` | 1609.2 | 49.0 | 32.9x |
| `StockCrypto` console script `--version` | 1610.3 | 59.4 | 27.1x |
| `StockCrypto.cmd --version` | 1737.6 | 176.6 | 9.8x |
| interactive first menu frame | 1625.4 | 232.3 | 7.0x |

After-run resource measurements (peak working set / child CPU time, median):
interpreter 11.7 MB / 31.2 ms; `import stockcrypto.app` 20.7 MB / 109.4 ms;
`StockCrypto.py --version` 13.2 MB / 46.9 ms; interactive first frame
27.6 MB / 171.9 ms. The baseline harness sampled child metrics immediately
after spawn (reporting invalid ~1.9 MB / 0 ms values), so no baseline resource
numbers are presented. `StockCrypto.cmd` and the Python console-script launcher
are wrapper processes that spawn Python as a child; their wall time includes
the child, while RSS/CPU are intentionally marked `n/a`.

Interactive probe breakdown (medians):

| Phase | Baseline | After |
| --- | ---: | ---: |
| import `stockcrypto.app` | 1410.6 ms | 82.8 ms |
| pre-render work in `main([])` | 13.9 ms | 83.2 ms |
| render first frame | 0.04 ms | 0.05 ms |
| ready inside probe | 1424.6 ms | 166.0 ms |

Rich is lazy now, so its import cost moved from `import` into the first
pre-render/display step; the user-visible ready time still dropped ~8.6x inside
the probe and the overall process wall time dropped ~7x. `--version`/`--help`
never need Rich at all.

## History normalization results

Rows are synthetic provider payloads (`benchmark_history.py`) with business-day
ISO dates, positive closes and non-negative volumes; the unsorted variant
shuffles rows. `direct_core` calls `stockcrypto._rust.normalize_history`
directly with NumPy arrays (after) or Python lists (before) and compares with a
pure-Python list reference. `_df_from_payload` includes ISO date parsing and
DataFrame construction around the core; its Rust vs Python-fallback columns use
the same payload and parsing.

### `_df_from_payload` roundtrip (ms, Rust-enabled path)

| Rows | Order | Baseline (release, `1fa1267`) | After (release) | Speedup | After parity |
| ---: | --- | ---: | ---: | ---: | --- |
| 365 | sorted | 1.165 | 0.832 | 1.40x | yes |
| 365 | unsorted | 1.176 | 0.836 | 1.41x | yes |
| 1,500 | sorted | 2.181 | 1.197 | 1.82x | yes |
| 1,500 | unsorted | 2.199 | 1.244 | 1.77x | yes |
| 10,000 | sorted | 9.752 | 4.002 | 2.44x | yes |
| 10,000 | unsorted | 10.436 | 4.318 | 2.42x | yes |
| 100,000 | sorted | 93.399 | 35.053 | 2.66x | yes |
| 100,000 | unsorted | 114.803 | 57.842 | 1.98x | yes |

Baseline parity was `false` for every roundtrip row because the old code passed
microsecond epoch integers to Rust and reconstructed them as nanoseconds. The
current code preserves the input unit/timezone and passes parity (`true`) at all
sizes. At 100k rows, date parsing and DataFrame assembly dominate (~35 ms
sorted, ~62 ms unsorted), so the Rust-enabled roundtrip and the vectorized
pandas fallback are close there (0.99x–1.09x in the raw JSON); the direct core
below measures the normalization work itself.

### Direct Rust core vs pure-Python list reference (ms)

| Rows | Order | Baseline release | After release | Speedup vs baseline | After vs pure-Python reference |
| ---: | --- | ---: | ---: | ---: | ---: |
| 365 | sorted | 0.037 | 0.003 | 12.3x | 37.7x |
| 365 | unsorted | 0.041 | 0.006 | 6.8x | 26.8x |
| 1,500 | sorted | 0.148 | 0.008 | 18.5x | 58.4x |
| 1,500 | unsorted | 0.177 | 0.024 | 7.4x | 31.7x |
| 10,000 | sorted | 0.995 | 0.046 | 21.6x | 74.9x |
| 10,000 | unsorted | 1.327 | 0.263 | 5.05x | 24.9x |
| 100,000 | sorted | 13.354 | 0.687 | 19.4x | 60.0x |
| 100,000 | unsorted | 22.441 | 4.079 | 5.50x | 32.7x |

After-run direct-core parity with the pure-Python reference is `true` for every
size/order. The original debug-build baseline (`baseline-history.json`) had
59.115 ms sorted / 136.703 ms unsorted at 100k rows; the release-build baseline
above is the fair comparison for the Rust implementation changes.

## What changed

- Rust accepts contiguous `int64`/`float64` NumPy arrays zero-copy
  (`PyReadonlyArray1`), returns `PyArray1` outputs, and runs a linear fast path
  when dates are already non-decreasing. Unsorted input sorts compact row
  indices by timestamp and selects the highest original position in each
  duplicate group.
- Python passes contiguous arrays and reconstructs the exact input
  `DatetimeIndex` unit/timezone; the Python fallback filters invalid closes
  before duplicate resolution to match Rust.
- `stockcrypto.cli` answers `--version`/`--help` without importing `app`;
  `stockcrypto._lazy` defers NumPy, pandas, SciPy, requests, Rich and plotext;
  `analyze` uses stdlib/NumPy for the normal quantile and sample skew while
  keeping `app.sps` available.
