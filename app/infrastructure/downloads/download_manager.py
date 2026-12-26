from __future__ import annotations

import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Collection, Optional
from urllib.parse import urljoin
import requests

from app.core.task_manager import TaskHandle
from app.infrastructure.filesystem.atomic_io import compute_sha256, verify_sha256
from app.infrastructure.logging.logger import get_logger, redact_with_registered
from app.infrastructure.security.guards import BufferLimitError, SecurityViolationError
from app.infrastructure.security.network_guard import (
    MAX_REDIRECTS,
    build_secure_session,
    create_strict_ssl_context,
    validate_https_url,
)

logger = get_logger("download_manager")

DEFAULT_MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024


def format_size(num_bytes: float) -> str:
    val = max(0.0, float(num_bytes))
    if val < 1024.0:
        return f"{int(val)} B"
    kb = val / 1024.0
    if kb < 1024.0:
        if kb < 100.0:
            return f"{kb:.1f} KB"
        return f"{kb:.0f} KB"
    mb = kb / 1024.0
    if mb < 1024.0:
        if mb < 10.0:
            return f"{mb:.2f} MB"
        return f"{mb:.1f} MB"
    gb = mb / 1024.0
    return f"{gb:.2f} GB"


def format_speed(speed_bps: float) -> str:
    if speed_bps <= 0:
        return ""
    return f"{format_size(speed_bps)}/s"


@dataclass
class DownloadProgress:
    downloaded_bytes: int
    total_bytes: int
    speed_bps: float
    eta_seconds: Optional[float]
    percent: float

    @property
    def remaining_bytes(self) -> int:
        if self.total_bytes <= 0:
            return 0
        return max(0, self.total_bytes - self.downloaded_bytes)

    def format_summary(self, label: str = "") -> str:
        if label:
            prefix = f"{label} · "
        else:
            prefix = ""
        speed_txt = format_speed(self.speed_bps)
        if speed_txt:
            speed_part = f" · {speed_txt}"
        else:
            speed_part = ""
        if self.total_bytes > 0:
            done_s = format_size(self.downloaded_bytes)
            total_s = format_size(self.total_bytes)
            rem_s = format_size(self.remaining_bytes)
            return f"{prefix}{done_s} / {total_s} ({rem_s} remaining{speed_part})"
        if self.downloaded_bytes > 0:
            return f"{prefix}{format_size(self.downloaded_bytes)} downloaded{speed_part}"
        return f"{prefix}Connecting..."


class DownloadVerificationError(RuntimeError):
    pass


def safe_replace_file(src: Path, dst: Path, retries: int = 8, delay: float = 0.25) -> None:
    last_err: Optional[OSError] = None
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last_err = exc
            time.sleep(delay * (attempt + 1))
    if last_err:
        raise last_err


def _parse_retry_after(header_val: Optional[str], default_wait: float) -> float:
    if not header_val:
        return default_wait
    try:
        return max(0.5, min(30.0, float(header_val.strip())))
    except ValueError:
        return default_wait


