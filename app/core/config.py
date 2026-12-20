from __future__ import annotations

import base64
import ctypes
import getpass
import json
import logging
import os
import platform
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field

from app.domain.models.entities import DownloadEngineMode
from app.infrastructure.filesystem.atomic_io import atomic_write_json

logger = logging.getLogger("bge.config")

APP_NAME = "CandyBench"
APP_DISPLAY_NAME = "CandyBench - Genome Workbench"
APP_VERSION = "0.3.8"


def default_creator_name() -> str:
    try:
        return getpass.getuser() or "Researcher"
    except Exception:
        return "Researcher"


def default_user_data_dir() -> Path:
    system = platform.system().lower()
    home = Path.home()
    if system == "windows":
        base = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        return base / APP_NAME
    if system == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "candybench"
    return home / ".local" / "share" / "candybench"


def default_user_config_dir() -> Path:
    system = platform.system().lower()
    home = Path.home()
    if system == "windows":
        base = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        return base / APP_NAME
    if system == "darwin":
        return home / "Library" / "Preferences" / APP_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "candybench"
    return home / ".config" / "candybench"


def _dpapi_protect(raw_bytes: bytes) -> Optional[bytes]:
    if platform.system().lower() != "windows":
        return None
    try:
        class _DataBlob(ctypes.Structure):
            _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
        in_blob = _DataBlob(len(raw_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DataBlob()
        if not crypt32.CryptProtectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(protected_bytes: bytes) -> Optional[bytes]:
    if platform.system().lower() != "windows":
        return None
    try:
        class _DataBlob(ctypes.Structure):
            _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(protected_bytes, len(protected_bytes))
        in_blob = _DataBlob(len(protected_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DataBlob()
        if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


class SecretStore:
    SERVICE_NAME = "CandyBench"

    def __init__(self, config_dir: Path) -> None:
        self._fallback_file = config_dir / ".secrets.json"

    def set_secret(self, key: str, value: str) -> None:
        try:
            import keyring
            keyring.set_password(self.SERVICE_NAME, key, value)
            return
        except Exception as exc:
            logger.warning("OS keyring unavailable (%s); storing secret in local fallback store.", exc)

        data = self._read_fallback()
        raw = value.encode("utf-8")
        dpapi_blob = _dpapi_protect(raw)
        if dpapi_blob is not None:
            data[key] = "dpapi:" + base64.b64encode(dpapi_blob).decode("ascii")
        else:
            logger.warning("Using 0600 file fallback without OS encryption for key '%s'.", key)
            data[key] = "b64:" + base64.b64encode(raw).decode("ascii")
        atomic_write_json(self._fallback_file, data)
        try:
            os.chmod(self._fallback_file, 0o600)
        except OSError:
            pass

    def get_secret(self, key: str) -> str:
        try:
            import keyring
            val = keyring.get_password(self.SERVICE_NAME, key)
            if val is not None:
                return val
        except Exception:
            pass
        data = self._read_fallback()
        encoded = data.get(key, "")
        if not encoded:
            return ""
        try:
            if encoded.startswith("dpapi:"):
                raw_blob = base64.b64decode(encoded[6:].encode("ascii"))
                dec = _dpapi_unprotect(raw_blob)
                return dec.decode("utf-8") if dec is not None else ""
            if encoded.startswith("b64:"):
                return base64.b64decode(encoded[4:].encode("ascii")).decode("utf-8")
            return base64.b64decode(encoded.encode("ascii")).decode("utf-8")
        except Exception:
            return ""

    def _read_fallback(self) -> dict:
        if not self._fallback_file.exists():
            return {}
        try:
            return json.loads(self._fallback_file.read_text(encoding="utf-8"))
        except Exception:
            return {}


class AppConfig(BaseModel):
    setup_completed: bool = False
    data_dir: str = Field(default_factory=lambda: str(default_user_data_dir()))
    downloads_dir: str = Field(default_factory=lambda: str(default_user_data_dir() / "downloads"))
    tools_dir: str = Field(default_factory=lambda: str(default_user_data_dir() / "tools"))
    db_path: str = Field(default_factory=lambda: str(default_user_data_dir() / "candybench.sqlite3"))
    backup_dir: str = Field(default_factory=lambda: str(default_user_data_dir() / "backups"))
    logs_dir: str = Field(default_factory=lambda: str(default_user_data_dir() / "logs"))
    reports_dir: str = Field(default_factory=lambda: str(default_user_data_dir() / "reports"))

    download_engine: DownloadEngineMode = DownloadEngineMode.AUTOMATIC
    default_database: str = "RefSeq"
    ncbi_email: str = "researcher@example.org"
    max_concurrent_downloads: int = Field(default=3, ge=1, le=10)
    retry_count: int = Field(default=3, ge=0, le=10)
    timeout_seconds: int = Field(default=60, ge=5, le=600)

    blast_evalue: float = 1e-5
    blast_min_identity: float = 40.0
    blast_min_coverage: float = 60.0

    hmmer_evalue: float = 1e-5
    hmmer_min_coverage: float = 50.0

    log_max_entries: int = Field(default=2000, ge=100, le=50000)
    query_cache_ttl_minutes: int = Field(default=15, ge=0, le=1440)
    auto_update_check: bool = True
    theme: str = "dark"
    language: str = "en"
    last_project_id: Optional[int] = None

    @classmethod
    def for_data_dir(cls, base_dir: Path) -> "AppConfig":
        base = Path(base_dir)
        return cls(
            data_dir=str(base),
            downloads_dir=str(base / "downloads"),
            tools_dir=str(base / "tools"),
            db_path=str(base / "candybench.sqlite3"),
            backup_dir=str(base / "backups"),
            logs_dir=str(base / "logs"),
            reports_dir=str(base / "reports"),
        )

    def ensure_directories(self) -> None:
        for p in [
            Path(self.data_dir),
            Path(self.downloads_dir),
            Path(self.tools_dir),
            Path(self.backup_dir),
            Path(self.logs_dir),
            Path(self.reports_dir),
            Path(self.db_path).parent,
        ]:
            p.mkdir(parents=True, exist_ok=True)


class ConfigManager:
    def __init__(self, config_dir: Optional[Path] = None, data_dir: Optional[Path] = None) -> None:
        self._isolated_data_dir: Optional[Path] = (
            Path(data_dir) if data_dir is not None else (Path(config_dir) / "data" if config_dir is not None else None)
        )
        self.config_dir = Path(config_dir) if config_dir is not None else default_user_config_dir()
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_file = self.config_dir / "config.json"
        self.secrets = SecretStore(self.config_dir)
        self.config = self.load()

    def load(self) -> AppConfig:
        if self.config_file.exists():
            try:
                raw = json.loads(self.config_file.read_text(encoding="utf-8"))
                cfg = AppConfig(**raw)
                cfg.ensure_directories()
                return cfg
            except Exception as exc:
                logger.warning("Failed to parse config.json (%s); using defaults.", exc)
        cfg = AppConfig.for_data_dir(self._isolated_data_dir) if self._isolated_data_dir is not None else AppConfig()
        cfg.ensure_directories()
        return cfg

    def save(self, config: Optional[AppConfig] = None) -> None:
        if config is not None:
            self.config = config
        self.config.ensure_directories()
        atomic_write_json(self.config_file, self.config.model_dump(mode="json"))

    def set_ncbi_api_key(self, api_key: str) -> None:
        self.secrets.set_secret("ncbi_api_key", api_key.strip())

    def get_ncbi_api_key(self) -> str:
        return self.secrets.get_secret("ncbi_api_key") or os.environ.get("NCBI_API_KEY", "")
