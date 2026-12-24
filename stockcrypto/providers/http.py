"""HTTP boundary for public market-data providers."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from stockcrypto._lazy import lazy_module

requests = lazy_module("requests")

from stockcrypto.config import MAX_RESPONSE_BYTES, USER_AGENT
from stockcrypto.errors import NetworkError, RateLimited, UnknownAsset


def get_json(url: str, params: Optional[dict] = None, timeout: int = 15, *, offline: bool = False) -> Any:
    """GET a JSON document with polite retries on 429/5xx/connection errors."""
    if offline:
        raise NetworkError("Offline mode is on — no internet requests.")
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    last_error: Optional[Exception] = None
    attempts = 3
    for attempt in range(attempts):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(0.7 * (2 ** attempt))
                continue
            raise NetworkError(f"Couldn't reach the internet ({exc.__class__.__name__}).") from exc
        if resp.status_code == 404:
            raise UnknownAsset("not found")
        if resp.status_code == 429:
            if attempt < attempts - 1:
                wait = 1.2 * (2 ** attempt)
                try:
                    retry_after = float(resp.headers.get("Retry-After") or 0)
                    if 0 < retry_after <= 5:
                        wait = retry_after
                except (TypeError, ValueError, AttributeError):
                    pass
                time.sleep(wait)
                continue
            raise RateLimited("The data provider is rate-limiting us — try again in a minute.")
        if resp.status_code >= 500:
            last_error = NetworkError(f"The data provider had a hiccup (HTTP {resp.status_code}).")
            if attempt < attempts - 1:
                time.sleep(0.7 * (2 ** attempt))
                continue
            raise last_error
        if resp.status_code >= 400:
            raise NetworkError(f"The data provider refused the request (HTTP {resp.status_code}).")
        try:
            declared = resp.headers.get("Content-Length")
            if declared is not None and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                raise NetworkError(
                    f"The data provider sent more than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB of data."
                )
            body = resp.text
            if len(body) > MAX_RESPONSE_BYTES:
                raise NetworkError(
                    f"The data provider sent more than {MAX_RESPONSE_BYTES // (1024 * 1024)} MB of data."
                )
            return json.loads(body)
        except ValueError as exc:
            raise NetworkError("The data provider sent something unreadable.") from exc
    raise NetworkError("Network request failed.") from last_error

