from __future__ import annotations

import ipaddress
import re
import ssl
from typing import Any, Collection, Dict, Optional, Sequence
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter

from app.infrastructure.security.guards import BufferLimitError, SecurityViolationError


ALLOWED_NCBI_DOMAINS = (
    "ncbi.nlm.nih.gov",
    "api.ncbi.nlm.nih.gov",
    "eutils.ncbi.nlm.nih.gov",
    "ftp.ncbi.nlm.nih.gov",
)
ALLOWED_GITHUB_DOMAINS = (
    "api.github.com",
    "github.com",
)
ALLOWED_TOOL_DOMAINS = (
    "ftp.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "eddylab.org",
)

MAX_REDIRECTS = 5
MAX_DEFAULT_RESPONSE_BYTES = 32 * 1024 * 1024

SECRET_QUERY_RE = re.compile(r"([?&](?:api_key|api-key|token|key|secret)=)([^&\s]+)", re.IGNORECASE)
SECRET_HEADER_RE = re.compile(r"((?:api[_-]?key|authorization|x-api-key)\s*[:=]\s*['\"]?)([^\s'\",;}{]+)", re.IGNORECASE)
SECRET_CLI_RE = re.compile(r"(--api-key\s+)(\S+)", re.IGNORECASE)
LOCAL_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}


def redact_secrets(text: str, extra_secrets: Optional[Sequence[str]] = None) -> str:
    if not text:
        return text
    out = SECRET_QUERY_RE.sub(r"\1[REDACTED]", text)
    out = SECRET_HEADER_RE.sub(r"\1[REDACTED]", out)
    out = SECRET_CLI_RE.sub(r"\1[REDACTED]", out)
    if extra_secrets:
        for secret in extra_secrets:
            cleaned = (secret or "").strip()
            if len(cleaned) >= 6 and cleaned in out:
                out = out.replace(cleaned, "[REDACTED]")
    return out


def _is_forbidden_ip(host: str) -> bool:
    stripped = host.strip("[]")
    try:
        ip = ipaddress.ip_address(stripped)
    except ValueError:
        return False
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_https_url(
    url: str,
    allowed_domains: Optional[Collection[str]] = None,
) -> str:
    if not url or not isinstance(url, str):
        raise SecurityViolationError("URL must be a non-empty string.")
    cleaned = url.strip()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise SecurityViolationError("URL contains forbidden control characters.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise SecurityViolationError(f"Blocked non-HTTPS URL scheme '{parsed.scheme}': {redact_secrets(cleaned)}")
    if parsed.username or parsed.password:
        raise SecurityViolationError("Blocked URL containing embedded credentials.")

    host = (parsed.hostname or "").lower()
    if not host:
        raise SecurityViolationError("URL is missing a hostname.")
    if host in LOCAL_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise SecurityViolationError(f"Blocked local/internal host '{host}'.")
    if _is_forbidden_ip(host):
        raise SecurityViolationError(f"Blocked private or loopback IP address '{host}'.")

    if allowed_domains is not None:
        permitted = False
        for domain in allowed_domains:
            d = domain.lower()
            if host == d or host.endswith("." + d):
                permitted = True
                break
        if not permitted:
            raise SecurityViolationError(f"Blocked untrusted host '{host}'.")

    return cleaned


def validate_github_release_url(url: str, repo: str) -> str:
    cleaned = validate_https_url(url, allowed_domains=("github.com",))
    parsed = urlparse(cleaned)
    expected_prefix = f"/{repo.strip('/')}/releases"
    if not parsed.path.startswith(expected_prefix):
        raise SecurityViolationError(f"Blocked unexpected GitHub release URL path: {parsed.path}")
    return cleaned


def create_strict_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    if hasattr(ssl, "TLSVersion"):
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class TLS12HTTPAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = create_strict_ssl_context()
        return super().init_poolmanager(*args, **kwargs)


def build_secure_session(user_agent: str) -> requests.Session:
    sess = requests.Session()
    adapter = TLS12HTTPAdapter(pool_connections=8, pool_maxsize=12)
    sess.mount("https://", adapter)
    sess.headers.setdefault("User-Agent", user_agent)
    return sess


def read_bounded_response(resp: requests.Response, max_bytes: int = MAX_DEFAULT_RESPONSE_BYTES) -> bytes:
    cl_header = resp.headers.get("Content-Length")
    if cl_header and cl_header.isdigit():
        if int(cl_header) > max_bytes:
            raise BufferLimitError(
                f"HTTP response Content-Length ({cl_header} bytes) exceeds buffer limit ({max_bytes} bytes)."
            )
    chunks = bytearray()
    for chunk in resp.iter_content(chunk_size=65536):
        if not chunk:
            continue
        if len(chunks) + len(chunk) > max_bytes:
            raise BufferLimitError(f"HTTP response body exceeded buffer limit ({max_bytes} bytes).")
        chunks.extend(chunk)
    return bytes(chunks)


def safe_request(
    session: requests.Session,
    method: str,
    url: str,
    allowed_domains: Collection[str],
    params: Optional[Dict[str, Any]] = None,
    json_payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: Any = (15, 60),
    max_bytes: int = MAX_DEFAULT_RESPONSE_BYTES,
    max_redirects: int = MAX_REDIRECTS,
) -> tuple[int, Dict[str, str], bytes]:
    current_url = validate_https_url(url, allowed_domains=allowed_domains)
    current_method = method.upper()
    current_params = params
    current_json = json_payload

    for _hop in range(max_redirects + 1):
        with session.request(
            method=current_method,
            url=current_url,
            params=current_params,
            json=current_json,
            headers=headers,
            timeout=timeout,
            stream=True,
            allow_redirects=False,
            verify=True,
        ) as resp:
            status = resp.status_code
            resp_headers = dict(resp.headers)
            if status in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location")
                if not location:
                    raise SecurityViolationError("Redirect response missing Location header.")
                next_url = urljoin(current_url, location)
                current_url = validate_https_url(next_url, allowed_domains=allowed_domains)
                if status == 303:
                    current_method = "GET"
                    current_json = None
                current_params = None
                continue
            body = read_bounded_response(resp, max_bytes=max_bytes)
            return status, resp_headers, body

    raise SecurityViolationError(f"Exceeded maximum allowed HTTP redirects ({max_redirects}).")
