from __future__ import annotations

import gzip
import re
import stat
import zipfile
from pathlib import Path
from typing import Dict


MAX_ZIP_ENTRIES = 2000
MAX_ZIP_SINGLE_FILE_BYTES = 512 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 1536 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100.0
ZIP_STREAM_CHUNK_BYTES = 64 * 1024

MAX_GZIP_DECOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_TEXT_LINE_CHARS = 2 * 1024 * 1024

SAFE_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
SAFE_ACCESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,47}$")
NUMERIC_LIKE_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
FORMULA_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class SecurityViolationError(RuntimeError):
    pass


class BufferLimitError(SecurityViolationError):
    pass


def validate_sql_identifier(identifier: str) -> str:
    if not identifier or not SAFE_SQL_IDENTIFIER_RE.match(identifier):
        raise SecurityViolationError(f"Rejected unsafe SQL identifier: '{identifier}'")
    return identifier


def validate_accession_token(token: str, kind: str = "accession") -> str:
    cleaned = (token or "").strip()
    if not cleaned:
        raise SecurityViolationError(f"Empty {kind} token.")
    if cleaned.startswith("-") or ".." in cleaned or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise SecurityViolationError(f"Unsafe {kind} token rejected: '{token}'")
    if not SAFE_ACCESSION_RE.match(cleaned):
        raise SecurityViolationError(f"Invalid {kind} format rejected: '{token}'")
    return cleaned


def sanitize_spreadsheet_cell(value: object) -> object:
    if not isinstance(value, str):
        return value
    if not value:
        return value
    if value in ("+", "-", "+/-"):
        return value
    if NUMERIC_LIKE_RE.match(value.strip()):
        return value
    if value[0] in FORMULA_DANGEROUS_PREFIXES:
        return "'" + value
    return value


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def _validate_zip_member_name(name: str) -> str:
    if not name or "\x00" in name:
        raise SecurityViolationError("Blocked null-byte or empty path in ZIP archive.")
    if name.startswith("/") or name.startswith("\\"):
        raise SecurityViolationError(f"Blocked absolute path in ZIP archive: {name}")
    if re.match(r"^[A-Za-z]:", name):
        raise SecurityViolationError(f"Blocked drive-prefixed path in ZIP archive: {name}")
    parts = re.split(r"[\\/]+", name)
    for part in parts:
        if part == "..":
            raise SecurityViolationError(f"Blocked path traversal in ZIP archive: {name}")
    return name


