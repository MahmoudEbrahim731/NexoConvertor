"""Strictly manual, opt-in GitHub Releases update checker (zero background calls, zero telemetry)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Literal

from app.config import APP_NAME, APP_VERSION

GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/MahmoudEbrahim731/NexoConvertor/releases/latest"
GITHUB_RELEASES_PAGE = "https://github.com/MahmoudEbrahim731/NexoConvertor/releases"


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    status: Literal["up_to_date", "update_available", "offline"]
    latest_version: str
    release_url: str
    message: str


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.1.0' or '1.2.3-beta' into an integer tuple."""
    cleaned = (version or "").strip().lstrip("vV")
    nums = [int(n) for n in re.findall(r"\d+", cleaned)[:4]]
    return tuple(nums) if nums else (0,)


def check_latest_release(
    current_version: str = APP_VERSION,
    timeout: float = 5.0,
    api_url: str = GITHUB_LATEST_RELEASE_API,
) -> UpdateCheckResult:
    """Query GitHub Releases API ONLY when explicitly triggered by the user."""
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{APP_NAME}/{current_version}",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Unexpected response payload")
        tag = str(data.get("tag_name") or "").strip()
        html_url = str(data.get("html_url") or GITHUB_RELEASES_PAGE).strip()
        if not tag:
            raise ValueError("Missing release tag")
        latest_ver = tag.lstrip("vV")
        if parse_version_tuple(latest_ver) > parse_version_tuple(current_version):
            return UpdateCheckResult(
                status="update_available",
                latest_version=latest_ver,
                release_url=html_url,
                message=f"Update available: v{latest_ver} (you have v{current_version})",
            )
        return UpdateCheckResult(
            status="up_to_date",
            latest_version=latest_ver,
            release_url=html_url,
            message=f"You are up to date (v{current_version}).",
        )
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return UpdateCheckResult(
            status="offline",
            latest_version="",
            release_url=GITHUB_RELEASES_PAGE,
            message="Offline or unable to reach GitHub Releases.",
        )
