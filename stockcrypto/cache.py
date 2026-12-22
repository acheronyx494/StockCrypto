"""Filesystem cache primitives for provider responses."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional


def cache_file(cache_dir: Path, key: str, slugify: Callable[[str], str]) -> Path:
    return cache_dir / f"{slugify(key)}.json"


def read_cache(cache_dir: Path, key: str, slugify: Callable[[str], str]) -> Optional[dict]:
    path = cache_file(cache_dir, key, slugify)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "fetched_at" in payload and "data" in payload:
            try:
                os.utime(path, None)
            except OSError:
                pass
            return payload
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    return None


def prune_cache(cache_dir: Path, max_age_days: int, max_files: int) -> None:
    """Remove stale cache files and cap the number of retained JSON entries."""
    if not cache_dir.exists():
        return
    now = time.time()
    max_age = max_age_days * 86400
    entries: list[tuple[float, Path]] = []
    try:
        files = list(cache_dir.iterdir())
    except OSError:
        return
    for path in files:
        try:
            if not path.is_file():
                continue
            mtime = path.stat().st_mtime
            if path.suffix == ".tmp":
                if now - mtime > 3600:
                    path.unlink(missing_ok=True)
                continue
            if path.suffix != ".json":
                continue
            if now - mtime > max_age:
                path.unlink(missing_ok=True)
                continue
            entries.append((mtime, path))
        except OSError:
            continue
    if len(entries) > max_files:
        entries.sort(key=lambda item: item[0])
        for _mtime, path in entries[: len(entries) - max_files]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def write_cache(
    cache_dir: Path,
    key: str,
    data: Any,
    slugify: Callable[[str], str],
    max_age_days: int,
    max_files: int,
) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        payload = {"fetched_at": datetime.now(timezone.utc).isoformat(), "data": data}
        target = cache_file(cache_dir, key, slugify)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temporary.replace(target)
        prune_cache(cache_dir, max_age_days, max_files)
    except Exception:
        pass


def cache_age(payload: dict, parse_iso: Callable[[Optional[str]], Optional[datetime]]) -> float:
    timestamp = parse_iso(payload.get("fetched_at"))
    if timestamp is None:
        return 1e12
    return max(0.0, (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds())


def cache_timestamp(payload: dict, parse_iso: Callable[[Optional[str]], Optional[datetime]]) -> Optional[datetime]:
    return parse_iso(payload.get("fetched_at"))
