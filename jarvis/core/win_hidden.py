"""Utilidad Win32 para ejecutar subprocesos 100% ocultos (sin destellos de consola negra)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def hidden_subprocess_kwargs(extra_flags: int = 0) -> dict[str, Any]:
    """Devuelve `creationflags` + `startupinfo` (SW_HIDE) en Windows para ocultar consolas por completo."""
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {
        "creationflags": CREATE_NO_WINDOW | extra_flags,
        "startupinfo": si,
    }
