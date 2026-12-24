"""Self-update command using the GitHub releases API."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request

from stockcrypto.config import VERSION

GITHUB_REPO = "acheronyx494/StockCrypto"


def _fetch_latest_tag() -> str | None:
    """Return the latest release tag (for example ``v1.3.7``) or None."""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.load(resp)
        return data.get("tag_name")
    except Exception:
        return None


def current_version() -> str:
    """Return the currently installed version string."""
    return VERSION


def _version_key(version: str) -> tuple[int, ...]:
    """Convert a version string like ``v1.3.7`` to a comparable tuple."""
    return tuple(int(part) for part in version.lstrip("v").split("."))


def is_newer(latest: str, current: str) -> bool:
    """Return True if ``latest`` is a newer version than ``current``."""
    return _version_key(latest) > _version_key(current)


def run_upgrade() -> int:
    """Check GitHub for a newer release and pip-install it if found."""
    tag = _fetch_latest_tag()
    if tag is None:
        print("Could not check GitHub for the latest release.")
        return 1
    if not is_newer(tag, current_version()):
        print(f"Already up to date ({current_version()}).")
        return 0
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
        f"git+https://github.com/{GITHUB_REPO}.git@{tag}",
    ]
    print(f"Upgrading to {tag} ...")
    try:
        subprocess.check_call(command)
    except Exception as exc:
        print(f"Upgrade failed: {exc}")
        return 1
    print(f"Upgraded to {tag}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_upgrade())
