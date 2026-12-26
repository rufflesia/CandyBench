from __future__ import annotations

import logging
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, List

from app.infrastructure.security.network_guard import redact_secrets


_SECRETS_LOCK = threading.Lock()
_REGISTERED_SECRETS: set[str] = set()


def register_secret_for_redaction(secret: str) -> None:
    cleaned = (secret or "").strip()
    if len(cleaned) < 6:
        return
    with _SECRETS_LOCK:
        _REGISTERED_SECRETS.add(cleaned)


def get_registered_secrets() -> List[str]:
    with _SECRETS_LOCK:
        return list(_REGISTERED_SECRETS)


def redact_with_registered(text: str) -> str:
    return redact_secrets(text, extra_secrets=get_registered_secrets())


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_with_registered(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


class CallbackLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self._callbacks: List[Callable[[str, str], None]] = []

    def add_callback(self, cb: Callable[[str, str], None]) -> None:
        if cb not in self._callbacks:
            self._callbacks.append(cb)

    def remove_callback(self, cb: Callable[[str, str], None]) -> None:
        if cb in self._callbacks:
            self._callbacks.remove(cb)

    def emit(self, record: logging.LogRecord) -> None:
        msg = redact_with_registered(self.format(record))
        for cb in list(self._callbacks):
            try:
                cb(record.levelname, msg)
            except Exception:
                pass


_CALLBACK_HANDLER = CallbackLogHandler()
_REDACTION_FILTER = SecretRedactionFilter()


def get_callback_handler() -> CallbackLogHandler:
    return _CALLBACK_HANDLER


def shutdown_logging() -> None:
    root_logger = logging.getLogger("bge")
    for handler in list(root_logger.handlers):
        if isinstance(handler, logging.FileHandler):
            try:
                handler.flush()
            except Exception:
                pass
            try:
                handler.close()
            except Exception:
                pass
            root_logger.removeHandler(handler)


def configure_logging(log_dir: Path, level: int = logging.INFO) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "candybench.log"

    root_logger = logging.getLogger("bge")
    root_logger.setLevel(level)
    if _REDACTION_FILTER not in root_logger.filters:
        root_logger.addFilter(_REDACTION_FILTER)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    shutdown_logging()

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(_REDACTION_FILTER)
    root_logger.addHandler(file_handler)

    if not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        for h in root_logger.handlers
    ):
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(fmt)
        console_handler.addFilter(_REDACTION_FILTER)
        root_logger.addHandler(console_handler)

    if _CALLBACK_HANDLER not in root_logger.handlers:
        _CALLBACK_HANDLER.setFormatter(fmt)
        _CALLBACK_HANDLER.addFilter(_REDACTION_FILTER)
        root_logger.addHandler(_CALLBACK_HANDLER)

    return root_logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"bge.{name}")
