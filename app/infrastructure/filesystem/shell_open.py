from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _is_safe_os_path_str(raw: str) -> bool:
    if not raw or "\x00" in raw or "\r" in raw or "\n" in raw:
        return False
    if raw.strip().startswith("-"):
        return False
    return True


def reveal_in_file_manager(target_path: str | Path) -> bool:
    if not target_path:
        return False
    raw_str = str(target_path)
    if not _is_safe_os_path_str(raw_str):
        return False
    p = Path(raw_str)
    if not p.exists():
        if p.parent.exists():
            p = p.parent
        else:
            return False

    resolved = str(p.resolve())
    if not _is_safe_os_path_str(resolved):
        return False

    try:
        if sys.platform == "win32":
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", resolved])
            else:
                os.startfile(resolved)
            return True
        if sys.platform == "darwin":
            if p.is_file():
                subprocess.Popen(["open", "-R", "--", resolved])
            else:
                subprocess.Popen(["open", "--", resolved])
            return True
        if p.is_file():
            folder = str(p.parent.resolve())
        else:
            folder = resolved
        subprocess.Popen(["xdg-open", "--", folder])
        return True
    except OSError:
        return False
