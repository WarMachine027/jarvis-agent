"""Gestión del inicio automático de Jarvis con Windows mediante el registro de usuario (HKCU)."""

from __future__ import annotations

import logging
import winreg
from pathlib import Path

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "JarvisLocalAssistant"


def _launcher_command() -> str:
    vbs = PROJECT_ROOT / "start_jarvis.vbs"
    return f'wscript.exe "{vbs}"'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_REG_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception as exc:
        logger.debug("Error consultando registro de inicio automático: %s", exc)
        return False


def set_autostart(enabled: bool) -> bool:
    """Activa o desactiva el arranque automático de Jarvis al iniciar sesión en Windows."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, _launcher_command())
                logger.info("Inicio automático con Windows ACTIVADO.")
            else:
                try:
                    winreg.DeleteValue(key, APP_REG_NAME)
                except FileNotFoundError:
                    pass
                logger.info("Inicio automático con Windows DESACTIVADO.")
        return True
    except Exception as exc:
        logger.error("No se pudo modificar el inicio automático: %s", exc)
        return False