class ResumableDownloader:
    def __init__(
        self,
        timeout: int = 60,
        max_retries: int = 3,
        chunk_size: int = 256 * 1024,
        progress_interval: float = 0.15,
        session: Optional[requests.Session] = None,
        rate_limiter: Optional[Any] = None,
        allowed_domains: Optional[Collection[str]] = None,
        max_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.chunk_size = chunk_size
        self.progress_interval = progress_interval
        self._injected_session = session
        self._local = threading.local()
        self.rate_limiter = rate_limiter
        self.allowed_domains = allowed_domains
        self.max_bytes = max_bytes

    def _get_session(self) -> requests.Session:
        if self._injected_session is not None:
            return self._injected_session
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = build_secure_session("CandyBench/0.3.9 (+NCBI-client)")
            self._local.session = sess
        return sess

    @property
    def session(self) -> requests.Session:
        return self._get_session()

    def _emit_throttled(
        self,
        on_progress: Optional[Callable[[DownloadProgress], None]],
        last_emit: float,
        downloaded: int,
        total_bytes: int,
        bytes_in_session: int,
        start_t: float,
        force: bool = False,
    ) -> float:
        if not on_progress:
            return last_emit
        now = time.monotonic()
        if not force and (now - last_emit) < self.progress_interval:
            return last_emit
        elapsed = max(now - start_t, 1e-3)
        speed = bytes_in_session / elapsed
        if total_bytes > 0:
            pct = min(100.0, (downloaded / total_bytes) * 100.0)
            if speed > 0:
                eta: Optional[float] = max(0, total_bytes - downloaded) / speed
            else:
                eta = None
        else:
            pct = 0.0
            eta = None
        on_progress(DownloadProgress(downloaded, total_bytes, speed, eta, pct))
        return now

    def _download_via_urllib_system_certs(
        self,
        url: str,
        part_file: Path,
        req_headers: dict,
        existing_bytes: int,
        task_handle: Optional[TaskHandle],
        on_progress: Optional[Callable[[DownloadProgress], None]],
        max_bytes: int,
        allowed_domains: Optional[Collection[str]],
    ) -> None:
        safe_url = validate_https_url(url, allowed_domains=allowed_domains)
        ctx = create_strict_ssl_context()
        headers = {"User-Agent": "CandyBench/0.3.9 (+NCBI-client)", **req_headers}
        req = urllib.request.Request(safe_url, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
            final_url = resp.geturl()
            if final_url:
                validate_https_url(final_url, allowed_domains=allowed_domains)
            status = getattr(resp, "status", 200)
            content_len = int(resp.headers.get("Content-Length", "0") or 0)
            if status == 206:
                mode = "ab"
                total_bytes = existing_bytes + content_len
            else:
                mode = "wb"
                existing_bytes = 0
                total_bytes = content_len

            if total_bytes > max_bytes:
                raise BufferLimitError(f"Download size ({total_bytes} bytes) exceeds limit ({max_bytes} bytes).")

            downloaded = existing_bytes
            start_t = time.monotonic()
            last_emit = 0.0
            bytes_in_session = 0
            with open(part_file, mode) as fh:
                while True:
                    if task_handle:
                        task_handle.wait_if_paused()
                        if task_handle.is_cancelled():
                            raise InterruptedError("Download cancelled by user.")
                    chunk = resp.read(self.chunk_size)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise BufferLimitError(f"Download exceeded max buffer limit ({max_bytes} bytes).")
                    fh.write(chunk)
                    bytes_in_session += len(chunk)
                    last_emit = self._emit_throttled(
                        on_progress, last_emit, downloaded, total_bytes, bytes_in_session, start_t
                    )
            self._emit_throttled(
                on_progress, last_emit, downloaded, total_bytes, bytes_in_session, start_t, force=True
            )

    def _stream_with_redirect_guard(
        self,
        url: str,
        req_headers: dict,
        req_timeout: tuple[int, int],
        allowed_domains: Optional[Collection[str]],
    ):
        sess = self._get_session()
        current_url = validate_https_url(url, allowed_domains=allowed_domains)
        for _hop in range(MAX_REDIRECTS + 1):
            resp = sess.get(
                current_url,
                headers=req_headers,
                stream=True,
                timeout=req_timeout,
                allow_redirects=False,
                verify=True,
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location")
                resp.close()
                if not loc:
                    raise SecurityViolationError("Redirect response missing Location header.")
                next_url = urljoin(current_url, loc)
                current_url = validate_https_url(next_url, allowed_domains=allowed_domains)
                continue
            return resp
        raise SecurityViolationError(f"Exceeded maximum redirects ({MAX_REDIRECTS}) while downloading.")

    def download_file(
        self,
        url: str,
        destination: Path,
        expected_sha256: Optional[str] = None,
        task_handle: Optional[TaskHandle] = None,
        on_progress: Optional[Callable[[DownloadProgress], None]] = None,
        headers: Optional[dict] = None,
        allowed_domains: Optional[Collection[str]] = None,
        max_bytes: Optional[int] = None,
    ) -> tuple[Path, str]:
        if allowed_domains is not None:
            effective_domains = allowed_domains
        else:
            effective_domains = self.allowed_domains
        if max_bytes is not None:
            effective_max = max_bytes
        else:
            effective_max = self.max_bytes
        safe_url = validate_https_url(url, allowed_domains=effective_domains)

        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        part_file = destination.with_suffix(destination.suffix + ".part")

        if destination.exists() and expected_sha256 and verify_sha256(destination, expected_sha256):
            return destination, expected_sha256

        last_exc: Optional[Exception] = None
        use_system_ssl = False
        req_timeout = (min(15, self.timeout), self.timeout)

        for attempt in range(self.max_retries + 1):
            if task_handle and task_handle.is_cancelled():
                raise InterruptedError("Download cancelled by user.")
            if self.rate_limiter is not None:
                self.rate_limiter.acquire()
            try:
                if part_file.exists():
                    existing_bytes = part_file.stat().st_size
                else:
                    existing_bytes = 0
                req_headers = dict(headers or {})
                if existing_bytes > 0:
                    req_headers["Range"] = f"bytes={existing_bytes}-"

                if use_system_ssl:
                    self._download_via_urllib_system_certs(
                        safe_url, part_file, req_headers, existing_bytes, task_handle, on_progress,
                        effective_max, effective_domains,
                    )
                else:
                    try:
                        with self._stream_with_redirect_guard(safe_url, req_headers, req_timeout, effective_domains) as resp:
                            if resp.status_code == 416 and existing_bytes > 0:
                                part_file.unlink(missing_ok=True)
                                existing_bytes = 0
                                continue
                            if resp.status_code == 429:
                                wait_s = _parse_retry_after(resp.headers.get("Retry-After"), min(10.0, float(2 ** attempt)))
                                if self.rate_limiter is not None and hasattr(self.rate_limiter, "backoff"):
                                    self.rate_limiter.backoff(wait_s)
                                else:
                                    time.sleep(wait_s)
                                last_exc = RuntimeError(f"HTTP 429 rate limited for {redact_with_registered(safe_url)}")
                                continue
                            resp.raise_for_status()

                            content_len = int(resp.headers.get("Content-Length", "0") or 0)
                            if resp.status_code == 206:
                                mode = "ab"
                                total_bytes = existing_bytes + content_len
                            else:
                                mode = "wb"
                                existing_bytes = 0
                                total_bytes = content_len

                            if total_bytes > effective_max:
                                raise BufferLimitError(
                                    f"Download Content-Length ({total_bytes} bytes) exceeds limit ({effective_max} bytes)."
                                )

                            downloaded = existing_bytes
                            start_t = time.monotonic()
                            last_emit = 0.0
                            bytes_in_session = 0

                            with open(part_file, mode) as fh:
                                for chunk in resp.iter_content(chunk_size=self.chunk_size):
                                    if task_handle:
                                        task_handle.wait_if_paused()
                                        if task_handle.is_cancelled():
                                            raise InterruptedError("Download cancelled by user.")
                                    if not chunk:
                                        continue
                                    downloaded += len(chunk)
                                    if downloaded > effective_max:
                                        raise BufferLimitError(
                                            f"Download stream exceeded max buffer limit ({effective_max} bytes)."
                                        )
                                    fh.write(chunk)
                                    bytes_in_session += len(chunk)
                                    last_emit = self._emit_throttled(
                                        on_progress, last_emit, downloaded, total_bytes, bytes_in_session, start_t
                                    )
                            self._emit_throttled(
                                on_progress, last_emit, downloaded, total_bytes, bytes_in_session, start_t, force=True
                            )
                    except requests.exceptions.SSLError as ssl_exc:
                        logger.warning("SSL error with bundled CA (%s); switching to native OS trust store.", ssl_exc)
                        use_system_ssl = True
                        self._download_via_urllib_system_certs(
                            safe_url, part_file, req_headers, existing_bytes, task_handle, on_progress,
                            effective_max, effective_domains,
                        )

                actual_sha = compute_sha256(part_file)
                if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
                    part_file.unlink(missing_ok=True)
                    raise DownloadVerificationError(
                        f"SHA256 mismatch for {redact_with_registered(safe_url)}: expected {expected_sha256}, got {actual_sha}. File deleted."
                    )

                safe_replace_file(part_file, destination)
                return destination, actual_sha

            except (InterruptedError, DownloadVerificationError, SecurityViolationError, BufferLimitError):
                part_file.unlink(missing_ok=True)
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    backoff = min(10.0, float(2 ** attempt))
                    logger.warning(
                        "Download retry %d/%d for %s: %s",
                        attempt + 1,
                        self.max_retries,
                        redact_with_registered(safe_url),
                        redact_with_registered(str(exc)),
                    )
                    time.sleep(backoff)
                else:
                    break

        raise RuntimeError(f"Download failed for {redact_with_registered(safe_url)}: {redact_with_registered(str(last_exc))}")
