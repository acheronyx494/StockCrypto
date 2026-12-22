"""Persistent application state loading, migration, and validation."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from stockcrypto.storage import load_json, save_json


def backup_data_file(path: Path) -> None:
    """Keep the original state file before any destructive migration."""
    try:
        if path.is_file():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
    except OSError:
        pass


def load_state(path: Path, clean_spec_entry, clean_alert_entry, spec_key, safe_float, history_days: int) -> dict:
    """Load data.json, migrating older shapes and skipping broken entries.

    Before anything is dropped or reset, the original file is copied to
    data.json.bak so nothing is ever silently lost.
    """
    raw = load_json(path, {})
    needs_backup = False
    if not isinstance(raw, dict):
        needs_backup = True
        raw = {}
    data = dict(raw)

    for field in ("watchlist", "recent"):
        value = data.get(field)
        if not isinstance(value, list):
            if field in data:
                needs_backup = True
            data[field] = []
            continue
        cleaned: list[dict] = []
        seen: set[str] = set()
        for entry in value:
            spec = _clean_spec_entry(entry)
            if spec is None:
                needs_backup = True
                continue
            key = spec_key(spec)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(spec)
        if len(cleaned) != len(value):
            needs_backup = True
        data[field] = cleaned

    portfolio = data.get("portfolio")
    if isinstance(portfolio, list):
        # Very early versions stored the paper portfolio as a plain list.
        needs_backup = True
        migrated: dict[str, dict] = {}
        for entry in portfolio:
            spec = _clean_spec_entry(entry)
            if spec is None or not isinstance(entry, dict):
                continue
            qty = safe_float(entry.get("qty"))
            avg = safe_float(entry.get("avg_cost"))
            if qty is None or avg is None or qty <= 0 or avg <= 0:
                continue
            migrated[spec_key(spec)] = {
                "qty": qty,
                "avg_cost": avg,
                "name": spec["name"],
                "symbol": spec["symbol"],
            }
        portfolio = migrated
    elif isinstance(portfolio, dict):
        cleaned_pf: dict[str, dict] = {}
        for key, holding in portfolio.items():
            if not isinstance(key, str) or ":" not in key or not isinstance(holding, dict):
                needs_backup = True
                continue
            kind, _, ident = key.partition(":")
            if kind not in ("stock", "crypto") or not ident.strip():
                needs_backup = True
                continue
            qty = safe_float(holding.get("qty"))
            avg = safe_float(holding.get("avg_cost"))
            if qty is None or avg is None or qty <= 0 or avg <= 0:
                needs_backup = True
                continue
            cleaned_pf[key] = {
                "qty": qty,
                "avg_cost": avg,
                "name": holding.get("name") or ident,
                "symbol": holding.get("symbol") or (ident.upper() if kind == "stock" else ""),
            }
        if len(cleaned_pf) != len(portfolio):
            needs_backup = True
        portfolio = cleaned_pf
    else:
        if "portfolio" in data:
            needs_backup = True
        portfolio = {}
    data["portfolio"] = portfolio

    alerts = data.get("alerts")
    if not isinstance(alerts, list):
        if "alerts" in data:
            needs_backup = True
        alerts = []
    cleaned_alerts: list[dict] = []
    seen_alerts: set[tuple] = set()
    for entry in alerts:
        alert = _clean_alert_entry(entry)
        if alert is None:
            needs_backup = True
            continue
        sig = (alert["kind"], alert["id"].lower(), alert["direction"], alert["threshold"], alert.get("triggered_at") or "")
        if sig in seen_alerts:
            needs_backup = True
            continue
        seen_alerts.add(sig)
        cleaned_alerts.append(alert)
    if len(cleaned_alerts) != len(alerts):
        needs_backup = True
    data["alerts"] = cleaned_alerts

    history = data.get("portfolio_history")
    if not isinstance(history, dict):
        if "portfolio_history" in data:
            needs_backup = True
        history = {}
    cleaned_history: dict[str, dict] = {}
    for day, snap in history.items():
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not isinstance(snap, dict):
            needs_backup = True
            continue
        value = safe_float(snap.get("value"))
        cost = safe_float(snap.get("cost"))
        if value is None or value < 0 or cost is None or cost < 0:
            needs_backup = True
            continue
        cleaned_history[day] = {"value": value, "cost": cost}
    if len(cleaned_history) > history_days:
        needs_backup = True
        keep = sorted(cleaned_history)[-PORTFOLIO_HISTORY_DAYS:]
        cleaned_history = {k: cleaned_history[k] for k in keep}
    if len(cleaned_history) != len(history):
        needs_backup = True
    data["portfolio_history"] = cleaned_history

    if needs_backup:
        backup_data_file(path)
    return data



def save_state(path: Path, data: dict) -> None:
    save_json(path, data)
