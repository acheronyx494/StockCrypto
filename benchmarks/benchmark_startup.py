#!/usr/bin/env python3
"""Measure StockCrypto startup, import, memory, and time-to-first-menu-frame.

Examples:
    python benchmarks/benchmark_startup.py
    python benchmarks/benchmark_startup.py --json benchmarks/results/startup.json

The interactive probe drives the real ``stockcrypto.app.main([])`` path with a
TTY-like in-memory stdout/stdin, renders the first main-menu frame, records the
timestamp, and exits as if Escape had been pressed. It never waits for a user.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import statistics
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

INTERACTIVE_PROBE = r"""
import io, json, sys, time
t0 = time.perf_counter()
import stockcrypto.app as app
t1 = time.perf_counter()
timing = {}
orig_run = app.Menu.run
def probe_run(self):
    t2 = time.perf_counter()
    text = self.render()
    t3 = time.perf_counter()
    timing.update({
        "import_ms": round((t1 - t0) * 1000, 2),
        "pre_render_ms": round((t2 - t1) * 1000, 2),
        "render_ms": round((t3 - t2) * 1000, 2),
        "ready_ms": round((t3 - t0) * 1000, 2),
        "menu_lines": len(text.splitlines()),
    })
    return None
app.Menu.run = probe_run
real_stdout = sys.stdout
class TtyIn(io.TextIOWrapper):
    def isatty(self):
        return True
class TtyOut(io.TextIOWrapper):
    def isatty(self):
        return True