def safe_extract_zip_members(
    zf: zipfile.ZipFile,
    dest_dir: Path,
    flatten: bool = True,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_single_file_bytes: int = MAX_ZIP_SINGLE_FILE_BYTES,
    max_total_bytes: int = MAX_ZIP_TOTAL_BYTES,
    max_ratio: float = MAX_ZIP_COMPRESSION_RATIO,
) -> Dict[str, Path]:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()

    infos = zf.infolist()
    if len(infos) > max_entries:
        raise BufferLimitError(f"ZIP archive contains too many entries ({len(infos)} > {max_entries}).")

    total_written = 0
    extracted_paths: Dict[str, Path] = {}

    for info in infos:
        name = _validate_zip_member_name(info.filename)
        if _is_zip_symlink(info):
            raise SecurityViolationError(f"Blocked symlink entry inside ZIP archive: {name}")
        if info.is_dir() or name.endswith("/"):
            continue
        if info.file_size > max_single_file_bytes:
            raise BufferLimitError(
                f"ZIP entry '{name}' exceeds single-file limit ({info.file_size} > {max_single_file_bytes} bytes)."
            )
        if info.compress_size > 0 and info.file_size > 1024 * 1024:
            ratio = float(info.file_size) / float(info.compress_size)
            if ratio > max_ratio:
                raise BufferLimitError(
                    f"Blocked suspected ZIP bomb '{name}' (compression ratio {ratio:.1f}x > {max_ratio:.1f}x)."
                )

        if flatten:
            leaf = Path(name).name
            if not leaf or leaf in (".", ".."):
                continue
            target = (dest_dir / leaf).resolve()
            key_name = leaf
        else:
            target = (dest_dir / name).resolve()
            key_name = name

        if not target.is_relative_to(dest_resolved):
            raise SecurityViolationError(f"Blocked ZIP path escape: {name}")

        target.parent.mkdir(parents=True, exist_ok=True)
        entry_written = 0
        try:
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(ZIP_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    entry_written += len(chunk)
                    total_written += len(chunk)
                    if entry_written > max_single_file_bytes:
                        raise BufferLimitError(
                            f"ZIP entry '{name}' exceeded runtime extraction buffer ({max_single_file_bytes} bytes)."
                        )
                    if total_written > max_total_bytes:
                        raise BufferLimitError(
                            f"ZIP archive exceeded total extraction limit ({max_total_bytes} bytes)."
                        )
                    if info.compress_size > 0 and entry_written > 1024 * 1024:
                        runtime_ratio = float(entry_written) / float(info.compress_size)
                        if runtime_ratio > max_ratio:
                            raise BufferLimitError(
                                f"Blocked runtime ZIP bomb '{name}' (ratio {runtime_ratio:.1f}x)."
                            )
                    dst.write(chunk)
        except Exception:
            if target.exists():
                target.unlink(missing_ok=True)
            raise
        extracted_paths[key_name] = target

    return extracted_paths


class BoundedTextReader:
    def __init__(
        self,
        file_path: Path,
        max_bytes: int = MAX_GZIP_DECOMPRESSED_BYTES,
        max_line_chars: int = MAX_TEXT_LINE_CHARS,
    ) -> None:
        self.file_path = Path(file_path)
        self.max_bytes = max_bytes
        self.max_line_chars = max_line_chars
        self._fh = None
        self._read_bytes = 0

    def __enter__(self) -> "BoundedTextReader":
        if str(self.file_path).lower().endswith(".gz"):
            self._fh = gzip.open(self.file_path, "rt", encoding="utf-8", errors="replace")
        else:
            self._fh = open(self.file_path, "r", encoding="utf-8", errors="replace")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def read(self, size: int = -1) -> str:
        if self._fh is None:
            raise RuntimeError("Reader is not open.")
        remaining = self.max_bytes - self._read_bytes
        if remaining <= 0:
            raise BufferLimitError(f"File '{self.file_path.name}' exceeded decompressed read limit ({self.max_bytes} bytes).")
        if size < 0 or size > remaining:
            read_lim = remaining + 1
        else:
            read_lim = size
        chunk = self._fh.read(read_lim)
        self._read_bytes += len(chunk.encode("utf-8", errors="ignore"))
        if self._read_bytes > self.max_bytes:
            raise BufferLimitError(f"File '{self.file_path.name}' exceeded decompressed read limit ({self.max_bytes} bytes).")
        return chunk

    def readline(self, size: int = -1) -> str:
        if self._fh is None:
            raise RuntimeError("Reader is not open.")
        if size is not None and size >= 0:
            effective_lim = min(size, self.max_line_chars + 1)
            line = self._fh.readline(effective_lim)
            if len(line) > self.max_line_chars:
                raise BufferLimitError(
                    f"Single line in '{self.file_path.name}' exceeded safe line buffer ({self.max_line_chars} chars)."
                )
        else:
            line = self._fh.readline(self.max_line_chars + 1)
            if len(line) > self.max_line_chars:
                raise BufferLimitError(
                    f"Single line in '{self.file_path.name}' exceeded safe line buffer ({self.max_line_chars} chars)."
                )
        self._read_bytes += len(line.encode("utf-8", errors="ignore"))
        if self._read_bytes > self.max_bytes:
            raise BufferLimitError(
                f"File '{self.file_path.name}' exceeded decompressed read limit ({self.max_bytes} bytes)."
            )
        return line

    def __iter__(self):
        return self

    def __next__(self) -> str:
        line = self.readline()
        if not line:
            raise StopIteration
        return line
