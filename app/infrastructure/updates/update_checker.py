from __future__ import annotations

import json
import re
import ssl
import urllib.request
from dataclasses import dataclass
from typing import Optional
import requests


DEFAULT_GITHUB_REPO = "rufflesia/CandyBench"


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    tag_name: str
    release_url: str
    release_name: str = ""
    published_at: str = ""


def parse_version_tuple(version_str: str) -> tuple[int, ...]:
    cleaned = (version_str or "").strip().lstrip("vV")
    cleaned = cleaned.split("-", 1)[0].split("+", 1)[0]
    nums = [int(p) for p in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer_version(current_version: str, latest_version: str) -> bool:
    cur = parse_version_tuple(current_version)
    lat = parse_version_tuple(latest_version)
    max_len = max(len(cur), len(lat))
    cur_pad = cur + (0,) * (max_len - len(cur))
    lat_pad = lat + (0,) * (max_len - len(lat))
    return lat_pad > cur_pad


def _fetch_release_json(url: str, timeout: int = 8) -> Optional[dict]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "CandyBench/0.3.8",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        return None
    except requests.exceptions.SSLError:
        try:
            ctx = ssl.create_default_context()
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                if getattr(resp, "status", 200) == 200:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return None
    except Exception:
        return None
    return None


def check_latest_github_release(
    current_version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    timeout: int = 8,
) -> Optional[UpdateInfo]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    data = _fetch_release_json(url, timeout=timeout)
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    latest_ver = tag.lstrip("vV")
    if not is_newer_version(current_version, latest_ver):
        return None
    html_url = str(data.get("html_url") or f"https://github.com/{repo}/releases/latest")
    return UpdateInfo(
        current_version=current_version,
        latest_version=latest_ver,
        tag_name=tag,
        release_url=html_url,
        release_name=str(data.get("name") or tag),
        published_at=str(data.get("published_at") or ""),
    )
