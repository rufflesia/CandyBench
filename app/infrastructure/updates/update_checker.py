from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import Optional
import requests

from app.infrastructure.security.guards import BufferLimitError, SecurityViolationError
from app.infrastructure.security.network_guard import (
    ALLOWED_GITHUB_DOMAINS,
    build_secure_session,
    create_strict_ssl_context,
    safe_request,
    validate_github_release_url,
    validate_https_url,
)


DEFAULT_GITHUB_REPO = "rufflesia/CandyBench"
VALID_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_RELEASE_JSON_BYTES = 1024 * 1024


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
    if nums:
        return tuple(nums)
    return (0,)


def is_newer_version(current_version: str, latest_version: str) -> bool:
    cur = parse_version_tuple(current_version)
    lat = parse_version_tuple(latest_version)
    max_len = max(len(cur), len(lat))
    cur_pad = cur + (0,) * (max_len - len(cur))
    lat_pad = lat + (0,) * (max_len - len(lat))
    return lat_pad > cur_pad


def _fetch_release_json(url: str, timeout: int = 8) -> Optional[dict]:
    safe_url = validate_https_url(url, allowed_domains=ALLOWED_GITHUB_DOMAINS)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "CandyBench/0.3.9",
    }
    sess = build_secure_session("CandyBench/0.3.9")
    try:
        status, _resp_headers, body = safe_request(
            sess,
            "GET",
            safe_url,
            allowed_domains=ALLOWED_GITHUB_DOMAINS,
            headers=headers,
            timeout=timeout,
            max_bytes=MAX_RELEASE_JSON_BYTES,
        )
        if status == 200 and body:
            return json.loads(body.decode("utf-8", errors="replace"))
        return None
    except requests.exceptions.SSLError:
        try:
            ctx = create_strict_ssl_context()
            req = urllib.request.Request(safe_url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                final_url = resp.geturl()
                if final_url:
                    validate_https_url(final_url, allowed_domains=ALLOWED_GITHUB_DOMAINS)
                if getattr(resp, "status", 200) == 200:
                    raw = resp.read(MAX_RELEASE_JSON_BYTES + 1)
                    if len(raw) > MAX_RELEASE_JSON_BYTES:
                        raise BufferLimitError("GitHub release metadata exceeded 1 MB buffer.")
                    return json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return None
    except (SecurityViolationError, BufferLimitError):
        return None
    except Exception:
        return None
    finally:
        sess.close()
    return None


def check_latest_github_release(
    current_version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    timeout: int = 8,
) -> Optional[UpdateInfo]:
    if not VALID_REPO_RE.match(repo or ""):
        raise SecurityViolationError(f"Invalid GitHub repository identifier: '{repo}'")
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
    default_url = f"https://github.com/{repo}/releases/latest"
    raw_html_url = str(data.get("html_url") or default_url).strip()
    try:
        safe_release_url = validate_github_release_url(raw_html_url, repo)
    except SecurityViolationError:
        safe_release_url = default_url
    return UpdateInfo(
        current_version=current_version,
        latest_version=latest_ver,
        tag_name=tag,
        release_url=safe_release_url,
        release_name=str(data.get("name") or tag),
        published_at=str(data.get("published_at") or ""),
    )
