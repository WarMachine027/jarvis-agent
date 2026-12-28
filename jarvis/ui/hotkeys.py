"""Atajos globales de teclado en Windows 11 (sin dependencias externas, vía RegisterHotKey Win32)."""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

CANCEL_SIGNAL_FILE = Path(__file__).resolve().parent.parent.parent / "data" / ".cancel_signal"


def emit_global_cancel_signal() -> None:
    """Notifica de forma instantánea entre procesos (servicio 24/7 → Studio) que se pulsó el atajo de cancelación."""
    try:
        CANCEL_SIGNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
        CANCEL_SIGNAL_FILE.write_text(f"{time.time():.6f}", encoding="utf-8")
    except Exception:
        pass


def is_bg_voice_mutex_held(name: str = "Local\\JarvisLocalAssistantSingleton") -> bool:
    """Comprueba si el servicio de voz 24/7 está activo y es dueño de los atajos globales."""
    try:
        h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, name)
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            return True
    except Exception:
        pass
    return False

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_VK_MAP: dict[str, int] = {
    "space": 0x20,
    "espacio": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(0, 10)},
}


def parse_hotkey(combo: str) -> Optional[tuple[int, int]]:
    """Convierte 'ctrl+space' o 'ctrl+shift+x' en (modifiers, vk_code)."""
    raw = (combo or "").strip().lower()
    if not raw:
        return None
    parts = [p.strip() for p in raw.replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    vk: Optional[int] = None
    for p in parts:
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p in ("shift", "mayus"):
            mods |= MOD_SHIFT
        elif p in ("alt", "menu"):
            mods |= MOD_ALT
        elif p in ("win", "super", "meta"):
            mods |= MOD_WIN
        elif p in _VK_MAP:
            vk = _VK_MAP[p]
        else:
            logger.warning("Tecla no reconocida en atajo global: '%s' (%s)", p, combo)
            return None
    if vk is None:
        return None
    return mods, vk


class GlobalHotkeyManager:
    """Escucha 4 atajos globales personalizables (invocar, cancelar, pausar/reanudar escucha y abrir panel) en un hilo Win32 ligero."""

    ID_INVOKE = 9001
    ID_CANCEL = 9002
    ID_PAUSE = 9003
    ID_PANEL = 9004

    def __init__(
        self,
        invoke_combo: str = "ctrl+space",
        cancel_combo: str = "ctrl+shift+x",
        pause_combo: str = "ctrl+alt+p",
        panel_combo: str = "ctrl+alt+j",
        on_invoke: Optional[Callable[[], None]] = None,
        on_cancel: Optional[Callable[[], None]] = None,
        on_pause: Optional[Callable[[], None]] = None,
        on_panel: Optional[Callable[[], None]] = None,
    ) -> None:
        self.invoke_combo = invoke_combo
        self.cancel_combo = cancel_combo
        self.pause_combo = pause_combo
        self.panel_combo = panel_combo
        self.on_invoke = on_invoke
        self.on_cancel = on_cancel
        self.on_pause = on_pause
        self.on_panel = on_panel
        self._thread: Optional[threading.Thread] = None
        self._tid: Optional[int] = None
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._run, name="GlobalHotkeys", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop_evt.set()
            tid = self._tid
            t = self._thread
            self._thread = None
        if tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.6)

    def reload(
        self,
        invoke_combo: str,
        cancel_combo: str,
        pause_combo: Optional[str] = None,
        panel_combo: Optional[str] = None,
    ) -> None:
        new_pause = self.pause_combo if pause_combo is None else pause_combo
        new_panel = self.panel_combo if panel_combo is None else panel_combo
        if (
            invoke_combo == self.invoke_combo
            and cancel_combo == self.cancel_combo
            and new_pause == self.pause_combo
            and new_panel == self.panel_combo
        ):
            return
        self.stop()
        self.invoke_combo = invoke_combo
        self.cancel_combo = cancel_combo
        self.pause_combo = new_pause
        self.panel_combo = new_panel
        self.start()

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = int(kernel32.GetCurrentThreadId())

        registered: list[int] = []
        parsed_inv = parse_hotkey(self.invoke_combo)
        if parsed_inv:
            if user32.RegisterHotKey(None, self.ID_INVOKE, parsed_inv[0], parsed_inv[1]):
                registered.append(self.ID_INVOKE)
                logger.info("Atajo global invocar registrado: %s", self.invoke_combo)
            else:
                logger.warning("No se pudo registrar atajo global '%s' (en uso por otra app).", self.invoke_combo)

        parsed_can = parse_hotkey(self.cancel_combo)
        if parsed_can:
            if user32.RegisterHotKey(None, self.ID_CANCEL, parsed_can[0], parsed_can[1]):
                registered.append(self.ID_CANCEL)
                logger.info("Atajo global cancelar registrado: %s", self.cancel_combo)
            else:
                logger.warning("No se pudo registrar atajo global '%s' (en uso por otra app).", self.cancel_combo)

        parsed_pau = parse_hotkey(self.pause_combo)
        if parsed_pau:
            if user32.RegisterHotKey(None, self.ID_PAUSE, parsed_pau[0], parsed_pau[1]):
                registered.append(self.ID_PAUSE)
                logger.info("Atajo global pausar/reanudar registrado: %s", self.pause_combo)
            else:
                logger.warning("No se pudo registrar atajo global '%s' (en uso por otra app).", self.pause_combo)

        parsed_pan = parse_hotkey(self.panel_combo)
        if parsed_pan:
            if user32.RegisterHotKey(None, self.ID_PANEL, parsed_pan[0], parsed_pan[1]):
                registered.append(self.ID_PANEL)
                logger.info("Atajo global panel de control registrado: %s", self.panel_combo)
            else:
                logger.warning("No se pudo registrar atajo global '%s' (en uso por otra app).", self.panel_combo)

        msg = wintypes.MSG()
        try:
            while not self._stop_evt.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    hid = int(msg.wParam)
                    if hid == self.ID_INVOKE and self.on_invoke is not None:
                        logger.info("Atajo global INVOCAR pulsado: %s", self.invoke_combo)
                        threading.Thread(target=self.on_invoke, daemon=True).start()
                    elif hid == self.ID_CANCEL and self.on_cancel is not None:
                        logger.info("Atajo global CANCELAR pulsado: %s", self.cancel_combo)
                        threading.Thread(target=self.on_cancel, daemon=True).start()
                    elif hid == self.ID_PAUSE and self.on_pause is not None:
                        logger.info("Atajo global PAUSAR/REANUDAR pulsado: %s", self.pause_combo)
                        threading.Thread(target=self.on_pause, daemon=True).start()
                    elif hid == self.ID_PANEL and self.on_panel is not None:
                        logger.info("Atajo global PANEL DE CONTROL pulsado: %s", self.panel_combo)
                        threading.Thread(target=self.on_panel, daemon=True).start()
        finally:
            for hid in registered:
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass
            self._tid = None