sys.stdin = TtyIn(io.BytesIO(b""), encoding="utf-8")
sys.stdout = TtyOut(io.BytesIO(), encoding="utf-8", write_through=True)
sys.stderr = TtyOut(io.BytesIO(), encoding="utf-8", write_through=True)
rc = app.main([])
real_stdout.write(json.dumps({"rc": rc, **timing}) + "\n")
"""


if os.name == "nt":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _kernel32.GetProcessTimes.restype = wintypes.BOOL
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        wintypes.DWORD,
    ]
    _psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

    def _filetime_seconds(value: _FILETIME) -> float:
        return ((value.dwHighDateTime << 32) | value.dwLowDateTime) / 10_000_000.0

    def _windows_metrics(handle: int) -> dict[str, float] | None:
        """Read peak working set and CPU time from an open process handle.

        Query this after the child exits but before ``Popen`` releases its
        handle: Windows keeps the accounting data available on the handle.
        Sampling immediately after spawn (as an earlier version of this
        benchmark did) reported near-zero values before the child initialized.
        """
        try:
            counters = _PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            if not _psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return None
            created, exited, kernel, user = (_FILETIME() for _ in range(4))
            cpu_seconds = 0.0
            if _kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited),
                ctypes.byref(kernel), ctypes.byref(user),
            ):
                cpu_seconds = _filetime_seconds(kernel) + _filetime_seconds(user)
            return {
                "peak_rss_mb": counters.PeakWorkingSetSize / (1024 * 1024),
                "cpu_ms": cpu_seconds * 1000.0,
            }
        except (ctypes.ArgumentError, OSError):
            return None


def _run_once(
    command: list[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
    measure_metrics: bool = True,
) -> dict[str, Any]:
    """Run one command; return wall time, peak RSS, CPU time, and stdout.

    Set ``measure_metrics=False`` for wrapper processes (``cmd /c`` or Python
    console-script launchers) whose own memory/CPU does not represent the child
    Python process. Their wall time still includes the child.
    """
    started = time.perf_counter()
    proc = subprocess.Popen(
        command,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stdout, stderr = proc.communicate()
    wall_ms = (time.perf_counter() - started) * 1000.0
    metrics: dict[str, float] = {}
    if measure_metrics and os.name == "nt":
        handle = getattr(proc, "_handle", None)
        if handle is not None:
            metrics = _windows_metrics(int(handle)) or {}
    result: dict[str, Any] = {
        "returncode": proc.returncode,
        "wall_ms": wall_ms,
        "stdout": stdout.strip(),
        "stderr": stderr.strip(),
    }
    result.update(metrics)
    return result


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "min": round(min(values), 2),
        "median": round(statistics.median(values), 2),
        "max": round(max(values), 2),
    }


def _benchmark_case(
    name: str,
    command: list[str],
    *,
    reps: int,
    wd: Path = REPO_ROOT,
    expected_rc: int = 0,
    parse_json: bool = False,
    wrapper: bool = False,
) -> dict[str, Any]:
    env = os.environ.copy()
    env.pop("NO_COLOR", None)
    env.pop("PYTHONPATH", None)
    # Warm-up run so the recorded samples reflect the steady state.
    warm = _run_once(command, cwd=wd, env=env, measure_metrics=not wrapper)
    if warm["returncode"] != expected_rc:
        raise RuntimeError(f"{name} warm-up failed: rc={warm['returncode']} stderr={warm['stderr'][:500]}")
    runs = [_run_once(command, cwd=wd, env=env, measure_metrics=not wrapper) for _ in range(reps)]
    failures = [r for r in runs if r["returncode"] != expected_rc]
    if failures:
        raise RuntimeError(f"{name} failed: {failures[0]['stderr'][:500]}")
    walls = [r["wall_ms"] for r in runs]
    record: dict[str, Any] = {
        "command": command,
        "reps": reps,
        "wall_ms": _summary(walls),
    }
    rss = [r["peak_rss_mb"] for r in runs if "peak_rss_mb" in r]
    if rss:
        record["peak_rss_mb"] = _summary(rss)
    cpu = [r["cpu_ms"] for r in runs if "cpu_ms" in r]
    if cpu:
        record["cpu_ms"] = _summary(cpu)
    if parse_json:
        # Keep warm-up out of the recorded samples, matching wall_ms.
        record["samples"] = [json.loads(r["stdout"]) for r in runs]
    elif name.endswith("--version"):
        record["output"] = runs[0]["stdout"].splitlines()[:2]
    return record


def _import_profile(code: str) -> dict[str, Any]:
    """Capture ``-X importtime`` output for a fresh interpreter."""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-X", "importtime", "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    entries = []
    for line in proc.stderr.splitlines():
        if not line.startswith("import time:"):
            continue
        parts = line.split("|")
        if len(parts) != 3:
            continue
        try:
            self_us = int(parts[0].split(":")[1].strip())
            cumulative_us = int(parts[1].strip())
        except ValueError:
            continue
        entries.append(
            {"name": parts[2].strip(), "self_us": self_us, "cumulative_us": cumulative_us}
        )
    entries.sort(key=lambda item: item["cumulative_us"], reverse=True)
    return {
        "code": code,
        "returncode": proc.returncode,
        "total_self_ms": round(sum(e["self_us"] for e in entries) / 1000.0, 2),
        "top_cumulative": [
            {"name": e["name"], "cumulative_ms": round(e["cumulative_us"] / 1000.0, 2)}
            for e in entries[:12]
        ],
    }


def _find_console_script() -> str | None:
    for candidate in (
        Path(sys.executable).parent / ("StockCrypto.exe" if os.name == "nt" else "StockCrypto"),
        Path(sys.executable).parent / "Scripts" / "StockCrypto.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reps", type=int, default=7)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()

    py = sys.executable
    env = os.environ.copy()
    env.pop("NO_COLOR", None)
    cases: dict[str, dict[str, Any]] = {}
    cases["interpreter baseline"] = _benchmark_case(
        "interpreter baseline", [py, "-X", "utf8", "-c", "pass"], reps=max(3, args.reps)
    )
    cases["import stockcrypto.cli"] = _benchmark_case(
        "import stockcrypto.cli", [py, "-X", "utf8", "-c", "import stockcrypto.cli"], reps=max(3, args.reps)
    )
    cases["import stockcrypto.app"] = _benchmark_case(
        "import stockcrypto.app", [py, "-X", "utf8", "-c", "import stockcrypto.app"], reps=max(3, args.reps)
    )
    cases["StockCrypto.py --version"] = _benchmark_case(
        "StockCrypto.py --version", [py, "-X", "utf8", "StockCrypto.py", "--version"], reps=args.reps
    )
    cases["StockCrypto.py --help"] = _benchmark_case(
        "StockCrypto.py --help", [py, "-X", "utf8", "StockCrypto.py", "--help"], reps=args.reps
    )
    cases["python -m stockcrypto --version"] = _benchmark_case(
        "python -m stockcrypto --version", [py, "-X", "utf8", "-m", "stockcrypto", "--version"], reps=args.reps
    )
    console = _find_console_script()
    if console:
        cases["StockCrypto console script --version"] = _benchmark_case(
            "StockCrypto console script --version", [console, "--version"], reps=args.reps, wrapper=True
        )
    if os.name == "nt":
        cases["StockCrypto.cmd --version"] = _benchmark_case(
            "StockCrypto.cmd --version",
            ["cmd", "/c", str(REPO_ROOT / "StockCrypto.cmd"), "--version"],
            reps=args.reps,
            wrapper=True,
        )
    cases["interactive first menu frame"] = _benchmark_case(
        "interactive first menu frame",
        [py, "-X", "utf8", "-c", INTERACTIVE_PROBE],
        reps=args.reps,
        parse_json=True,
    )

    profiles = {
        "import stockcrypto.cli": _import_profile("import stockcrypto.cli"),
        "import stockcrypto.app": _import_profile("import stockcrypto.app"),
    }

    results = {
        "platform": {
            "python": sys.version.split()[0],
            "executable": py,
            "os": os.name,
            "reps": args.reps,
        },
        "cases": cases,
        "import_profiles": profiles,
    }

    print(f"Python {results['platform']['python']} | reps={args.reps} (warm-up excluded)")
    print(f"{'case':36s} {'median ms':>10s} {'min ms':>9s} {'max ms':>9s} {'RSS MB':>9s} {'CPU ms':>8s}")
    for name, record in cases.items():
        wall = record["wall_ms"]
        rss_value = record.get("peak_rss_mb", {}).get("median")
        cpu_value = record.get("cpu_ms", {}).get("median")
        rss = f"{rss_value:9.1f}" if rss_value is not None else f"{'n/a':>9s}"
        cpu = f"{cpu_value:8.1f}" if cpu_value is not None else f"{'n/a':>8s}"
        print(
            f"{name:36s} {wall['median']:10.1f} {wall['min']:9.1f} {wall['max']:9.1f}"
            f" {rss} {cpu}"
        )
    probe = cases["interactive first menu frame"]["samples"]
    print("\nInteractive probe breakdown (median of samples):")
    for key in ("import_ms", "pre_render_ms", "render_ms", "ready_ms", "menu_lines"):
        values = [s[key] for s in probe if key in s]
        if values:
            print(f"  {key:16s} {statistics.median(values):9.2f}")
    for label, profile in profiles.items():
        top = ", ".join(
            f"{item['name']} {item['cumulative_ms']:.0f}ms" for item in profile["top_cumulative"][:5]
        )
        print(f"\n{label} import profile: {profile['total_self_ms']:.1f} ms self; top: {top}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\nWrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
