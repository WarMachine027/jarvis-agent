"""Ventana Studio profesional para tu asistente local en Windows 11.

Características:
- Emblema abstracto dorado tipo mandala/caleidoscopio + barra de título oscura nativa.
- Nombre del asistente y palabras de activación (wake words) editables en vivo
  (ej. Jarvis -> Ultron, Cortana, Viernes, etc.).
- Layout equilibrado con chat limpio arriba, compositor compacto y CONSOLA desplegable
  en la parte inferior (separador arrastrable).
- Estilo visual 100% uniforme: sliders personalizados, interruptores toggle, scrollbars
  oscuros, comboboxes y desplegables consistentes.
- Ventanas emergentes explicativas para: Modelos IA (Ollama + descarga), Voces TTS
  (4 motores + instalador en 1 clic), VRAM (0 MB en juegos) y Skills & MCP (con creador
  de SKILL.md y editor de mcp_config.json).
"""

from __future__ import annotations

import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Any, Callable, Optional

from jarvis.config import PROJECT_ROOT, ThemeConfig, save_config
from jarvis.core.attachments import IMAGE_EXTS, VIDEO_EXTS
from jarvis.core.llm import ModelCapabilities
from jarvis.core.updater import (
    UpdateInfo,
    apply_update,
    check_for_updates,
    get_local_version_label,
    restart_updated_application,
)
from jarvis.core.model_catalog import (
    ALL_PROVIDERS,
    MODEL_CATALOG,
    TIER_LABELS,
    ModelCatalogItem,
    recommend_for_vram,
)
from jarvis.core.benchmark import mine_routine_suggestions, run_local_benchmark
from jarvis.core.command_history import clear_command_history, load_command_history
from jarvis.core.doctor import run_doctor
from jarvis.core.engine import detect_hardware_profile
from jarvis.core.recipes import AgentRecipe, load_recipes, save_recipes
from jarvis.core.routines import VoiceRoutine, load_routines, save_routines
from jarvis.core.scheduler import ScheduledTask, load_schedules, save_schedules
from jarvis.core.telemetry import clear_traces, get_telemetry_summary
from jarvis.ui.audio_reactive import AUDIO_BUS
from jarvis.ui.autostart import is_autostart_enabled, set_autostart
from jarvis.ui.help_center import QA_CATALOG, QA_CATEGORIES
from jarvis.ui.hotkeys import CANCEL_SIGNAL_FILE, GlobalHotkeyManager, is_bg_voice_mutex_held
from jarvis.ui.neural_mandala import (
    MANDALA_LABEL_TO_MODE,
    MANDALA_MODES,
    NeuralMandalaVisualizer,
    blend_hex,
)
from jarvis.ui.orb import FloatingOrbWidget
from jarvis.ui.pilot_hud import PilotHudOverlay
from jarvis.ui.logo_theme import ensure_themed_icon_file, recolor_logo_image
from jarvis.ui.win_dnd import Win32DropTarget
from jarvis.core.phone_link import (
    create_or_rotate_phone_key,
    detect_lan_ips,
    get_phone_pairing_key,
    unpair_all_phones,
)
from jarvis.voice.audio import list_audio_devices, record_command
from jarvis.voice.character_voices import (
    CHARACTER_PRESETS,
    enroll_custom_kokoro_voice,
    infer_active_character_key,
    is_kokoro_tuner_installed,
    list_all_kokoro_voice_options,
)
from jarvis.voice.rvc_engine import (
    import_rvc_voice_package,
    is_character_rvc_ready,
    list_installed_rvc_voices,
)
from jarvis.voice.speaker_verify import (
    ENROLLMENT_SCRIPT_LINES,
    clear_owner_voiceprint,
    download_campplus_model,
    enroll_from_wav,
    enroll_guided_voiceprint,
    enroll_owner_voiceprint,
    get_effective_voice_threshold_info,
    get_voiceprint_info,
    is_campplus_installed,
    load_owner_voiceprint,
    verify_speaker,
)
from jarvis.voice.wake_templates import (
    clear_wake_templates,
    enroll_wake_templates,
    get_wake_templates_info,
    match_wake_template,
)
from jarvis.voice.tts import is_xtts_installed, list_cloned_voices
from jarvis.voice.tts_installer import (
    EDGE_SPANISH_VOICES,
    VOICE_CATALOG,
    VoiceCatalogItem,
    install_voice_item,
    is_item_installed,
    list_installed_piper_voices,
    list_sapi_voices,
    uninstall_voice_item,
)

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paleta unificada Obsidian + Ámbar Dorado (en armonía con el núcleo mandala)
# ---------------------------------------------------------------------------
BG_CANVAS = "#090b10"
BG_SIDEBAR = "#0e1118"
BG_SURFACE = "#141822"
BG_ELEVATED = "#1a1f2c"
BG_HOVER = "#232a3b"
BG_INPUT = "#0b0e14"
FG_PRIMARY = "#f1f4f9"
FG_SECONDARY = "#9aa6ba"
FG_MUTED = "#636e82"
BORDER = "#232938"
BORDER_FOCUS = "#d98218"

ACCENT = "#f59e0b"         # Ámbar dorado principal
ACCENT_BRIGHT = "#fbbf24"
ACCENT_HOVER = "#d97706"
ACCENT_SOFT = "#271b09"    # Fondo suave dorado
ACCENT_TEXT = "#fcd34d"

GREEN = "#10b981"
GREEN_SOFT = "#0c241d"
RED = "#f43f5e"
RED_SOFT = "#2a1118"
RED_HOVER = "#be123c"
VIOLET = "#a78bfa"
BLUE_INFO = "#60a5fa"

THEME_PRESETS: dict[str, dict[str, str]] = {
    "Ámbar Mandala": {
        "accent": "#f59e0b",
        "bg_main": "#090b10",
        "bg_surface": "#0e1118",
        "bg_card": "#141822",
        "state_listening": "#22c55e",
        "state_recording": "#0ea5e9",
        "state_thinking": "#a855f7",
        "state_executing": "#f59e0b",
        "state_speaking": "#14b8a6",
        "state_confirming": "#eab308",
        "state_paused": "#71717a",
        "state_error": "#ef4444",
    },
    "Antigravity Cian": {
        "accent": "#38bdf8",
        "bg_main": "#070b12",
        "bg_surface": "#0d131f",
        "bg_card": "#131b2b",
        "state_listening": "#22c55e",
        "state_recording": "#38bdf8",
        "state_thinking": "#818cf8",
        "state_executing": "#f59e0b",
        "state_speaking": "#2dd4bf",
        "state_confirming": "#facc15",
        "state_paused": "#64748b",
        "state_error": "#f43f5e",
    },
    "Esmeralda Matrix": {
        "accent": "#10b981",
        "bg_main": "#060c0a",
        "bg_surface": "#0b1411",
        "bg_card": "#111f1a",
        "state_listening": "#10b981",
        "state_recording": "#34d399",
        "state_thinking": "#a78bfa",
        "state_executing": "#f59e0b",
        "state_speaking": "#2dd4bf",
        "state_confirming": "#eab308",
        "state_paused": "#6b7280",
        "state_error": "#ef4444",
    },
    "Púrpura Neón": {
        "accent": "#a855f7",
        "bg_main": "#0a0812",
        "bg_surface": "#110d1c",
        "bg_card": "#191329",
        "state_listening": "#22c55e",
        "state_recording": "#38bdf8",
        "state_thinking": "#c084fc",
        "state_executing": "#f59e0b",
        "state_speaking": "#2dd4bf",
        "state_confirming": "#facc15",
        "state_paused": "#71717a",
        "state_error": "#f43f5e",
    },
    "Carmesí Ultron": {
        "accent": "#ef4444",
        "bg_main": "#0f080a",
        "bg_surface": "#180d10",
        "bg_card": "#231317",
        "state_listening": "#22c55e",
        "state_recording": "#f97316",
        "state_thinking": "#c084fc",
        "state_executing": "#ef4444",
        "state_speaking": "#38bdf8",
        "state_confirming": "#eab308",
        "state_paused": "#71717a",
        "state_error": "#dc2626",
    },
    "Obsidiana Plata": {
        "accent": "#cbd5e1",
        "bg_main": "#090a0d",
        "bg_surface": "#101218",
        "bg_card": "#171b24",
        "state_listening": "#22c55e",
        "state_recording": "#38bdf8",
        "state_thinking": "#a78bfa",
        "state_executing": "#f59e0b",
        "state_speaking": "#2dd4bf",
        "state_confirming": "#eab308",
        "state_paused": "#71717a",
        "state_error": "#ef4444",
    },
}


def _mix_hex(hex_a: str, hex_b: str, t: float) -> str:
    """Mezcla dos colores hexadecimales (t=0 -> a, t=1 -> b)."""
    try:
        a = hex_a.lstrip("#")
        b = hex_b.lstrip("#")
        ra, ga, ba = int(a[0:2], 16), int(a[2:4], 16), int(a[4:6], 16)
        rb, gb, bb = int(b[0:2], 16), int(b[2:4], 16), int(b[4:6], 16)
        r = max(0, min(255, int(ra + (rb - ra) * t)))
        g = max(0, min(255, int(ga + (gb - ga) * t)))
        bl = max(0, min(255, int(ba + (bb - ba) * t)))
        return f"#{r:02x}{g:02x}{bl:02x}"
    except Exception:
        return hex_a


def _apply_theme_palette(theme: Optional[ThemeConfig]) -> None:
    """Actualiza la paleta global de la ventana a partir de ThemeConfig."""
    global BG_CANVAS, BG_SIDEBAR, BG_SURFACE, BG_ELEVATED, BG_HOVER, BG_INPUT
    global BORDER, BORDER_FOCUS, ACCENT, ACCENT_BRIGHT, ACCENT_HOVER, ACCENT_SOFT, ACCENT_TEXT
    global GREEN, VIOLET, BLUE_INFO, RED

    if theme is None:
        return
    BG_CANVAS = theme.bg_main or "#090b10"
    BG_SIDEBAR = theme.bg_surface or "#0e1118"
    BG_SURFACE = theme.bg_card or "#141822"
    BG_ELEVATED = _mix_hex(BG_SURFACE, "#ffffff", 0.06)
    BG_HOVER = _mix_hex(BG_SURFACE, "#ffffff", 0.13)
    BG_INPUT = _mix_hex(BG_CANVAS, BG_SIDEBAR, 0.45)
    BORDER = _mix_hex(BG_SURFACE, "#ffffff", 0.12)

    ACCENT = theme.accent or "#f59e0b"
    BORDER_FOCUS = _mix_hex(ACCENT, BG_CANVAS, 0.15)
    ACCENT_BRIGHT = _mix_hex(ACCENT, "#ffffff", 0.22)
    ACCENT_HOVER = _mix_hex(ACCENT, "#000000", 0.16)
    ACCENT_SOFT = _mix_hex(BG_CANVAS, ACCENT, 0.18)
    ACCENT_TEXT = _mix_hex(ACCENT, "#ffffff", 0.40)

    GREEN = theme.state_listening or "#22c55e"
    BLUE_INFO = theme.state_recording or "#0ea5e9"
    VIOLET = theme.state_thinking or "#a855f7"
    RED = theme.state_error or "#ef4444"


def _set_windows_app_id(app_id: str = "Jarvis.Agent.Studio.1") -> None:
    """Asigna un AppUserModelID propio para que Windows 11 muestre el ícono mandala y no el de Python en la barra de tareas."""
    try:
        import ctypes
        from ctypes import wintypes

        fn = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [wintypes.LPCWSTR]
        fn.restype = ctypes.c_long
        fn(app_id)
    except Exception as exc:
        logger.debug("SetCurrentProcessExplicitAppUserModelID falló: %s", exc)


_HICON_CACHE: dict[str, tuple[float, int, int]] = {}


def _hex_to_colorref(hex_color: str) -> int:
    """Convierte #RRGGBB a COLORREF Win32 (0x00BBGGRR)."""
    s = (hex_color or "#090b10").lstrip("#")
    if len(s) != 6:
        return 0x00100B09
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def _get_root_hwnd(window: tk.Misc) -> int:
    import ctypes
    from ctypes import wintypes

    wid = int(window.winfo_id())
    if not wid:
        window.update_idletasks()
        wid = int(window.winfo_id())
    user32 = ctypes.windll.user32
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    GA_ROOT = 2
    hwnd = user32.GetAncestor(wid, GA_ROOT)
    return int(hwnd) if hwnd else (int(user32.GetParent(wid)) or wid)


def _set_window_aumid_properties(
    hwnd: int,
    app_id: str,
    icon_resource: str,
    display_name: str,
) -> bool:
    """Establece PKEY_AppUserModel_ID / RelaunchIconResource / RelaunchDisplayName vía SHGetPropertyStoreForWindow."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [
                ("vt", wintypes.USHORT),
                ("wReserved1", wintypes.WORD),
                ("wReserved2", wintypes.WORD),
                ("wReserved3", wintypes.WORD),
                ("pwszVal", wintypes.LPWSTR),
                ("pad", ctypes.c_void_p),
            ]

        # IID_IPropertyStore = {886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}
        iid_ps = GUID(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
        # fmtid AppUserModel = {9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}
        fmtid_aumid = GUID(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3))
        pkey_id = PROPERTYKEY(fmtid_aumid, 5)
        pkey_icon = PROPERTYKEY(fmtid_aumid, 3)
        pkey_name = PROPERTYKEY(fmtid_aumid, 4)

        shell32 = ctypes.windll.shell32
        shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long

        ps_ptr = ctypes.c_void_p()
        hr = shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid_ps), ctypes.byref(ps_ptr))
        if hr != 0 or not ps_ptr.value:
            return False

        vtbl = ctypes.cast(ctypes.cast(ps_ptr, ctypes.POINTER(ctypes.c_void_p)).contents, ctypes.POINTER(ctypes.c_void_p))
        # IPropertyStore: 0=QI, 1=AddRef, 2=Release, 3=GetCount, 4=GetAt, 5=GetValue, 6=SetValue, 7=Commit
        SetValueProto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))
        CommitProto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        ReleaseProto = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)

        set_val = SetValueProto(vtbl[6])
        commit = CommitProto(vtbl[7])
        release = ReleaseProto(vtbl[2])

        VT_LPWSTR = 31
        for key, text in ((pkey_id, app_id), (pkey_icon, icon_resource), (pkey_name, display_name)):
            pv = PROPVARIANT()
            pv.vt = VT_LPWSTR
            pv.pwszVal = text
            set_val(ps_ptr, ctypes.byref(key), ctypes.byref(pv))
        commit(ps_ptr)
        release(ps_ptr)
        return True
    except Exception as exc:
        logger.debug("SHGetPropertyStoreForWindow falló: %s", exc)
        return False


def _apply_windows_taskbar_icon(
    window: tk.Misc,
    ico_path: Path,
    app_id: str = "Jarvis.Agent.Studio.1",
    display_name: str = "Jarvis Studio",
) -> None:
    """Fuerza WM_SETICON, GCLP_HICON y PropertyStore AUMID en Windows 11 (64 bits seguro)."""
    if not ico_path.exists():
        return
    try:
        import ctypes
        from ctypes import wintypes

        root_hwnd = _get_root_hwnd(window)
        inner_hwnd = int(window.winfo_id())
        targets = [root_hwnd]
        if inner_hwnd != root_hwnd:
            targets.append(inner_hwnd)

        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        GCLP_HICON = -14
        GCLP_HICONSM = -34

        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = ctypes.c_void_p

        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL

        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        set_class_ptr = getattr(user32, "SetClassLongPtrW", user32.SetClassLongW)
        set_class_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_class_ptr.restype = ctypes.c_void_p

        ico_key = str(ico_path)
        try:
            ico_mtime = ico_path.stat().st_mtime
        except OSError:
            ico_mtime = 0.0
        cached = _HICON_CACHE.get(ico_key)
        if cached and cached[0] == ico_mtime:
            hicon_big, hicon_small = cached[1], cached[2]
        else:
            if cached:
                for old_h in (cached[1], cached[2]):
                    if old_h:
                        try:
                            user32.DestroyIcon(wintypes.HICON(old_h))
                        except Exception:
                            pass
            hicon_big = int(user32.LoadImageW(None, ico_key, IMAGE_ICON, 48, 48, LR_LOADFROMFILE) or 0)
            hicon_small = int(user32.LoadImageW(None, ico_key, IMAGE_ICON, 16, 16, LR_LOADFROMFILE) or 0)
            _HICON_CACHE[ico_key] = (ico_mtime, hicon_big, hicon_small)

        for hwnd in targets:
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
                set_class_ptr(hwnd, GCLP_HICON, ctypes.c_void_p(hicon_big))
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
                set_class_ptr(hwnd, GCLP_HICONSM, ctypes.c_void_p(hicon_small))

        _set_window_aumid_properties(root_hwnd, app_id, f"{ico_path},0", display_name)
    except Exception as exc:
        logger.debug("_apply_windows_taskbar_icon falló: %s", exc)


class _HoverTooltip:
    """Pequeño menú contextual / tooltip oscuro que aparece al pasar el mouse por encima."""

    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = 180) -> None:
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self._after_id: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: Any = None) -> None:
        self._cancel()
        self._after_id = self.widget.after(self.delay_ms, self._show)

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self) -> None:
        self._after_id = None
        if self._tip is not None or not self.widget.winfo_exists():
            return
        try:
            x = self.widget.winfo_rootx() + 18
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            screen_w = self.widget.winfo_screenwidth()
            if x + 280 > screen_w:
                x = max(12, screen_w - 295)
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg=BORDER_FOCUS)
            inner = tk.Frame(tip, bg=BG_INPUT, padx=10, pady=7)
            inner.pack(padx=1, pady=1)
            tk.Label(
                inner,
                text=self.text,
                bg=BG_INPUT,
                fg=FG_PRIMARY,
                font=("Segoe UI", 8),
                justify=tk.LEFT,
                wraplength=260,
            ).pack()
            tip.wm_geometry(f"+{x}+{y}")
            _apply_dark_titlebar(tip, round_small=True)
            self._tip = tip
        except Exception:
            self._tip = None

    def _hide(self, _event: Any = None) -> None:
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def _make_info_badge(parent: tk.Misc, tooltip_text: str, bg: Optional[str] = None) -> tk.Label:
    """Pequeño ícono (i) interactivo con tooltip al pasar el mouse por encima."""
    resolved_bg = BG_SURFACE if bg is None else bg
    lbl = tk.Label(
        parent,
        text="ⓘ",
        bg=resolved_bg,
        fg=FG_MUTED,
        font=("Segoe UI", 8, "bold"),
        cursor="question_arrow",
        padx=2,
    )
    lbl.bind("<Enter>", lambda _e: lbl.config(fg=ACCENT_BRIGHT), add="+")
    lbl.bind("<Leave>", lambda _e: lbl.config(fg=FG_MUTED), add="+")
    _HoverTooltip(lbl, tooltip_text)
    return lbl


def _enable_dpi_awareness() -> None:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _draw_rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: int = 9,
    fill: str = "",
    outline: str = "",
    width: int = 1,
) -> int:
    """Dibuja un rectángulo redondeado continuo y exacto (sin cortes en esquinas ni desfases en HiDPI)."""
    import math

    w = max(2.0, x2 - x1)
    h = max(2.0, y2 - y1)
    r = max(1.0, min(float(radius), w / 2.0 - 0.5, h / 2.0 - 0.5))
    steps = 10
    pts: list[float] = []
    corners = [
        (x2 - r, y1 + r, -math.pi / 2.0, 0.0),
        (x2 - r, y2 - r, 0.0, math.pi / 2.0),
        (x1 + r, y2 - r, math.pi / 2.0, math.pi),
        (x1 + r, y1 + r, math.pi, 3.0 * math.pi / 2.0),
    ]
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            ang = a0 + (a1 - a0) * (i / float(steps))
            pts.append(cx + r * math.cos(ang))
            pts.append(cy + r * math.sin(ang))

    return canvas.create_polygon(
        pts,
        fill=fill,
        outline=outline if (outline and width > 0) else "",
        width=width if (outline and width > 0) else 0,
        smooth=False,
        joinstyle=tk.ROUND,
    )


class _RoundedButton(tk.Canvas):
    """Botón redondeado moderno compatible con .config/.cget, estados DISABLED y controles táctiles."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Optional[Callable[[], Any]] = None,
        bg: Optional[str] = None,
        fg: Optional[str] = None,
        hover_bg: Optional[str] = None,
        border_color: Optional[str] = None,
        parent_bg: Optional[str] = None,
        font: tuple[Any, ...] = ("Segoe UI", 8, "bold"),
        padx: int = 11,
        pady: int = 6,
        radius: int = 8,
    ) -> None:
        import tkinter.font as tkfont

        p_bg = parent_bg
        if p_bg is None:
            try:
                p_bg = str(parent.cget("bg"))
            except Exception:
                p_bg = BG_SURFACE
        self._btn_bg = BG_ELEVATED if bg is None else bg
        self._btn_fg = FG_PRIMARY if fg is None else fg
        self._hover_bg = BG_HOVER if hover_bg is None else hover_bg
        self._border_col = BORDER if border_color is None else border_color
        self._text = text
        self._command = command
        self._font = font
        self._padx = padx
        self._pady = pady
        self._radius = radius
        self._state = tk.NORMAL
        self._hovered = False
        self._pressed = False
        self._hover_t = 0.0
        self._hover_job: Optional[str] = None

        f_obj = tkfont.Font(font=font)
        req_w = max(30, f_obj.measure(text) + padx * 2 + 4)
        req_h = max(24, f_obj.metrics("linespace") + pady * 2 + 2)

        super().__init__(
            parent,
            width=req_w,
            height=req_h,
            bg=p_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _update_req_size(self) -> None:
        import tkinter.font as tkfont

        f_obj = tkfont.Font(font=self._font)
        req_w = max(30, f_obj.measure(self._text) + self._padx * 2 + 4)
        req_h = max(24, f_obj.metrics("linespace") + self._pady * 2 + 2)
        super().configure(width=req_w, height=req_h)

    def _animate_hover(self) -> None:
        self._hover_job = None
        if not self.winfo_exists():
            return
        target = 1.0 if (self._hovered and self._state != tk.DISABLED) else 0.0
        diff = target - self._hover_t
        if abs(diff) < 0.06:
            self._hover_t = target
            self._redraw()
            return
        self._hover_t += diff * 0.36
        self._redraw()
        self._hover_job = self.after(16, self._animate_hover)

    def _on_enter(self, _e: Any = None) -> None:
        if self._state != tk.DISABLED:
            self._hovered = True
            if self._hover_job is None:
                self._animate_hover()

    def _on_leave(self, _e: Any = None) -> None:
        self._hovered = False
        self._pressed = False
        if self._hover_job is None:
            self._animate_hover()

    def _on_press(self, _e: Any = None) -> None:
        if self._state != tk.DISABLED:
            self._pressed = True
            self._redraw()

    def _on_release(self, e: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if self._state == tk.DISABLED or not was_pressed:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            if self._command is not None:
                self._command()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(12, self.winfo_width())
        h = max(12, self.winfo_height())
        if self._state == tk.DISABLED:
            fill = _mix_hex(BG_CANVAS, BG_SURFACE, 0.5)
            border = _mix_hex(BG_CANVAS, BORDER, 0.55)
            fg = FG_MUTED
            y_off = 0.0
        else:
            ht = max(0.0, min(1.0, self._hover_t))
            base_fill = _mix_hex(self._btn_bg, self._hover_bg, ht)
            fill = _mix_hex(base_fill, "#ffffff", 0.10) if self._pressed else base_fill
            border = _mix_hex(self._border_col, BORDER_FOCUS, ht)
            fg = self._btn_fg
            y_off = 0.8 if self._pressed else 0.0
        inset = 1.6 if self._pressed else 1.0
        _draw_rounded_rect(self, inset, inset, w - 1 - inset, h - 1 - inset, radius=self._radius, fill=fill, outline=border, width=1)
        self.create_text(w / 2.0, h / 2.0 + y_off, text=self._text, fill=fg, font=self._font)

    def configure(self, cnf: Any = None, **kw: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        need_resize = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            need_resize = True
        if "state" in kw:
            self._state = str(kw.pop("state"))
            super().configure(cursor="arrow" if self._state == tk.DISABLED else "hand2")
            if self._state == tk.DISABLED:
                self._hovered = False
                self._pressed = False
        if "command" in kw:
            self._command = kw.pop("command")
        if "bg" in kw:
            self._btn_bg = str(kw.pop("bg"))
        if "fg" in kw:
            self._btn_fg = str(kw.pop("fg"))
        if "hover_bg" in kw:
            self._hover_bg = str(kw.pop("hover_bg"))
        if "border_color" in kw:
            self._border_col = str(kw.pop("border_color"))
        if "highlightbackground" in kw:
            self._border_col = str(kw.pop("highlightbackground"))
        if kw:
            res = super().configure(**kw)
        else:
            res = None
        if need_resize:
            self._update_req_size()
        self._redraw()
        return res

    config = configure

    def cget(self, key: str) -> Any:  # type: ignore[override]
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        if key == "bg":
            return self._btn_bg
        if key == "fg":
            return self._btn_fg
        return super().cget(key)


class _RoundedPill(tk.Canvas):
    """Píldora/badge con bordes circulares completos."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        bg: Optional[str] = None,
        fg: Optional[str] = None,
        parent_bg: Optional[str] = None,
        font: tuple[Any, ...] = ("Segoe UI", 8, "bold"),
        padx: int = 10,
        pady: int = 4,
    ) -> None:
        import tkinter.font as tkfont

        p_bg = parent_bg
        if p_bg is None:
            try:
                p_bg = str(parent.cget("bg"))
            except Exception:
                p_bg = BG_SURFACE
        self._pill_bg = BG_ELEVATED if bg is None else bg
        self._pill_fg = FG_SECONDARY if fg is None else fg
        self._border_col = BORDER
        self._text = text
        self._font = font
        self._padx = padx
        self._pady = pady

        f_obj = tkfont.Font(font=font)
        w = max(24, f_obj.measure(text) + padx * 2 + 4)
        h = max(22, f_obj.metrics("linespace") + pady * 2)
        super().__init__(parent, width=w, height=h, bg=p_bg, highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda _e: self._redraw())

    def _redraw(self) -> None:
        self.delete("all")
        w = max(12, self.winfo_width())
        h = max(12, self.winfo_height())
        _draw_rounded_rect(self, 1, 1, w - 2, h - 2, radius=max(8, h // 2), fill=self._pill_bg, outline=self._border_col, width=1)
        self.create_text(w / 2.0, h / 2.0, text=self._text, fill=self._pill_fg, font=self._font)

    def configure(self, cnf: Any = None, **kw: Any) -> Any:  # type: ignore[override]
        import tkinter.font as tkfont

        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        resized = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            resized = True
        if "bg" in kw:
            self._pill_bg = str(kw.pop("bg"))
        if "fg" in kw:
            self._pill_fg = str(kw.pop("fg"))
        if "border_color" in kw:
            self._border_col = str(kw.pop("border_color"))
        res = super().configure(**kw) if kw else None
        if resized:
            f_obj = tkfont.Font(font=self._font)
            w = max(24, f_obj.measure(self._text) + self._padx * 2 + 4)
            h = max(22, f_obj.metrics("linespace") + self._pady * 2)
            super().configure(width=w, height=h)
        self._redraw()
        return res

    config = configure


class _RoundedCard(tk.Canvas):
    """Contenedor redondeado autoajustable en altura para tarjetas y bloques."""

    def __init__(
        self,
        parent: tk.Misc,
        bg: Optional[str] = None,
        parent_bg: Optional[str] = None,
        border_color: Optional[str] = None,
        radius: int = 11,
        pad: int = 2,
        expand_height: bool = False,
    ) -> None:
        p_bg = parent_bg
        if p_bg is None:
            try:
                p_bg = str(parent.cget("bg"))
            except Exception:
                p_bg = BG_SIDEBAR
        self._card_bg = BG_SURFACE if bg is None else bg
        self._border_col = BORDER if border_color is None else border_color
        self._radius = radius
        self._pad = pad
        self._expand_height = bool(expand_height)
        # Margen interior seguro para que las esquinas rectas de self.body JAMÁS pisen el borde redondeado
        self._inset = max(pad + 2, int(round(radius * 0.36)) + 2)
        super().__init__(parent, bg=p_bg, highlightthickness=0, bd=0, height=36)
        self.body = tk.Frame(self, bg=self._card_bg)
        self._win_id = self.create_window((self._inset, self._inset), window=self.body, anchor="nw")
        self.bind("<Configure>", self._on_canvas_cfg)
        self.body.bind("<Configure>", self._on_body_cfg)

    def set_border_color(self, col: str) -> None:
        self._border_col = col
        self._redraw()

    def _on_body_cfg(self, _e: Any = None) -> None:
        if not self._expand_height:
            target_h = max(36, self.body.winfo_reqheight() + self._inset * 2)
            if abs(self.winfo_reqheight() - target_h) > 1 or abs(self.winfo_height() - target_h) > 2:
                super().configure(height=target_h)
        self._redraw()

    def _on_canvas_cfg(self, e: tk.Event) -> None:
        inner_w = max(10, e.width - self._inset * 2)
        if self._expand_height:
            inner_h = max(10, e.height - self._inset * 2)
            self.itemconfigure(self._win_id, width=inner_w, height=inner_h)
        else:
            self.itemconfigure(self._win_id, width=inner_w)
        self._redraw()

    def _redraw(self) -> None:
        self.delete("bg_shape")
        w = max(16, self.winfo_width())
        h = max(16, self.winfo_height())
        # Crear capa temporal y bajarla detrás del frame embebido
        before_items = set(self.find_all())
        _draw_rounded_rect(self, 1, 1, w - 2, h - 2, radius=self._radius, fill=self._card_bg, outline=self._border_col, width=1)
        for item in set(self.find_all()) - before_items:
            self.addtag_withtag("bg_shape", item)
            self.tag_lower(item)


def _apply_dark_titlebar(window: tk.Misc, round_small: bool = False) -> None:
    """Activa barra de título oscura, esquinas redondeadas nativas y borde oscuro en Windows 11 (x64 seguro)."""
    def _apply() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            if not window.winfo_exists():
                return
            hwnd = _get_root_hwnd(window)
            if not hwnd:
                return
            dwmapi = ctypes.windll.dwmapi
            if not getattr(dwmapi.DwmSetWindowAttribute, "_argtypes_set", False):
                dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
                dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
                dwmapi.DwmSetWindowAttribute._argtypes_set = True  # type: ignore[attr-defined]
            dark = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
            corner = ctypes.c_int(3 if round_small else 2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
            border_col = ctypes.c_int(_hex_to_colorref(BORDER))
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))
            caption_col = ctypes.c_int(_hex_to_colorref(BG_SURFACE))
            dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_col), ctypes.sizeof(caption_col))
        except Exception:
            pass

    _apply()
    for delay in (60, 220):
        try:
            window.after(delay, _apply)
        except Exception:
            pass


class _ModernSlider(tk.Frame):
    """Slider redondeado apto para mouse y pantalla táctil con badge numérico."""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.DoubleVar,
        from_: float = 0.0,
        to: float = 1.0,
        resolution: float = 0.05,
        fmt: str = "{:.2f}",
        bg: Optional[str] = None,
        height: int = 28,
    ) -> None:
        resolved_bg = BG_SURFACE if bg is None else bg
        super().__init__(parent, bg=resolved_bg)
        self.var = variable
        self.from_ = float(from_)
        self.to = float(to)
        self.resolution = float(resolution)
        self.fmt = fmt
        self._bg = resolved_bg
        self._pad_x = 10
        self._height = height
        self._enabled = True

        self.val_lbl = _RoundedPill(
            self,
            text=fmt.format(self._clamp(float(variable.get()))),
            bg=BG_INPUT,
            fg=ACCENT_TEXT,
            parent_bg=resolved_bg,
            font=("Consolas", 8, "bold"),
            padx=8,
            pady=3,
        )
        self.val_lbl.pack(side=tk.RIGHT, padx=(8, 0))

        self.canvas = tk.Canvas(
            self,
            width=100,
            height=height,
            bg=resolved_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.canvas.bind("<Configure>", lambda _e: self._draw())
        self.canvas.bind("<Button-1>", self._on_pointer)
        self.canvas.bind("<B1-Motion>", self._on_pointer)
        self.var.trace_add("write", lambda *_: self._sync_value())

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.canvas.config(cursor="hand2" if self._enabled else "arrow")
        self._draw()

    def _sync_value(self) -> None:
        try:
            val = self._clamp(float(self.var.get()))
        except Exception:
            val = self.from_
        self.val_lbl.config(text=self.fmt.format(val), fg=ACCENT_TEXT if self._enabled else FG_MUTED)
        self._draw()

    def _clamp(self, v: float) -> float:
        return max(self.from_, min(self.to, v))

    def _on_pointer(self, event: tk.Event) -> None:
        if not self._enabled:
            return
        w = max(1, self.canvas.winfo_width() - 2 * self._pad_x)
        ratio = max(0.0, min(1.0, (event.x - self._pad_x) / float(w)))
        raw = self.from_ + ratio * (self.to - self.from_)
        stepped = round(raw / self.resolution) * self.resolution
        val = self._clamp(round(stepped, 4))
        self.var.set(val)
        self._draw()

    def _draw(self) -> None:
        c = self.canvas
        c.delete("all")
        width = c.winfo_width()
        if width < 20:
            return
        cy = self._height / 2.0
        x0 = self._pad_x
        x1 = width - self._pad_x
        try:
            val = self._clamp(float(self.var.get()))
        except Exception:
            val = self.from_
        ratio = (val - self.from_) / max(1e-6, (self.to - self.from_))
        tx = x0 + ratio * (x1 - x0)

        c.create_line(x0, cy, x1, cy, fill=BORDER, width=5, capstyle=tk.ROUND)
        if tx > x0:
            c.create_line(x0, cy, tx, cy, fill=ACCENT if self._enabled else FG_MUTED, width=5, capstyle=tk.ROUND)
        r = 7
        c.create_oval(
            tx - r,
            cy - r,
            tx + r,
            cy + r,
            fill=ACCENT_BRIGHT if self._enabled else FG_MUTED,
            outline=BG_CANVAS,
            width=2,
        )
        self.val_lbl.config(text=self.fmt.format(val), fg=ACCENT_TEXT if self._enabled else FG_MUTED)


class _ModernToggle(tk.Frame):
    """Interruptor pill redondeado ON/OFF apto para pantalla táctil y con soporte de estado desactivado."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
        bg: Optional[str] = None,
        fg: Optional[str] = None,
        font: tuple[Any, ...] = ("Segoe UI", 8),
        wrap: bool = False,
    ) -> None:
        resolved_bg = BG_SURFACE if bg is None else bg
        resolved_fg = FG_SECONDARY if fg is None else fg
        super().__init__(parent, bg=resolved_bg, cursor="hand2")
        self.var = variable
        self.command = command
        self._bg = resolved_bg
        self._base_fg = resolved_fg
        self._base_text = text
        self._wrap = bool(wrap)
        self._enabled = True
        self._anim_t: float = 1.0 if bool(variable.get()) else 0.0
        self._anim_job: Optional[str] = None

        self.canvas = tk.Canvas(self, width=38, height=20, bg=resolved_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack(side=tk.LEFT, padx=(0, 7))
        self.label = tk.Label(
            self,
            text=text,
            bg=resolved_bg,
            fg=resolved_fg,
            font=font,
            cursor="hand2",
            justify=tk.LEFT,
            anchor="w",
        )
        if self._wrap:
            self.label.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.bind(
                "<Configure>",
                lambda e: self.label.configure(wraplength=max(110, e.width - 48)) if e.width >= 90 else None,
                add="+",
            )
        else:
            self.label.pack(side=tk.LEFT)

        for w in (self, self.canvas, self.label):
            w.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", lambda *_: self._start_switch_anim())
        self._draw()

    def _start_switch_anim(self) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        self._step_switch_anim()

    def _step_switch_anim(self) -> None:
        self._anim_job = None
        if not self.winfo_exists():
            return
        target = 1.0 if (bool(self.var.get()) and self._enabled) else 0.0
        diff = target - self._anim_t
        if abs(diff) < 0.04:
            self._anim_t = target
            self._draw()
            return
        # Easing elástico suave (estilo iOS / Material 3)
        self._anim_t += diff * 0.34
        self._draw()
        self._anim_job = self.after(15, self._step_switch_anim)

    def set_enabled(self, enabled: bool, disabled_note: str = " (No compatible)") -> None:
        self._enabled = bool(enabled)
        cur = "hand2" if self._enabled else "arrow"
        for w in (self, self.canvas, self.label):
            w.config(cursor=cur)
        if self._enabled:
            self.label.config(text=self._base_text, fg=self._base_fg)
        else:
            if bool(self.var.get()):
                self.var.set(False)
            self.label.config(text=f"{self._base_text}{disabled_note}", fg=FG_MUTED)
        self._draw()

    def _toggle(self, _event: tk.Event) -> None:
        if not self._enabled:
            return
        self.var.set(not bool(self.var.get()))
        if self.command is not None:
            self.command()

    def _draw(self) -> None:
        c = self.canvas
        c.delete("all")
        t = max(0.0, min(1.0, self._anim_t))
        if not self._enabled:
            track_col = _mix_hex(BG_CANVAS, BG_SURFACE, 0.5)
            outline_col = _mix_hex(BG_CANVAS, BORDER, 0.5)
            knob_col = _mix_hex(BG_CANVAS, FG_MUTED, 0.55)
            kx = 4.0
            kw = 12.0
        else:
            import math

            track_col = _mix_hex(BG_ELEVATED, ACCENT, t)
            outline_col = _mix_hex(BORDER, ACCENT_HOVER, t)
            knob_col = _mix_hex(FG_MUTED, "#ffffff", t)
            # Estiramiento líquido sutil en mitad del recorrido (squish/stretch)
            stretch = 2.8 * math.sin(math.pi * t)
            kw = 12.0 + stretch
            kx = 4.0 + (20.0 - 4.0) * t - stretch * 0.5
        _draw_rounded_rect(c, 1, 2, 36, 18, radius=8, fill=track_col, outline=outline_col, width=1)
        c.create_oval(kx, 4, kx + kw, 16, fill=knob_col, outline="")


class _DarkModal(tk.Toplevel):
    """Ventana emergente modal oscura con animación fluida de paneo + difuminado (fade-in / fade-out)."""

    def __init__(self, parent: tk.Tk, title: str, width: int = 680, height: int = 560) -> None:
        super().__init__(parent)
        self._closing_anim = False
        self.title(title)
        self.configure(bg=BG_CANVAS)
        self.transient(parent)
        self.resizable(True, True)

        parent.update_idletasks()
        sw = max(800, parent.winfo_screenwidth())
        sh = max(600, parent.winfo_screenheight())
        fit_w = min(width, sw - 40)
        fit_h = min(height, sh - 76)
        x = max(16, min(sw - fit_w - 16, parent.winfo_rootx() + (parent.winfo_width() - fit_w) // 2))
        y = max(16, min(sh - fit_h - 52, parent.winfo_rooty() + (parent.winfo_height() - fit_h) // 2))
        self._target_geom = (fit_w, fit_h, x, y)
        self.minsize(min(420, fit_w), min(300, fit_h))

        animate_open = bool(parent.winfo_ismapped())
        if animate_open:
            try:
                self.attributes("-alpha", 0.0)
                self.geometry(f"{fit_w}x{fit_h}+{x}+{y + 22}")
            except Exception:
                self.geometry(f"{fit_w}x{fit_h}+{x}+{y}")
                animate_open = False
        else:
            self.geometry(f"{fit_w}x{fit_h}+{x}+{y}")

        ico_path = ensure_themed_icon_file(ACCENT)
        if not ico_path.exists():
            ico_path = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_mandala.ico"
        if not ico_path.exists():
            ico_path = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_chat.ico"
        if ico_path.exists():
            try:
                self.iconbitmap(str(ico_path))
                _apply_windows_taskbar_icon(self, ico_path)
            except Exception:
                pass
        _apply_dark_titlebar(self)
        self.protocol("WM_DELETE_WINDOW", self.close_animated)
        self.bind("<Escape>", lambda _e: self.close_animated())
        self.grab_set()
        self.focus_set()
        if animate_open:
            # Iniciar tras completar la construcción de los widgets hijos para que el paneo+difuminado sea 100% fluido
            self.after(18, self._start_open_anim)

    def _start_open_anim(self) -> None:
        if self._closing_anim or not self.winfo_exists():
            return
        t0 = time.monotonic()
        dur = 0.24
        fw, fh, tx, ty = self._target_geom

        def _step() -> None:
            if self._closing_anim or not self.winfo_exists():
                return
            t = min(1.0, (time.monotonic() - t0) / dur)
            ease = 1.0 - (1.0 - t) ** 3
            cur_y = round(ty + 22 * (1.0 - ease))
            try:
                self.attributes("-alpha", round(ease, 3))
                self.geometry(f"{fw}x{fh}+{tx}+{cur_y}")
            except Exception:
                return
            if t < 1.0:
                self.after(12, _step)
            else:
                _apply_dark_titlebar(self)

        _step()

    def close_animated(self) -> None:
        if self._closing_anim or not self.winfo_exists():
            return
        if not self.winfo_ismapped():
            super().destroy()
            return
        self._closing_anim = True
        try:
            self.grab_release()
        except Exception:
            pass
        x0, y0 = self.winfo_x(), self.winfo_y()
        w0, h0 = self.winfo_width(), self.winfo_height()
        t0 = time.monotonic()
        dur = 0.18

        def _step_out() -> None:
            if not self.winfo_exists():
                return
            t = min(1.0, (time.monotonic() - t0) / dur)
            ease = t * t
            try:
                self.attributes("-alpha", round(max(0.0, 1.0 - ease), 3))
                self.geometry(f"{w0}x{h0}+{x0}+{round(y0 + 16 * ease)}")
            except Exception:
                super(_DarkModal, self).destroy()
                return
            if t < 1.0:
                self.after(12, _step_out)
            else:
                super(_DarkModal, self).destroy()

        _step_out()


class JarvisChatWindow:
    """Interfaz Studio moderna de chat, consola inferior y centro de control local."""

    def __init__(
        self,
        app: JarvisApplication,
        config_path: Optional[str | Path] = None,
        unified_mode: bool = False,
    ) -> None:
        self.app = app
        self.config_path = config_path
        self.unified_mode = bool(unified_mode)
        self._force_quitting = False
        self._show_sig_file = PROJECT_ROOT / "data" / ".show_panel_signal"
        self._last_show_sig_mtime: float = 0.0
        try:
            if self._show_sig_file.exists():
                self._last_show_sig_mtime = self._show_sig_file.stat().st_mtime
        except Exception:
            pass
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._voice_active = False
        self._panel_visible = bool(getattr(app.config.ui, "panel_visible", True))
        self._console_visible = bool(getattr(app.config.ui, "console_visible", True))
        self._show_thinking = bool(getattr(app.config.ui, "chat_show_thinking", False))
        self._speaker_save_job: Optional[str] = None
        self._layout_save_job: Optional[str] = None
        self._resp_layout_job: Optional[str] = None
        self._layout_restored: bool = False
        self._last_normal_geom: Optional[tuple[int, int, int, int]] = None
        self._last_hdr_tier: str = ""
        self._last_chat_tier: str = ""
        self._last_panel_tier: str = ""
        self._last_panel_wrap_w: int = 0
        self._audio_inputs: list[dict[str, Any]] = []
        self._audio_outputs: list[dict[str, Any]] = []
        self._installed_models: list[dict[str, Any]] = []
        self._running_models: list[dict[str, Any]] = []
        self._skill_items: list[dict[str, Any]] = []
        self._gem_items: list[dict[str, str]] = []
        self._logo_photo = None
        self._taskbar_photo = None
        self._pending_attachments: list[str] = []
        self._current_caps: ModelCapabilities = ModelCapabilities()
        self._chat_font_size: int = 10
        self._dnd_target: Optional[Win32DropTarget] = None
        self._speak_var_val = bool(app.config.ui.chat_speak_replies)
        self._latest_update_info: Optional[UpdateInfo] = None
        self._checking_updates: bool = False
        self._chat_messages: list[dict[str, str]] = []
        self._streaming_lbl: Optional[Any] = None
        self._streaming_hdr_lbl: Optional[Any] = None
        self._streaming_bubble: Optional[Any] = None
        self._streaming_text: str = ""
        self._streaming_active: bool = False
        self._chat_bubbles_visible: bool = bool(getattr(app.config.ui, "chat_bubbles_visible", True))
        self._chat_alpha: float = 1.0 if self._chat_bubbles_visible else 0.0
        self._chat_pan_y: float = 0.0 if self._chat_bubbles_visible else 26.0
        self._chat_fade_job: Optional[str] = None
        self._entry_offset_y: float = 0.0
        self._entry_alpha: float = 1.0
        self._entry_anim_job: Optional[str] = None
        self._panel_animating: bool = False
        self._console_animating: bool = False
        self._saved_panel_w: int = max(270, int(getattr(app.config.ui, "panel_width", 404) or 404))
        self._last_panel_snap: Optional[Any] = None
        self._panel_veil_photo: Optional[Any] = None
        self._saved_console_h: int = max(85, int(getattr(app.config.ui, "console_height", 138) or 138))
        self._last_console_snap: Optional[Any] = None
        self._console_veil_photo: Optional[Any] = None
        self._mandala: Optional[NeuralMandalaVisualizer] = None
        self._mandala_job: Optional[str] = None
        self._content_bottom_y: int = 80
        self._hotkeys: Optional[GlobalHotkeyManager] = None
        self._orb: Optional[FloatingOrbWidget] = None
        # Cola persistente de descargas de voces en segundo plano (no se cancela al cerrar el modal con X)
        self._voice_dl_lock = threading.Lock()
        self._voice_dl_queue: list[VoiceCatalogItem] = []
        self._voice_dl_active_id: Optional[str] = None
        self._voice_dl_active_label: str = ""
        self._voice_dl_running: bool = False
        self._voice_dl_msg: str = "Listo para instalar, activar o desinstalar cualquier voz."
        self._voice_dl_pct: float = 0.0
        self._voice_dl_ui_cb: Optional[Callable[[bool], None]] = None
        # Estado persistente de descarga de modelos Ollama (soporta cancelar y continuar en segundo plano)
        self._model_pull_lock = threading.Lock()
        self._model_pull_active_tag: str = ""
        self._model_pull_pct: Optional[int] = None
        self._model_pull_msg: str = "Selecciona 'Descargar' en cualquier tarjeta o escribe un tag arriba para ver el progreso en vivo."
        self._model_pull_msg_fg: str = ""
        self._model_pull_cancel_ev: Optional[threading.Event] = None
        self._model_pull_ui_cb: Optional[Callable[[bool], None]] = None

        self._stream_flush_job: Optional[str] = None
        self.app.safety.set_callback(self._gui_confirm)

        _apply_theme_palette(getattr(app.config, "theme", None))
        _set_windows_app_id("Jarvis.Agent.Studio.1")
        _enable_dpi_awareness()
        self.root = tk.Tk()
        self._apply_window_identity()
        self.root.minsize(560, 420)
        self._restore_window_geometry()
        self.root.configure(bg=BG_CANVAS)

        # Desplegables de Combobox con tema oscuro uniforme
        self.root.option_add("*TCombobox*Listbox*Background", BG_INPUT)
        self.root.option_add("*TCombobox*Listbox*Foreground", FG_PRIMARY)
        self.root.option_add("*TCombobox*Listbox*selectBackground", ACCENT_SOFT)
        self.root.option_add("*TCombobox*Listbox*selectForeground", ACCENT_TEXT)
        self.root.option_add("*TCombobox*Listbox*Font", ("Segoe UI", 9))
        # Evitar que la rueda del ratón cambie accidentalmente opciones de cualquier Combobox al hacer scroll
        self.root.bind_class("TCombobox", "<MouseWheel>", self._on_combobox_wheel_passthrough)

        self._load_logo_assets()
        _apply_dark_titlebar(self.root)

        self._setup_styles()
        self._build_header()
        self._build_body()
        self._build_statusbar()
        self._populate_controls_from_config()
        self._setup_touch_and_dnd()

        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self._append_welcome_card(
            name=self.assistant_name,
            model=self.app.config.llm.model,
            skills_count=self.app.skills.count(),
            tools_count=len(self.app.registry.list_names()),
            mcp_count=mcp_count,
        )
        self._log_console(
            f"Sesión iniciada • {self.assistant_name} • modelo={self.app.config.llm.model} • "
            f"skills={self.app.skills.count()} • tools={len(self.app.registry.list_names())}",
            "info",
        )
        # Integración en tiempo real con el servicio 24/7 unificado (misma entidad):
        # 1) Logs en vivo (wake word, Voice ID aceptado/rechazado con similitud, STT, TTS/RVC, herramientas, atajos)
        # 2) Transcripción en tiempo real en el chat (usuario y respuesta de la IA por voz)
        # 3) Indicador de estado en la cabecera (escuchando / grabando / pensando / ejecutando / hablando / pausado)
        self._studio_log_handler: Optional[logging.Handler] = None
        self._attach_live_voice_telemetry()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._on_root_configure, add="+")

        def _on_escape(_e: tk.Event) -> None:
            focused = self.root.focus_get()
            if isinstance(focused, ttk.Combobox):
                return
            if self._is_busy or self._voice_active:
                self._cancel_operation()

        self.root.bind("<Escape>", _on_escape)
        self.root.after(80, self._drain_queue)
        self.root.after(90, self._apply_saved_sash_positions)
        self.root.after(180, self._update_bubble_wraplengths)
        self.root.after(200, self._refresh_all_async)
        self.root.after(900, self._check_first_run_hardware_profile)
        self.root.after(2200, lambda: self._check_updates_async(silent=True))
        # Inicializar orbe flotante si el usuario lo dejó activado
        try:
            self._orb = FloatingOrbWidget(
                self.root,
                self.app.state,
                theme=self.app.config.theme,
                on_invoke=lambda: self.root.after(0, self._dictate_once_async),
                on_cancel=lambda: self.root.after(0, self._cancel_operation),
                on_hide=lambda: self.root.after(0, lambda: self.orb_var.set(False) if hasattr(self, "orb_var") else None),
            )
            if getattr(self.app.config.ui, "show_orb", False):
                self._orb.show()
        except Exception:
            pass
        self._last_cancel_sig_mtime: float = 0.0
        try:
            if CANCEL_SIGNAL_FILE.exists():
                self._last_cancel_sig_mtime = CANCEL_SIGNAL_FILE.stat().st_mtime
        except Exception:
            pass
        # Atajo global para cancelar: el servicio 24/7 posee ambos atajos en exclusiva y notifica a Studio vía CANCEL_SIGNAL_FILE
        # Solo usar fallback local en Studio si NO se inició desde --chat ni existe el servicio 24/7
        def _maybe_start_studio_hotkeys() -> None:
            try:
                if "--chat" in sys.argv or not self.root.winfo_exists() or is_bg_voice_mutex_held():
                    return
                self._hotkeys = GlobalHotkeyManager(
                    invoke_combo="",
                    cancel_combo=getattr(self.app.config.ui, "hotkey_cancel", "ctrl+alt+c"),
                    panel_combo=getattr(self.app.config.ui, "hotkey_panel", "ctrl+alt+j"),
                    on_cancel=lambda: self.root.after(0, self._cancel_operation),
                    on_panel=lambda: self.root.after(0, lambda: (self.root.deiconify(), self.root.lift(), self.root.focus_force())),
                )
                self._hotkeys.start()
            except Exception:
                pass

        self.root.after(3000, _maybe_start_studio_hotkeys)
        # Cápsula HUD Piloto + monitor físico Esc×2 / movimiento de ratón
        self._pilot_hud: Optional[PilotHudOverlay] = None
        try:
            self._pilot_hud = PilotHudOverlay(self.root, accent_hex=self.app.config.theme.accent)
            self._pilot_hud.enabled = bool(getattr(self.app.config.ui, "pilot_hud_enabled", True))
            if hasattr(self.app, "pilot_monitor") and self.app.pilot_monitor is not None:
                self.app.pilot_monitor.enabled = self._pilot_hud.enabled
                self.app.pilot_monitor.on_stop = lambda reason: self.root.after(
                    0, lambda: (self._cancel_operation(), self._log_console(f"🛑 {reason}", "warn"))
                )
                self.app.pilot_monitor.start()
        except Exception:
            pass

    @property
    def assistant_name(self) -> str:
        name = getattr(getattr(self.app.config, "identity", None), "name", "") or "Jarvis"
        return name.strip() or "Jarvis"

    def _apply_window_identity(self) -> None:
        self.root.title(f"Asistente de IA Local ({self.assistant_name}) — {self.app.config.llm.model}")

    def _load_logo_assets(self) -> None:
        accent_hex = getattr(getattr(self.app.config, "theme", None), "accent", "#f59e0b") or "#f59e0b"
        mandala_mode = str(getattr(getattr(self.app.config, "ui", None), "mandala_mode", "jarvis_ultron") or "jarvis_ultron")
        ico_path = ensure_themed_icon_file(accent_hex, mode=mandala_mode)
        if not ico_path.exists():
            ico_path = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_mandala.ico"
        if not ico_path.exists():
            ico_path = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_chat.ico"
        if ico_path.exists():
            try:
                self._current_ico_path = ico_path
                disp = f"Asistente de IA Local ({self.assistant_name})"
                self.root.iconbitmap(default=str(ico_path))
                if not getattr(self, "_map_icon_bound", False):
                    self._map_icon_bound = True

                    def _on_root_map(e: tk.Event) -> None:
                        if e.widget is self.root and getattr(self, "_current_ico_path", None) is not None:
                            p = self._current_ico_path
                            d = f"Asistente de IA Local ({self.assistant_name})"
                            self.root.after(40, lambda p=p, d=d: (_apply_windows_taskbar_icon(self.root, p, display_name=d), _apply_dark_titlebar(self.root)))

                    self.root.bind("<Map>", _on_root_map, add="+")
                self.root.after(120, lambda p=ico_path, d=disp: _apply_windows_taskbar_icon(self.root, p, display_name=d))
                self.root.after(500, lambda p=ico_path, d=disp: _apply_windows_taskbar_icon(self.root, p, display_name=d))
            except Exception:
                pass
        try:
            from PIL import ImageTk

            im = recolor_logo_image(accent_hex, size=36, mode=mandala_mode)
            if im is not None:
                self._logo_photo = ImageTk.PhotoImage(im)
        except Exception as exc:
            logger.debug("No se pudo cargar logo temático: %s", exc)

    # ------------------------------------------------------------------
    # Estilos globales uniformes
    # ------------------------------------------------------------------

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            ".",
            background=BG_SIDEBAR,
            foreground=FG_PRIMARY,
            fieldbackground=BG_INPUT,
            font=("Segoe UI", 9),
        )
        style.configure("TFrame", background=BG_SIDEBAR, bordercolor=BG_SIDEBAR, lightcolor=BG_SIDEBAR, darkcolor=BG_SIDEBAR)
        style.configure("TLabel", background=BG_SIDEBAR, foreground=FG_PRIMARY)
        style.configure("Muted.TLabel", background=BG_SIDEBAR, foreground=FG_MUTED, font=("Segoe UI", 8))
        style.configure("Section.TLabel", background=BG_SIDEBAR, foreground=FG_PRIMARY, font=("Segoe UI", 9, "bold"))
        # Eliminar completamente el reborde blanco 3D del tema 'clam' en TNotebook y sus pestañas
        style.layout("TNotebook", [("TNotebook.client", {"sticky": "nswe"})])
        style.configure(
            "TNotebook",
            background=BG_SIDEBAR,
            bordercolor=BG_SIDEBAR,
            lightcolor=BG_SIDEBAR,
            darkcolor=BG_SIDEBAR,
            borderwidth=0,
            relief="flat",
            tabmargins=(6, 6, 6, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background=BG_SIDEBAR,
            foreground=FG_MUTED,
            bordercolor=BG_SIDEBAR,
            lightcolor=BG_SIDEBAR,
            darkcolor=BG_SIDEBAR,
            focuscolor=BG_SURFACE,
            padding=(6, 6),
            borderwidth=0,
            relief="flat",
            font=("Segoe UI", 8, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_SURFACE), ("active", BG_ELEVATED)],
            foreground=[("selected", ACCENT_TEXT), ("active", FG_PRIMARY)],
            bordercolor=[("selected", BG_SURFACE), ("active", BG_ELEVATED)],
            lightcolor=[("selected", BG_SURFACE), ("active", BG_ELEVATED)],
            darkcolor=[("selected", BG_SURFACE), ("active", BG_ELEVATED)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_ELEVATED,
            foreground=FG_PRIMARY,
            arrowcolor=ACCENT_TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT), ("focus", BG_INPUT)],
            foreground=[("readonly", FG_PRIMARY)],
            bordercolor=[("focus", BORDER_FOCUS)],
            arrowcolor=[("active", ACCENT_BRIGHT)],
        )
        style.configure(
            "Dark.Vertical.TScrollbar",
            gripcount=0,
            background=BG_ELEVATED,
            darkcolor=BG_INPUT,
            lightcolor=BG_INPUT,
            troughcolor=BG_INPUT,
            bordercolor=BG_INPUT,
            arrowcolor=FG_MUTED,
            width=12,
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", BG_HOVER), ("pressed", ACCENT_HOVER)],
        )
        style.configure(
            "Studio.Horizontal.TProgressbar",
            troughcolor=BG_INPUT,
            background=ACCENT,
            bordercolor=BORDER,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
        )

    def _make_btn(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        bg: Optional[str] = None,
        fg: Optional[str] = None,
        hover_bg: Optional[str] = None,
        border_color: Optional[str] = None,
        font: tuple[Any, ...] = ("Segoe UI", 8, "bold"),
        padx: int = 11,
        pady: int = 5,
    ) -> _RoundedButton:
        return _RoundedButton(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            hover_bg=hover_bg,
            border_color=border_color,
            font=font,
            padx=padx,
            pady=pady,
            radius=8,
        )

    def _make_primary_btn(self, parent: tk.Misc, text: str, command: Any, padx: int = 12, pady: int = 5) -> tk.Button:
        return self._make_btn(
            parent,
            text,
            command,
            bg=ACCENT,
            fg="#090b10",
            hover_bg=ACCENT_BRIGHT,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 8, "bold"),
            padx=padx,
            pady=pady,
        )

    def _make_soft_btn(self, parent: tk.Misc, text: str, command: Any, padx: int = 10, pady: int = 4) -> tk.Button:
        return self._make_btn(
            parent,
            text,
            command,
            bg=ACCENT_SOFT,
            fg=ACCENT_TEXT,
            hover_bg=_mix_hex(BG_CANVAS, ACCENT, 0.28),
            border_color=_mix_hex(ACCENT, BG_CANVAS, 0.45),
            font=("Segoe UI", 8, "bold"),
            padx=padx,
            pady=pady,
        )

    def _make_entry(self, parent: tk.Misc, variable: tk.StringVar, font: tuple[Any, ...] = ("Consolas", 9)) -> tk.Entry:
        ent = tk.Entry(
            parent,
            textvariable=variable,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            disabledbackground=_mix_hex(BG_CANVAS, BG_INPUT, 0.5),
            disabledforeground=FG_MUTED,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            font=font,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        ent.bind("<FocusIn>", lambda _e: ent.config(highlightbackground=BORDER_FOCUS))
        ent.bind("<FocusOut>", lambda _e: ent.config(highlightbackground=BORDER))
        return ent

    def _make_card(self, parent: tk.Misc, title: str = "", info: str = "", padx: int = 10, pady: int = 8) -> tk.Frame:
        rcard = _RoundedCard(parent, bg=BG_SURFACE, border_color=BORDER, radius=11, pad=2)
        rcard.pack(fill=tk.X, padx=10, pady=(0, 8))
        outer = rcard.body
        if title:
            hdr_row = tk.Frame(outer, bg=BG_SURFACE)
            hdr_row.pack(fill=tk.X, padx=padx, pady=(6, 3))
            if info:
                _make_info_badge(hdr_row, info, bg=BG_SURFACE).pack(side=tk.RIGHT, padx=(4, 0))
            title_lbl = tk.Label(
                hdr_row,
                text=title.upper(),
                bg=BG_SURFACE,
                fg=FG_MUTED,
                font=("Segoe UI", 7, "bold"),
                justify=tk.LEFT,
                anchor="w",
            )
            title_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
            hdr_row.bind(
                "<Configure>",
                lambda e, lbl=title_lbl: lbl.configure(wraplength=max(120, e.width - 26)) if e.width >= 90 else None,
                add="+",
            )
        inner = tk.Frame(outer, bg=BG_SURFACE)
        inner.pack(fill=tk.X, padx=padx, pady=(0, pady))
        return inner

    def _make_label_with_info(
        self, parent: tk.Misc, text: str, info: str, bg: Optional[str] = None
    ) -> tk.Frame:
        r_bg = BG_SURFACE if bg is None else bg
        row = tk.Frame(parent, bg=r_bg)
        tk.Label(row, text=text, bg=r_bg, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT)
        if info:
            _make_info_badge(row, info, bg=r_bg).pack(side=tk.LEFT, padx=(3, 0))
        return row

    def _make_toggle_with_info(
        self,
        parent: tk.Misc,
        text: str,
        variable: tk.BooleanVar,
        info: str,
        command: Optional[Callable[[], None]] = None,
        bg: Optional[str] = None,
        wrap: Optional[bool] = None,
    ) -> tk.Frame:
        r_bg = BG_SURFACE if bg is None else bg
        use_wrap = (r_bg == BG_SURFACE) if wrap is None else bool(wrap)
        row = tk.Frame(parent, bg=r_bg)
        if use_wrap:
            if info:
                _make_info_badge(row, info, bg=r_bg).pack(side=tk.RIGHT, padx=(4, 0))
            tog = _ModernToggle(row, text, variable, command=command, bg=r_bg, wrap=True)
            tog.pack(side=tk.LEFT, fill=tk.X, expand=True)
        else:
            tog = _ModernToggle(row, text, variable, command=command, bg=r_bg, wrap=False)
            tog.pack(side=tk.LEFT)
            if info:
                _make_info_badge(row, info, bg=r_bg).pack(side=tk.LEFT, padx=(4, 0))
        row.toggle = tog  # type: ignore[attr-defined]
        return row

    def _make_pill(self, parent: tk.Misc, text: str, bg: Optional[str] = None, fg: Optional[str] = None) -> _RoundedPill:
        return _RoundedPill(parent, text=text, bg=bg, fg=fg, padx=10, pady=3)

    def _make_scrollable_text(
        self,
        parent: tk.Misc,
        bg: str = BG_SIDEBAR,
        fg: str = FG_PRIMARY,
        font: tuple[Any, ...] = ("Segoe UI", 10),
        padx: int = 16,
        pady: int = 12,
        height: Optional[int] = None,
    ) -> tuple[tk.Frame, tk.Text]:
        wrap = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=BORDER)
        sb = ttk.Scrollbar(wrap, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar")
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        kw: dict[str, Any] = {
            "wrap": tk.WORD,
            "bg": bg,
            "fg": fg,
            "insertbackground": ACCENT,
            "selectbackground": ACCENT_SOFT,
            "selectforeground": "#ffffff",
            "relief": tk.FLAT,
            "bd": 0,
            "font": font,
            "padx": padx,
            "pady": pady,
            "state": tk.DISABLED,
            "yscrollcommand": sb.set,
        }
        if height is not None:
            kw["height"] = height
        txt = tk.Text(wrap, **kw)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=txt.yview)
        return wrap, txt

    # ------------------------------------------------------------------
    # Header superior con emblema mandala dorado
    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        hdr = tk.Frame(self.root, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        self._hdr_frame = hdr

        # Fila 1: Identidad (izq) + Acciones principales (der en modo ancho/medio)
        top_row = tk.Frame(hdr, bg=BG_SURFACE)
        top_row.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(7, 3))
        self._hdr_top_row = top_row

        left = tk.Frame(top_row, bg=BG_SURFACE)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._hdr_left = left

        if self._logo_photo is not None:
            self.header_logo_lbl = tk.Label(left, image=self._logo_photo, bg=BG_SURFACE, bd=0)
            self.header_logo_lbl.pack(side=tk.LEFT, padx=(0, 10))
        else:
            self.header_logo_lbl = tk.Label(
                left,
                text="✦",
                bg=ACCENT_SOFT,
                fg=ACCENT_BRIGHT,
                font=("Segoe UI", 13, "bold"),
                width=2,
                highlightthickness=1,
                highlightbackground=BORDER_FOCUS,
            )
            self.header_logo_lbl.pack(side=tk.LEFT, padx=(0, 10))

        title_col = tk.Frame(left, bg=BG_SURFACE)
        title_col.pack(side=tk.LEFT, padx=(0, 8))
        self.header_title_lbl = tk.Label(
            title_col,
            text=f"Asistente de IA Local · {self.assistant_name}",
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        )
        self.header_title_lbl.pack(anchor="w")
        state_row = tk.Frame(title_col, bg=BG_SURFACE)
        state_row.pack(anchor="w", pady=(1, 0))
        self.status_dot = tk.Label(state_row, text="●", bg=BG_SURFACE, fg=GREEN, font=("Segoe UI", 8))
        self.status_dot.pack(side=tk.LEFT, padx=(0, 4))
        self.status_label = tk.Label(state_row, text="Listo", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.status_label.pack(side=tk.LEFT)

        # Barra de acciones compacta (se muestra automáticamente en ventanas estrechas / media pantalla)
        self._hdr_compact_bar = tk.Frame(hdr, bg=BG_SURFACE)

        # Contenedor de botones de acción (hijo directo de hdr para poder re-empaquetarlo en top_row o _hdr_compact_bar con pack(in_=...))
        right = tk.Frame(hdr, bg=BG_SURFACE)
        right.pack(in_=top_row, side=tk.RIGHT)
        self._hdr_right = right

        self.update_btn = self._make_btn(right, "⟳ Actualizar", self._open_updater_dialog, padx=8, pady=4)
        self.update_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(
            self.update_btn,
            "Busca actualizaciones en GitHub (WarMachine027/jarvis-agent)\ny actualiza e inicia la nueva versión automáticamente en 1 clic.",
        )

        is_silent = bool(getattr(self.app.config.ui, "silent_mode", False))
        self.silent_btn = self._make_btn(
            right,
            "🔇 Silencio" if is_silent else "🔔 Audio",
            self._toggle_silent_mode_ui,
            bg=ACCENT_SOFT if is_silent else BG_ELEVATED,
            fg=ACCENT_TEXT if is_silent else FG_PRIMARY,
            padx=8,
            pady=4,
        )
        self.silent_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.silent_btn, "Modo Silencio / Solo Texto: silencia voz TTS, chimes y pulso de pensamiento al instante.")

        self.rec_btn = self._make_btn(right, "📋 Recetas", self._open_recipes_dialog, padx=8, pady=4)
        self.rec_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.rec_btn, "Flujos locales preconfigurados y editables (Resumen Matutino, RAG Local, Cuidado PC, Piloto, Cámara).")

        self.help_btn = self._make_soft_btn(right, "❓ Ayuda", self._open_help_qa_dialog, padx=8, pady=4)
        self.help_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.help_btn, "Centro de Ayuda y Preguntas Frecuentes (Q&A): modelos, motores, voces, Modo Piloto, RAG y trucos.")

        self.vram_btn = self._make_soft_btn(right, "⏻ VRAM", self._release_vram_async, padx=8, pady=4)
        self.vram_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.vram_btn, "Libera toda la memoria VRAM (0 MB) al instante para Modo Juego.")

        self.refresh_btn = self._make_btn(right, "↻", self._refresh_all_async, padx=7, pady=4)
        self.refresh_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.refresh_btn, "Refresca modelos de Ollama, Skills, voces y config.yaml en vivo (sin reiniciar).")

        self.new_chat_btn = self._make_btn(right, "＋ Nuevo", self._clear_chat, padx=8, pady=4)
        self.new_chat_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.new_chat_btn, "Limpia la conversación actual e inicia una sesión limpia.")

        self.console_btn = self._make_btn(right, "▸ Consola", self._toggle_console, padx=8, pady=4)
        self.console_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.console_btn, "Muestra u oculta la consola inferior (su tamaño personalizado se guarda automáticamente).")

        self.restart_btn = self._make_btn(
            right,
            "Reiniciar",
            self._restart_jarvis,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=8,
            pady=4,
        )
        self.restart_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.restart_btn, "Reinicia Asistente de IA Local guardando tu configuración y tamaño de ventana.")

        self.panel_btn = self._make_btn(right, "◧ Panel", self._toggle_panel, padx=8, pady=4)
        self.panel_btn.pack(side=tk.LEFT, padx=2)
        _HoverTooltip(self.panel_btn, "Muestra u oculta el panel lateral de configuración (su ancho personalizado se guarda automáticamente).")

        # Fila 2: Píldoras informativas compactas (adaptativas en ventanas estrechas)
        pills_row = tk.Frame(hdr, bg=BG_SURFACE)
        pills_row.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(0, 6))
        self._hdr_pills_row = pills_row

        self.model_pill = self._make_pill(pills_row, f"⬡ {self.app.config.llm.model}", bg=ACCENT_SOFT, fg=ACCENT_TEXT)
        self.model_pill.pack(side=tk.LEFT, padx=(0, 4))
        self.model_pill.configure(cursor="hand2")
        self.model_pill.bind("<Button-1>", lambda _e: self._open_model_manager_dialog())

        self.caps_pill = self._make_pill(pills_row, "🛠 Tools · 👁 Visión", bg=BG_ELEVATED, fg=BLUE_INFO)
        self.caps_pill.pack(side=tk.LEFT, padx=4)
        self.caps_pill.configure(cursor="hand2")
        self.caps_pill.bind("<Button-1>", lambda _e: self._open_model_manager_dialog())
        _HoverTooltip(
            self.caps_pill,
            "Capacidades detectadas del modelo actual.\nLas funciones no soportadas se desactivan automáticamente para evitar errores.",
        )

        self.vram_pill = self._make_pill(pills_row, "VRAM: ...", bg=BG_ELEVATED, fg=FG_SECONDARY)
        self.vram_pill.pack(side=tk.LEFT, padx=4)
        self.vram_pill.configure(cursor="hand2")
        self.vram_pill.bind("<Button-1>", lambda _e: self._open_vram_dialog())

        self.ollama_pill = self._make_pill(pills_row, "● Ollama", bg=BG_ELEVATED, fg=FG_SECONDARY)
        self.ollama_pill.pack(side=tk.LEFT, padx=4)

        self.ui_engine_pill = self._make_pill(pills_row, "UI: Tkinter ⇄ Rust", bg=ACCENT_SOFT, fg=ACCENT_TEXT)
        self.ui_engine_pill.pack(side=tk.LEFT, padx=4)
        self.ui_engine_pill.configure(cursor="hand2")
        self.ui_engine_pill.bind("<Button-1>", lambda _e: self._jump_to_system_ui_switcher())
        _HoverTooltip(self.ui_engine_pill, "Haz clic para cambiar entre Tkinter (estable) y Rust nativo (GPU 60 fps).")

    # ------------------------------------------------------------------
    # Cuerpo principal: Paned horizontal arrastrable (Chat+Consola | Panel)
    # ------------------------------------------------------------------

    def _build_body(self) -> None:
        self.body = tk.Frame(self.root, bg=BG_CANVAS)
        self.body.pack(fill=tk.BOTH, expand=True)

        self.h_pane = tk.PanedWindow(
            self.body,
            orient=tk.HORIZONTAL,
            bg=BG_CANVAS,
            sashwidth=7,
            sashrelief=tk.FLAT,
            bd=0,
            showhandle=False,
            opaqueresize=False,
        )
        self.h_pane.pack(fill=tk.BOTH, expand=True, padx=10, pady=(8, 6))

        # ---- Área izquierda: Chat arriba + Compositor + Consola ABAJO ----
        self.left_area = tk.Frame(self.h_pane, bg=BG_CANVAS)
        self.h_pane.add(self.left_area, stretch="always", minsize=300)

        # ---- Panel derecho: Inspector Studio redondeado (redimensionable fluido 60 FPS y persistente) ----
        self.side_panel_card = _RoundedCard(
            self.h_pane, bg=BG_SIDEBAR, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True
        )
        self.side_panel = self.side_panel_card.body
        if self._panel_visible:
            self.h_pane.add(self.side_panel_card, stretch="never", minsize=270, width=self._saved_panel_w)
        self._bind_fluid_paned_resize(self.h_pane, horizontal=True)
        self.side_panel_card.bind("<Configure>", lambda _e: self._schedule_responsive_layout(), add="+")

        self.notebook = ttk.Notebook(self.side_panel)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_notebook_tab_changed)

        self.tab_model = ttk.Frame(self.notebook)
        self.tab_voice = ttk.Frame(self.notebook)
        self.tab_skills = ttk.Frame(self.notebook)
        self.tab_theme = ttk.Frame(self.notebook)
        self.tab_sys = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_model, text="Modelo")
        self.notebook.add(self.tab_voice, text="Voz")
        self.notebook.add(self.tab_skills, text="Skills")
        self.notebook.add(self.tab_theme, text="Tema")
        self.notebook.add(self.tab_sys, text="Sistema")

        self._build_model_tab()
        self._build_voice_tab()
        self._build_skills_tab()
        self._build_theme_tab()
        self._build_system_tab()

        self.v_pane = tk.PanedWindow(
            self.left_area,
            orient=tk.VERTICAL,
            bg=BG_CANVAS,
            sashwidth=6,
            sashrelief=tk.FLAT,
            bd=0,
            showhandle=False,
            opaqueresize=False,
        )
        self.v_pane.pack(fill=tk.BOTH, expand=True)
        self._bind_fluid_paned_resize(self.v_pane, horizontal=False)

        # --- Mitad superior: Chat en burbujas reales (compositor y barra anclados ABAJO para que la consola nunca los tape) ---
        chat_top = tk.Frame(self.v_pane, bg=BG_CANVAS)
        self.chat_top_frame = chat_top

        self.composer_card = _RoundedCard(chat_top, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=3)
        self.composer_card.pack(side=tk.BOTTOM, fill=tk.X, pady=(0, 3))
        composer = self.composer_card.body

        # Barra de archivos adjuntos (oculta hasta que el usuario adjunta/pega/arrastra archivos)
        self.attachments_bar = tk.Frame(chat_top, bg=BG_CANVAS)

        # Barra de utilidades del chat (anclada sobre el compositor, responsiva en 1 o 2 filas)
        chat_tools = tk.Frame(chat_top, bg=BG_CANVAS)
        chat_tools.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 3))
        self._chat_tools_frame = chat_tools

        chat_tools_row1 = tk.Frame(chat_tools, bg=BG_CANVAS)
        chat_tools_row1.pack(side=tk.TOP, fill=tk.X)
        self._chat_tools_row1 = chat_tools_row1

        chat_tools_row2 = tk.Frame(chat_tools, bg=BG_CANVAS)
        self._chat_tools_row2 = chat_tools_row2

        chat_tools_left = tk.Frame(chat_tools_row1, bg=BG_CANVAS)
        chat_tools_left.pack(side=tk.LEFT)
        self._chat_tools_left = chat_tools_left

        self.speak_var = tk.BooleanVar(value=self._speak_var_val)
        speak_row = self._make_toggle_with_info(
            chat_tools_left,
            "Leer respuestas en voz alta",
            self.speak_var,
            "Reproduce automáticamente cada respuesta del chat usando el motor TTS local configurado.",
            command=self._on_toggle_speak,
            bg=BG_CANVAS,
            wrap=False,
        )
        speak_row.pack(side=tk.LEFT, padx=(2, 10))
        self._speak_toggle: _ModernToggle = speak_row.toggle  # type: ignore[attr-defined]

        self.show_think_var = tk.BooleanVar(value=self._show_thinking)
        show_think_row = self._make_toggle_with_info(
            chat_tools_left,
            "Mostrar pensamiento",
            self.show_think_var,
            "Muestra en la consola inferior el razonamiento interno (si el modelo soporta thinking). Se guarda automáticamente.",
            command=self._on_toggle_show_thinking,
            bg=BG_CANVAS,
            wrap=False,
        )
        show_think_row.pack(side=tk.LEFT)
        self.show_think_toggle: _ModernToggle = show_think_row.toggle  # type: ignore[attr-defined]

        chat_tools_right = tk.Frame(chat_tools, bg=BG_CANVAS)
        chat_tools_right.pack(in_=chat_tools_row1, side=tk.RIGHT)
        self._chat_tools_right = chat_tools_right

        self._btn_save_chat = self._make_btn(chat_tools_right, "Guardar chat", self._export_chat, bg=BG_SURFACE, padx=7, pady=2)
        self._btn_save_chat.pack(side=tk.RIGHT, padx=2)
        self._btn_copy_last = self._make_btn(chat_tools_right, "Copiar último", self._copy_last_reply, bg=BG_SURFACE, padx=7, pady=2)
        self._btn_copy_last.pack(side=tk.RIGHT, padx=2)
        self._btn_stop_tts = self._make_btn(chat_tools_right, "Detener voz", self._stop_tts, bg=BG_SURFACE, padx=7, pady=2)
        self._btn_stop_tts.pack(side=tk.RIGHT, padx=2)
        self._make_btn(chat_tools_right, "▼", self._scroll_chat_bottom, bg=BG_SURFACE, padx=7, pady=2).pack(
            side=tk.RIGHT, padx=2
        )
        self._make_btn(chat_tools_right, "A+", lambda: self._adjust_chat_zoom(1), bg=BG_SURFACE, padx=6, pady=2).pack(
            side=tk.RIGHT, padx=1
        )
        self._make_btn(chat_tools_right, "A-", lambda: self._adjust_chat_zoom(-1), bg=BG_SURFACE, padx=6, pady=2).pack(
            side=tk.RIGHT, padx=1
        )
        self.chat_vis_btn = self._make_soft_btn(
            chat_tools_right,
            "👁 Ocultar chat" if self._chat_bubbles_visible else "✦ Mostrar chat",
            self._toggle_chat_bubbles_animated,
            padx=8,
            pady=2,
        )
        self.chat_vis_btn.pack(side=tk.RIGHT, padx=(2, 4))
        _HoverTooltip(
            self.chat_vis_btn,
            "Oculta o muestra suavemente las burbujas con paneo y difuminado para contemplar el Mandala / Caleidoscopio Neural de fondo.",
        )
        chat_top.bind("<Configure>", lambda _e: self._schedule_responsive_layout(), add="+")

        # Área de conversación + Mandala / Caleidoscopio Neural de fondo en un único Canvas fluido (cero HWNDs opacos)
        chat_wrap_card = _RoundedCard(
            chat_top, bg=BG_SIDEBAR, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True
        )
        chat_wrap_card.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        chat_wrap = chat_wrap_card.body
        chat_sb = ttk.Scrollbar(chat_wrap, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar")
        chat_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat_canvas = tk.Canvas(
            chat_wrap,
            width=200,
            height=120,
            bg=BG_SIDEBAR,
            highlightthickness=0,
            bd=0,
            yscrollcommand=chat_sb.set,
        )
        self.chat_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        chat_sb.config(command=self.chat_canvas.yview)
        self._chat_wrap_job: Optional[str] = None

        self._mandala = NeuralMandalaVisualizer(
            self.chat_canvas,
            bg_hex=BG_SIDEBAR,
            accent_hex=ACCENT,
            mode=str(getattr(self.app.config.ui, "mandala_mode", "jarvis_ultron") or "jarvis_ultron"),
            intensity=float(getattr(self.app.config.ui, "mandala_intensity", 0.60) or 0.60),
        )
        self._mandala.set_showcase(not self._chat_bubbles_visible)

        def _on_chat_canvas_cfg(_e: tk.Event) -> None:
            if self._chat_wrap_job is not None:
                try:
                    self.root.after_cancel(self._chat_wrap_job)
                except Exception:
                    pass
            self._chat_wrap_job = self.root.after(24, self._update_bubble_wraplengths)

        self.chat_canvas.bind("<Configure>", _on_chat_canvas_cfg)
        self.chat_canvas.bind(
            "<MouseWheel>",
            lambda e: (self.chat_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"), self._render_mandala_once()),
        )
        # Interactividad táctil / puntero sobre el mandala matemático (paralaje + ondas expansivas)
        def _mandala_ptr_coords(ev: tk.Event) -> tuple[float, float]:
            w = max(1, self.chat_canvas.winfo_width())
            h = max(1, self.chat_canvas.winfo_height())
            return ((ev.x / w) * 2.0 - 1.0, (ev.y / h) * 2.0 - 1.0)

        self.chat_canvas.bind("<Motion>", lambda e: self._mandala and self._mandala.on_pointer_move(*_mandala_ptr_coords(e), is_drag=False), add="+")
        self.chat_canvas.bind("<Button-1>", lambda e: self._mandala and self._mandala.on_pointer_tap(*_mandala_ptr_coords(e)), add="+")
        self.chat_canvas.bind("<B1-Motion>", lambda e: self._mandala and self._mandala.on_pointer_move(*_mandala_ptr_coords(e), is_drag=True), add="+")
        self.chat_canvas.bind("<Leave>", lambda _e: self._mandala and self._mandala.on_pointer_leave(), add="+")
        self._bind_touch_pan(self.chat_canvas)
        self.root.after(60, self._tick_mandala)

        # Empaquetar btn_col (DERECHA) ANTES de input_box (IZQUIERDA expand=True) para que jamás se recorte la fila inferior de botones
        btn_col = tk.Frame(composer, bg=BG_SURFACE)
        btn_col.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 6), pady=6)

        self.input_box = tk.Text(
            composer,
            height=2,
            wrap=tk.WORD,
            bg=BG_INPUT,
            fg="#ffffff",
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 10),
            padx=11,
            pady=7,
        )
        self.input_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.input_box.bind("<Return>", self._on_enter_key)
        self.input_box.bind("<Shift-Return>", self._on_shift_enter_key)
        self.input_box.bind("<Control-v>", self._on_paste_clipboard)
        self.input_box.bind("<Control-V>", self._on_paste_clipboard)
        self.input_box.bind("<FocusIn>", lambda _e: self.composer_card.set_border_color(BORDER_FOCUS))
        self.input_box.bind("<FocusOut>", lambda _e: self.composer_card.set_border_color(BORDER))
        self.input_box.focus_set()
        btn_col.bind("<Configure>", lambda _e: self.composer_card._on_body_cfg(), add="+")

        send_row = tk.Frame(btn_col, bg=BG_SURFACE)
        send_row.pack(fill=tk.X, pady=(0, 4))
        self.send_btn = self._make_primary_btn(send_row, "Enviar  ↵", self._send_text_message, padx=12, pady=5)
        self.send_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self.cancel_btn = self._make_btn(
            send_row,
            "■ Cancelar",
            self._cancel_operation,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=9,
            pady=5,
        )
        self.cancel_btn.pack(side=tk.RIGHT)
        self.cancel_btn.config(state=tk.DISABLED)
        _HoverTooltip(self.cancel_btn, "Detiene al instante la respuesta, herramienta o voz en curso (también con Escape).")

        sub_row = tk.Frame(btn_col, bg=BG_SURFACE)
        sub_row.pack(fill=tk.X)
        self.photo_btn = self._make_btn(sub_row, "🖼 Foto", self._pick_visual_media, padx=7, pady=3)
        self.photo_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        _HoverTooltip(
            self.photo_btn,
            "Adjunta fotos/imágenes o videos para análisis visual (también puedes pegar con Ctrl+V o arrastrar y soltar).\n"
            "Se desactiva automáticamente si el modelo elegido no tiene visión.",
        )
        self.attach_btn = self._make_btn(sub_row, "📎 Archivo", self._pick_attachments, padx=7, pady=3)
        self.attach_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        _HoverTooltip(
            self.attach_btn,
            "Adjunta documentos (PDF/Word/Excel), código, ZIP o archivos locales (o arrástralos directamente a la ventana).",
        )
        self.mic_btn = self._make_btn(sub_row, "🎤 Dictar", self._dictate_once_async, padx=7, pady=3)
        self.mic_btn.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))
        _HoverTooltip(self.mic_btn, "Graba un comando por micrófono y lo transcribe localmente con faster-whisper.")

        self.v_pane.add(chat_top, stretch="always", minsize=185)

        # --- Mitad inferior: Consola / Terminal redondeada (expandible verticalmente al arrastrar) ---
        self.console_frame = _RoundedCard(
            self.v_pane, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True
        )
        c_body = self.console_frame.body
        self.console_inner = tk.Frame(c_body, bg=BG_SURFACE)
        self.console_inner.pack(fill=tk.BOTH, expand=True)
        c_hdr = tk.Frame(self.console_inner, bg=BG_SURFACE, height=26)
        c_hdr.pack(fill=tk.X)
        c_hdr.pack_propagate(False)
        tk.Label(
            c_hdr,
            text="CONSOLA  ·  HERRAMIENTAS, PENSAMIENTO Y EVENTOS",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(side=tk.LEFT, padx=10)
        self._make_btn(c_hdr, "Limpiar", self._clear_console, bg=BG_SURFACE, border_color=BG_SURFACE, padx=6, pady=1).pack(
            side=tk.RIGHT, padx=4, pady=2
        )

        con_wrap, self.console_text = self._make_scrollable_text(
            self.console_inner, bg=BG_INPUT, fg=FG_SECONDARY, font=("Consolas", 8), padx=10, pady=6, height=6
        )
        con_wrap.pack(fill=tk.BOTH, expand=True)
        self.console_text.tag_configure("info", foreground=FG_MUTED)
        self.console_text.tag_configure("tool", foreground=ACCENT_BRIGHT)
        self.console_text.tag_configure("ok", foreground=GREEN)
        self.console_text.tag_configure("warn", foreground=ACCENT)
        self.console_text.tag_configure("err", foreground=RED)
        self.console_text.tag_configure("think", foreground=VIOLET, font=("Consolas", 8, "italic"))

        if self._console_visible:
            self.v_pane.add(self.console_frame, stretch="never", minsize=85, height=self._saved_console_h)
        self.root.after(450, self._prime_panel_console_snapshots)

    def _build_statusbar(self) -> None:
        sb = tk.Frame(self.root, bg=BG_SURFACE, height=24, highlightthickness=1, highlightbackground=BORDER)
        sb.pack(side=tk.BOTTOM, fill=tk.X)
        sb.pack_propagate(False)
        self.footer_left = tk.Label(
            sb,
            text="100% Local • Interfaz: Tkinter (estable) • Ctrl+V pega fotos/archivos • Arrastrar y soltar • Enter envía",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7),
            anchor="w",
        )
        self.footer_left.pack(side=tk.LEFT, padx=12)
        self.footer_right = tk.Label(
            sb,
            text=f"Skills: {self.app.skills.count()}  •  Herramientas: {len(self.app.registry.list_names())}",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7),
        )
        self.footer_right.pack(side=tk.RIGHT, padx=12)

    # ------------------------------------------------------------------
    # Tab 1: Modelo IA local
    # ------------------------------------------------------------------

    def _make_scrollable_tab(self, tab_parent: tk.Misc) -> tk.Frame:
        """Envuelve una pestaña del panel lateral en un Canvas desplazable para que ningún botón se corte en DPI 125–150%."""
        wrap = tk.Frame(tab_parent, bg=BG_SIDEBAR)
        wrap.pack(fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(wrap, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar")
        canvas = tk.Canvas(wrap, width=220, height=180, bg=BG_SIDEBAR, highlightthickness=0, bd=0, yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        inner = tk.Frame(canvas, bg=BG_SIDEBAR)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        sb.config(command=canvas.yview)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win_id, width=max(160, e.width)))
        return inner

    def _build_model_tab(self) -> None:
        f = self._make_scrollable_tab(self.tab_model)
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_model = self._make_card(
            f,
            "Modelo activo (Ollama)",
            info="Modelo de IA 100% local que ejecuta el razonamiento, visión y herramientas a través de Ollama.",
        )
        mrow = tk.Frame(c_model, bg=BG_SURFACE)
        mrow.pack(fill=tk.X, pady=(0, 4))
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(mrow, textvariable=self.model_var, state="normal")
        self.model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        self._make_btn(mrow, "↻", self._refresh_models_async, padx=8, pady=3).pack(side=tk.RIGHT, padx=(4, 0))

        self.model_info_lbl = tk.Label(c_model, text="", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.model_info_lbl.pack(fill=tk.X, pady=(0, 2))

        self.model_caps_lbl = tk.Label(
            c_model,
            text="Capacidades: detectando...",
            bg=BG_SURFACE,
            fg=BLUE_INFO,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.model_caps_lbl.pack(fill=tk.X, pady=(0, 6))

        m_actions = tk.Frame(c_model, bg=BG_SURFACE)
        m_actions.pack(fill=tk.X)
        self._make_soft_btn(m_actions, "＋ Añadir / Cambiar modelo...", self._open_model_manager_dialog).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_btn(m_actions, "VRAM", self._open_vram_dialog, pady=4).pack(side=tk.RIGHT, padx=(3, 0))

        c_hw = self._make_card(
            f,
            "Perfiles rápidos de hardware",
            info="Ajusta contexto, velocidad, keep-alive y STT en 1 clic según si estás en portátil (CPU) o escritorio (GPU dedicada).",
        )
        hw_row = tk.Frame(c_hw, bg=BG_SURFACE)
        hw_row.pack(fill=tk.X)
        self.hw_btn_low = self._make_btn(hw_row, "🪶 Gama Baja", lambda: self._apply_hw_profile("low_end"), padx=5, pady=4)
        self.hw_btn_low.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        self.hw_btn_laptop = self._make_btn(hw_row, "💻 Portátil", lambda: self._apply_hw_profile("laptop"), padx=5, pady=4)
        self.hw_btn_laptop.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(2, 2))
        self.hw_btn_desktop = self._make_btn(hw_row, "🖥 GPU", lambda: self._apply_hw_profile("desktop"), padx=5, pady=4)
        self.hw_btn_desktop.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))
        self._make_soft_btn(c_hw, "⚡ Auto-calibrar según este PC", self._auto_calibrate_hw).pack(fill=tk.X, pady=(4, 0))

        # Modo de inferencia multi-backend (Ollama local / Híbrido / OpenAI-compatible)
        c_eng = self._make_card(
            f,
            "Motor de inferencia (Multi-Backend)",
            info="local = 100% Ollama. hybrid = usa OpenAI-compatible (llama.cpp, LM Studio, vLLM, NIM, OpenRouter) y cae a Ollama si falla.",
        )
        eng_cfg = self.app.config.engine
        self.engine_mode_var = tk.StringVar(value=eng_cfg.mode)
        self.oai_url_var = tk.StringVar(value=eng_cfg.openai_base_url)
        self.oai_model_var = tk.StringVar(value=eng_cfg.openai_model)
        self.oai_key_env_var = tk.StringVar(value=eng_cfg.openai_api_key_env)
        self.oai_fallback_var = tk.BooleanVar(value=bool(eng_cfg.fallback_to_local))

        eg = tk.Frame(c_eng, bg=BG_SURFACE)
        eg.pack(fill=tk.X)
        eg.columnconfigure(1, weight=1)
        tk.Label(eg, text="Modo:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w", pady=2, padx=(0, 6))
        ttk.Combobox(eg, textvariable=self.engine_mode_var, values=["local", "hybrid", "openai_compat"], state="readonly").grid(row=0, column=1, sticky="ew", pady=2)
        for r_i, (lbl, var, tip) in enumerate([
            ("URL OAI:", self.oai_url_var, "Ej.: http://127.0.0.1:1234/v1 o https://integrate.api.nvidia.com/v1"),
            ("Modelo:", self.oai_model_var, "ID del modelo remoto/local en el endpoint /v1/chat/completions"),
            ("Var. clave:", self.oai_key_env_var, "Nombre de la variable de entorno que guarda tu API key (nunca se guarda la clave en config.yaml)."),
        ], start=1):
            self._make_label_with_info(eg, lbl, tip).grid(row=r_i, column=0, sticky="w", pady=2, padx=(0, 6))
            self._make_entry(eg, var, font=("Consolas", 8)).grid(row=r_i, column=1, sticky="ew", pady=2, ipady=2)
        _ModernToggle(c_eng, "Fallback automático a Ollama local", self.oai_fallback_var, bg=BG_SURFACE, wrap=True).pack(
            fill=tk.X, anchor="w", pady=(5, 2)
        )
        self.smart_route_var = tk.BooleanVar(value=bool(getattr(eng_cfg, "smart_routing", False)))
        self.fast_model_var = tk.StringVar(value=getattr(eng_cfg, "fast_model", ""))
        self.heavy_model_var = tk.StringVar(value=getattr(eng_cfg, "heavy_model", ""))
        self.vision_model_var = tk.StringVar(value=getattr(eng_cfg, "vision_model", ""))
        _ModernToggle(
            c_eng,
            "Smart Router local (rápido / pesado / visión)",
            self.smart_route_var,
            bg=BG_SURFACE,
            wrap=True,
        ).pack(fill=tk.X, anchor="w", pady=(2, 4))
        rg = tk.Frame(c_eng, bg=BG_SURFACE)
        rg.pack(fill=tk.X, pady=(0, 5))
        rg.columnconfigure(1, weight=1)
        for r_j, (lbl_r, var_r, tip_r) in enumerate([
            ("Rápido:", self.fast_model_var, "Modelo ligero local para saludos/consultas cortas (ej. qwen3:1.7b)."),
            ("Pesado:", self.heavy_model_var, "Modelo potente local para código/investigación (ej. gemma4:e4b o gemma4:12b)."),
            ("Visión:", self.vision_model_var, "Modelo multimodal local para capturas/cámara (ej. qwen3-vl:4b)."),
        ]):
            self._make_label_with_info(rg, lbl_r, tip_r).grid(row=r_j, column=0, sticky="w", pady=1, padx=(0, 6))
            self._make_entry(rg, var_r, font=("Consolas", 8)).grid(row=r_j, column=1, sticky="ew", pady=1, ipady=2)

        self._make_btn(c_eng, "Guardar modo y enrutador", self._save_engine_settings).pack(fill=tk.X, pady=(0, 4))
        self._make_soft_btn(c_eng, "⚡ Benchmark local y Minero de Rutinas...", self._open_benchmark_dialog).pack(fill=tk.X)

        c_params = self._make_card(
            f,
            "Parámetros de inferencia",
            info="Controlan creatividad, memoria de contexto, límite de pasos y gestión automática de VRAM.",
        )
        self._make_label_with_info(
            c_params,
            "Temperatura",
            "0.0–0.2 = preciso y fiable para herramientas y código. 0.6–1.0 = más creativo para conversación.",
        ).pack(anchor="w")
        self.temp_var = tk.DoubleVar()
        _ModernSlider(c_params, self.temp_var, from_=0.0, to=1.5, resolution=0.05, fmt="{:.2f}", bg=BG_SURFACE).pack(
            fill=tk.X, pady=(0, 6)
        )

        grid = tk.Frame(c_params, bg=BG_SURFACE)
        grid.pack(fill=tk.X)
        grid.columnconfigure(1, weight=1)

        self.ctx_var = tk.StringVar()
        self.predict_var = tk.StringVar()
        self.steps_var = tk.StringVar()
        self.keep_alive_var = tk.StringVar()
        self.base_url_var = tk.StringVar()

        self.steps_entry: Optional[tk.Entry] = None
        for row, (label, var, tip) in enumerate([
            (
                "Contexto (num_ctx)",
                self.ctx_var,
                "Ventana de memoria por turno (en tokens). 12288 es ideal para RTX 5070; valores muy altos consumen más VRAM.",
            ),
            (
                "Máx. tokens (predict)",
                self.predict_var,
                "Longitud máxima de cada respuesta del modelo. 1024–2048 es un buen equilibrio entre detalle y rapidez.",
            ),
            (
                "Máx. pasos agente",
                self.steps_var,
                "Máximo de llamadas consecutivas a herramientas (se desactiva en modelos que no soportan Tools).",
            ),
            (
                "Keep alive (ej. 90s)",
                self.keep_alive_var,
                "Tiempo que Ollama mantiene el modelo cargado en VRAM tras responder. '90s' libera la GPU a 0 MB para jugar.",
            ),
            (
                "URL de Ollama",
                self.base_url_var,
                "Dirección del servidor Ollama local (por defecto http://127.0.0.1:11434).",
            ),
        ]):
            self._make_label_with_info(grid, label, tip).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
            ent = self._make_entry(grid, var)
            ent.grid(row=row, column=1, sticky="ew", pady=3, ipady=3)
            if var is self.steps_var:
                self.steps_entry = ent

        self.think_var = tk.BooleanVar()
        self.warmup_var = tk.BooleanVar()
        think_row = self._make_toggle_with_info(
            c_params,
            "Razonamiento breve (think)",
            self.think_var,
            "Activa el razonamiento interno del modelo. Se desactiva automáticamente si el modelo no soporta 'thinking'.",
        )
        think_row.pack(fill=tk.X, anchor="w", pady=(8, 4))
        self.think_toggle: _ModernToggle = think_row.toggle  # type: ignore[attr-defined]
        self._make_toggle_with_info(
            c_params,
            "Precalentar al iniciar Windows",
            self.warmup_var,
            "Si está activo, carga el modelo en VRAM al arrancar. Desactívalo para mantener 0 MB de VRAM en juegos.",
        ).pack(fill=tk.X, anchor="w", pady=2)

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_primary_btn(btns, "Aplicar y guardar config.yaml", self._apply_model_settings).pack(fill=tk.X, pady=3)
        row_vram = tk.Frame(btns, bg=BG_SIDEBAR)
        row_vram.pack(fill=tk.X, pady=2)
        self._make_btn(row_vram, "Precalentar VRAM", self._warmup_async).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_soft_btn(row_vram, "⏻ Cerrar VRAM", self._release_vram_async).pack(
            side=tk.RIGHT, fill=tk.X, expand=True, padx=(3, 0)
        )
        self._make_btn(btns, "Probar conexión con Ollama", self._test_ollama_async).pack(fill=tk.X, pady=2)

    # ------------------------------------------------------------------
    # Tab 2: Voz, Motores TTS e Identidad / Wake Words
    # ------------------------------------------------------------------

    def _build_voice_tab(self) -> None:
        f = self._make_scrollable_tab(self.tab_voice)
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        # Identidad y Wake Words (renombrar Jarvis -> Ultron / Cortana / etc.)
        c_id = self._make_card(
            f,
            "Identidad y palabra de activación",
            info="Personaliza el nombre con el que se identifica el asistente y las palabras clave que activan el modo voz 24/7.",
        )
        self._make_label_with_info(
            c_id,
            "Nombre del asistente",
            "Se usa en el título de la ventana, la bandeja del sistema y el prompt interno (ej. Jarvis, Ultron, Cortana).",
        ).pack(anchor="w")
        self.name_var = tk.StringVar()
        self._make_entry(c_id, self.name_var, font=("Segoe UI", 9)).pack(fill=tk.X, pady=(2, 5), ipady=3)

        self._make_label_with_info(
            c_id,
            "Wake words (separadas por coma)",
            "Palabras que despiertan el modo escucha 24/7. Puedes incluir variantes fonéticas (ej. ultron, oye ultron).",
        ).pack(anchor="w")
        self.wake_words_var = tk.StringVar()
        self._make_entry(c_id, self.wake_words_var, font=("Consolas", 8)).pack(fill=tk.X, pady=(2, 5), ipady=3)

        self._make_soft_btn(c_id, "Aplicar nombre y wake words", self._apply_identity_settings).pack(fill=tk.X)

        # Voces de Personajes Icónicos en Español Latino (1 Clic)
        c_char = self._make_card(
            f,
            "Personajes icónicos · Español Latino (RVC v2 · 1 clic)",
            info="Modelos RVC v2 100% locales en 40/48 kHz con las voces reales de los actores de doblaje latino: Ultrón (Moisés Palacios), Jarvis (Milton Wolch), Viernes (Cony Madera), Cortana/Joyeuse/El Arma (Erica Edwards) y CIRC (Claudia Garzón).",
        )
        self._char_label_to_key = {p.display_name: k for k, p in CHARACTER_PRESETS.items()}
        active_v_hint = (
            getattr(self.app.config.voice.tts, "rvc_voice", "")
            if self.app.config.voice.tts.engine == "rvc"
            else self.app.config.voice.tts.kokoro_voice
        )
        cur_ckey = infer_active_character_key(active_v_hint, self.assistant_name) or "char_jarvis"
        self.char_preset_var = tk.StringVar(value=CHARACTER_PRESETS[cur_ckey].display_name)
        char_cb = ttk.Combobox(
            c_char,
            textvariable=self.char_preset_var,
            values=[p.display_name for p in CHARACTER_PRESETS.values()],
            state="readonly",
        )
        char_cb.pack(fill=tk.X, pady=(2, 5))
        self.char_sync_id_var = tk.BooleanVar(value=True)
        _ModernToggle(
            c_char,
            "Cambiar también nombre y wake words al personaje",
            self.char_sync_id_var,
            bg=BG_SURFACE,
            wrap=True,
        ).pack(fill=tk.X, anchor="w", pady=(0, 5))
        char_btn_row = tk.Frame(c_char, bg=BG_SURFACE)
        char_btn_row.pack(fill=tk.X)
        self._make_primary_btn(char_btn_row, "⚡ Activar personaje", self._apply_character_voice_preset, padx=8, pady=4).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_soft_btn(char_btn_row, "▶ Probar", self._test_selected_character_async, padx=10, pady=4).pack(
            side=tk.RIGHT, padx=(3, 0)
        )

        # Motor TTS
        c_tts = self._make_card(
            f,
            "Motor de voz (TTS — 8 motores)",
            info="rvc = conversión neural 40/48 kHz con el timbre real de los actores de doblaje (100% local); kokoro y piper = offline en CPU; edge = neural Microsoft; elevenlabs / openai_tts = opt-in.",
        )
        self._make_label_with_info(
            c_tts,
            "Motor",
            "rvc = actores reales 40/48 kHz 100% local | kokoro = 54 voces 24 kHz offline | piper = ultraligero CPU | edge = neural Microsoft | elevenlabs / openai_tts = API opcional | sapi = Windows.",
        ).pack(anchor="w")
        self.tts_engine_var = tk.StringVar()
        eng_combo = ttk.Combobox(
            c_tts,
            textvariable=self.tts_engine_var,
            values=["rvc", "kokoro", "piper", "edge", "sapi", "elevenlabs", "openai_tts", "clone"],
            state="readonly",
        )
        eng_combo.pack(fill=tk.X, pady=(2, 5))
        eng_combo.bind("<<ComboboxSelected>>", self._on_tts_engine_changed)

        vrow = tk.Frame(c_tts, bg=BG_SURFACE)
        vrow.pack(fill=tk.X)
        self.voice_sel_lbl = tk.Label(vrow, text="Voz seleccionada", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8))
        self.voice_sel_lbl.pack(side=tk.LEFT)
        _make_info_badge(
            vrow,
            "Selecciona una voz disponible para el motor actual o instala más voces en español con el botón inferior.",
        ).pack(side=tk.LEFT, padx=(3, 0))
        self.voice_key_var = tk.StringVar()
        self.voice_key_combo = ttk.Combobox(c_tts, textvariable=self.voice_key_var, state="normal")
        self.voice_key_combo.pack(fill=tk.X, pady=(2, 5))

        self._make_label_with_info(
            c_tts,
            "Velocidad",
            "Multiplicador de velocidad del habla (1.00x = normal, 1.05x–1.15x = más ágil).",
        ).pack(anchor="w")
        self.kokoro_speed_var = tk.DoubleVar()
        _ModernSlider(c_tts, self.kokoro_speed_var, from_=0.7, to=1.5, resolution=0.02, fmt="{:.2f}x", bg=BG_SURFACE).pack(
            fill=tk.X, pady=(0, 4)
        )

        self._make_label_with_info(
            c_tts,
            "Volumen",
            "Ganancia de salida de voz (1.00 = 100%, hasta 1.50 = amplificado).",
        ).pack(anchor="w")
        self.tts_vol_var = tk.DoubleVar()
        _ModernSlider(c_tts, self.tts_vol_var, from_=0.1, to=1.5, resolution=0.05, fmt="{:.2f}", bg=BG_SURFACE).pack(
            fill=tk.X, pady=(0, 5)
        )

        self.char_fx_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.tts, "character_fx", True)))
        self._make_toggle_with_info(
            c_tts,
            "Masterización sci-fi sutil del personaje",
            self.char_fx_var,
            "Añade el matiz acústico real de cada personaje (resonancia metálica sutil en Ultrón, intercomunicador en Jarvis/Viernes, brillo holográfico Halo en Cortana/CIRC).",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 3))

        self.cont_follow_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.wake_word, "continuous_followup", True)))
        self._make_toggle_with_info(
            c_tts,
            "Conversación continua en repreguntas",
            self.cont_follow_var,
            "Cuando el asistente termina su respuesta por voz haciéndote una pregunta ('?'), mantiene el micrófono atento 5 s para tu respuesta sin obligarte a repetir la wake word.",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 3))

        self.auto_level_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.tts, "auto_level_loudness", True)))
        self._make_toggle_with_info(
            c_tts,
            "Nivelador automático de volumen (-16 dBFS)",
            self.auto_level_var,
            "Mantiene la misma sonoridad entre RVC, Kokoro, Piper y Edge con limitador suave (-1 dBFS) para evitar frases muy bajas o picos fuertes.",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 3))

        self.silero_vad_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.wake_word, "use_silero_vad", True)))
        self._make_toggle_with_info(
            c_tts,
            "VAD neural Silero ONNX (filtro ruido/TV)",
            self.silero_vad_var,
            "Usa Silero VAD v6 (ya incluido en faster-whisper, 0 MB extra) para filtrar ventiladores/teclado y cerrar órdenes cortas más rápido.",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 3))

        self.barge_in_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.wake_word, "barge_in_enabled", True)))
        self._make_toggle_with_info(
            c_tts,
            "Interrumpir al asistente con mi voz (Barge-in)",
            self.barge_in_var,
            "Si empiezas a hablar mientras el asistente responde, se silencia al instante y escucha tu nueva orden. Incluye protección contra falsas interrupciones (380 ms + guardia de eco).",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 6))

        self._make_soft_btn(c_tts, "＋ Instalar voces en 1 clic...", self._open_voice_manager_dialog).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(c_tts, "🎙 Clonar / Importar mi voz...", self._open_voice_clone_dialog).pack(fill=tk.X)

        # Verificación neural de identidad vocal (Voice ID CAM++ ONNX + Calibración Guiada)
        sp_cfg = self.app.config.voice.speaker_id
        c_vid = self._make_card(
            f,
            "Verificación de voz (Voice ID · CAM++ / MFCC)",
            info="Usa CAM++ Neural ONNX (~28 MB, 0.68% EER, 0 MB VRAM) o respaldo MFCC para reconocer solo tu voz e ignorar la TV. Incluye calibración guiada leyendo un guion + tu wake word.",
        )
        self.speaker_id_var = tk.BooleanVar(value=bool(sp_cfg.enabled))
        self.speaker_thr_var = tk.DoubleVar(value=float(sp_cfg.threshold))
        _ModernToggle(
            c_vid,
            "Responder solo a mi voz registrada",
            self.speaker_id_var,
            command=self._save_speaker_id_settings,
            bg=BG_SURFACE,
            wrap=True,
        ).pack(fill=tk.X, anchor="w", pady=(0, 4))
        _ModernSlider(c_vid, self.speaker_thr_var, from_=0.30, to=0.92, resolution=0.02, fmt="Umbral: {:.2f}", bg=BG_SURFACE).pack(
            fill=tk.X, pady=(0, 4)
        )
        self.speaker_thr_var.trace_add("write", lambda *_: self._schedule_save_speaker_id_settings())
        self.voice_id_status_lbl = tk.Label(
            c_vid,
            text="",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            anchor="w",
            justify=tk.LEFT,
        )
        self.voice_id_status_lbl.pack(fill=tk.X, pady=(0, 4))
        self._refresh_voice_id_status_lbl()
        vid_row = tk.Frame(c_vid, bg=BG_SURFACE)
        vid_row.pack(fill=tk.X)
        self._make_primary_btn(vid_row, "🎙 Calibración Guiada (Guion + Wake)...", self._open_voice_id_wizard, padx=6, pady=4).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_btn(vid_row, "Borrar", self._clear_voice_id, padx=8, pady=4).pack(side=tk.RIGHT)

        # Reconocimiento de voz (STT Whisper + Hotwords + Plantillas Acústicas)
        stt_cfg = self.app.config.voice.stt
        c_stt = self._make_card(
            f,
            "Reconocimiento de voz (STT · Whisper)",
            info="Mejora la precisión en español eligiendo el modelo Whisper y añadiendo tus palabras frecuentes (Hotwords) y plantillas acústicas personales.",
        )
        stt_row = tk.Frame(c_stt, bg=BG_SURFACE)
        stt_row.pack(fill=tk.X, pady=(0, 4))
        s1 = tk.Frame(stt_row, bg=BG_SURFACE)
        s1.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        tk.Label(s1, text="Modelo comandos", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        self.stt_model_var = tk.StringVar(value=str(stt_cfg.model_size or "small"))
        ttk.Combobox(
            s1,
            textvariable=self.stt_model_var,
            values=["small", "base", "medium", "large-v3-turbo", "parakeet-tdt-v3", "tiny"],
            state="readonly",
            width=12,
        ).pack(fill=tk.X)
        s2 = tk.Frame(stt_row, bg=BG_SURFACE)
        s2.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(s2, text="Modelo Wake Word", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        self.stt_wake_model_var = tk.StringVar(value=str(getattr(stt_cfg, "wake_model_size", "base") or "base"))
        ttk.Combobox(
            s2,
            textvariable=self.stt_wake_model_var,
            values=["base", "small", "tiny"],
            state="readonly",
            width=10,
        ).pack(fill=tk.X)
        self._make_label_with_info(
            c_stt,
            "Vocabulario / Hotwords (separados por coma)",
            "Palabras que Whisper debe priorizar al escucharte (ej. SolidWorks, AliExpress, AC/DC, nombres de amigos o proyectos).",
        ).pack(anchor="w", pady=(2, 0))
        self.stt_hotwords_var = tk.StringVar(
            value=", ".join(getattr(stt_cfg, "custom_hotwords", None) or ["SolidWorks", "Spotify", "WhatsApp", "AliExpress"])
        )
        self._make_entry(c_stt, self.stt_hotwords_var).pack(fill=tk.X, pady=(2, 4), ipady=2)
        self.acoustic_tpl_var = tk.BooleanVar(value=bool(getattr(self.app.config.voice.wake_word, "use_acoustic_templates", True)))
        self._make_toggle_with_info(
            c_stt,
            "Plantillas acústicas DTW para Wake Word",
            self.acoustic_tpl_var,
            "Si Whisper escribe mal tu wake word pero tu pronunciación coincide con tus repeticiones calibradas, la activa igual (~3 ms CPU).",
            command=self._save_voice_toggles_quick,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w")

        c_io = self._make_card(
            f,
            "Dispositivos de audio",
            info="Elige el micrófono para dictado/wake word y la salida de audio donde responderá el asistente.",
        )
        tk.Label(c_io, text="Micrófono (entrada)", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w")
        self.mic_combo_var = tk.StringVar()
        self.mic_combo = ttk.Combobox(c_io, textvariable=self.mic_combo_var, state="readonly")
        self.mic_combo.pack(fill=tk.X, pady=(2, 5))

        tk.Label(c_io, text="Altavoces / Audífonos (salida)", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(
            anchor="w"
        )
        self.spk_combo_var = tk.StringVar()
        self.spk_combo = ttk.Combobox(c_io, textvariable=self.spk_combo_var, state="readonly")
        self.spk_combo.pack(fill=tk.X, pady=(2, 2))

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 8))
        row_top_v = tk.Frame(btns, bg=BG_SIDEBAR)
        row_top_v.pack(fill=tk.X, pady=2)
        self._make_primary_btn(row_top_v, "Aplicar y guardar voz", self._apply_voice_settings).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_soft_btn(row_top_v, "▶ Probar voz", self._test_voice_async, padx=10, pady=5).pack(
            side=tk.RIGHT, padx=(3, 0)
        )
        self._make_btn(btns, "↻ Dispositivos de audio", self._refresh_audio_devices).pack(fill=tk.X, pady=(2, 4))

    # ------------------------------------------------------------------
    # Tab 3: Skills, Gems & MCP
    # ------------------------------------------------------------------

    def _build_skills_tab(self) -> None:
        f = self._make_scrollable_tab(self.tab_skills)
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_gem = self._make_card(
            f,
            "Gem activo",
            info="Los Gems son perfiles especializados con instrucciones personalizadas (ej. Ingeniería, Programación).",
        )
        self.gem_var = tk.StringVar(value="(Ninguno — General)")
        self.gem_combo = ttk.Combobox(c_gem, textvariable=self.gem_var, state="readonly")
        self.gem_combo.pack(fill=tk.X, pady=(2, 4))
        self.gem_combo.bind("<<ComboboxSelected>>", self._on_select_gem)
        self._make_soft_btn(
            c_gem, "✦ Gestionar Gems (Crear / Editar / Eliminar)...", self._open_gems_manager_dialog
        ).pack(fill=tk.X)

        c_ext = self._make_card(
            f,
            "Extensiones: Skills & MCP",
            info="Skills son guías SKILL.md que enseñan procedimientos; MCP conecta herramientas externas vía estándar Model Context Protocol.",
        )
        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self.mcp_summary_lbl = tk.Label(
            c_ext,
            text=f"{mcp_count} servidor(es) MCP • {self.app.skills.count()} skills",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self.mcp_summary_lbl.pack(fill=tk.X, pady=(0, 5))
        self.skills_compat_lbl = tk.Label(
            c_ext,
            text="",
            bg=BG_SURFACE,
            fg=ACCENT_TEXT,
            font=("Segoe UI", 7, "bold"),
            justify=tk.LEFT,
            wraplength=310,
            anchor="w",
        )
        self.skills_compat_lbl.pack(fill=tk.X, pady=(0, 4))
        self._make_soft_btn(c_ext, "? Cómo añadir Skills y MCP...", self._open_skills_mcp_guide_dialog).pack(fill=tk.X, pady=(0, 3))
        self._make_soft_btn(c_ext, "📚 Base de Conocimiento Local (RAG FTS5)...", self._open_knowledge_base_dialog).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(c_ext, "📋 Recetas y Agentes Locales...", self._open_recipes_dialog).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(c_ext, "🧠 Gestionar Memoria y Playbooks...", self._open_memory_manager_dialog).pack(fill=tk.X, pady=(0, 3))
        self._make_primary_btn(c_ext, "⚡ Gestionar Rutinas por Voz...", self._open_routines_manager_dialog).pack(fill=tk.X)

        self.skills_count_lbl = ttk.Label(f, text=f"Skills ({self.app.skills.count()}):", style="Section.TLabel")
        self.skills_count_lbl.pack(anchor="w", padx=12, pady=(2, 2))

        self.skill_search_var = tk.StringVar()
        self.skill_search_var.trace_add("write", lambda *_: self._filter_skills_list())
        self._make_entry(f, self.skill_search_var, font=("Segoe UI", 9)).pack(fill=tk.X, padx=10, pady=2, ipady=3)

        list_wrap = tk.Frame(f, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER)
        list_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        sb = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar")
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.skills_listbox = tk.Listbox(
            list_wrap,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Consolas", 8),
            yscrollcommand=sb.set,
        )
        self.skills_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=self.skills_listbox.yview)
        self.skills_listbox.bind("<Double-Button-1>", lambda _e: self._view_selected_skill())

        sbtns = tk.Frame(f, bg=BG_SIDEBAR)
        sbtns.pack(fill=tk.X, padx=10, pady=(2, 8))
        self.skill_toggle_btn = self._make_primary_btn(sbtns, "Activar / Desactivar skill", self._toggle_selected_skill)
        self.skill_toggle_btn.pack(fill=tk.X, pady=2)
        row2 = tk.Frame(sbtns, bg=BG_SIDEBAR)
        row2.pack(fill=tk.X)
        self._make_btn(row2, "Ver SKILL.md", self._view_selected_skill).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2)
        )
        self._make_btn(row2, "🛡 Auditar", self._audit_selected_skill).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=2
        )
        self._make_btn(row2, "↻ Refrescar", self._refresh_skills).pack(
            side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0)
        )

    # ------------------------------------------------------------------
    # Tab 4: Tema y Paleta de Colores (Ventana + Estados del Tray)
    # ------------------------------------------------------------------

    def _build_theme_tab(self) -> None:
        f = self._make_scrollable_tab(self.tab_theme)
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_mand = self._make_card(
            f,
            "Fondo Neural y Logo Dinámico (18 Modelos)",
            info="El modelo matemático que elijas controla TAMBIÉN el logo de la ventana, la bandeja y el acceso directo del Escritorio, adaptándose a tu color activo.",
        )
        cur_m_mode = str(getattr(self.app.config.ui, "mandala_mode", "jarvis_ultron") or "jarvis_ultron")
        self.mandala_mode_var = tk.StringVar(value=MANDALA_MODES.get(cur_m_mode, MANDALA_MODES["jarvis_ultron"]))
        m_combo = ttk.Combobox(c_mand, textvariable=self.mandala_mode_var, values=list(MANDALA_MODES.values()), state="readonly")
        m_combo.pack(fill=tk.X, pady=(2, 6))
        m_combo.bind("<<ComboboxSelected>>", self._on_mandala_settings_changed)

        self._make_label_with_info(
            c_mand,
            "Intensidad / Brillo del Fondo",
            "Controla qué tan visible luce el modelo matemático detrás de la conversación (al ocultar el chat brilla al 100%).",
        ).pack(anchor="w")
        self.mandala_intensity_var = tk.DoubleVar(value=float(getattr(self.app.config.ui, "mandala_intensity", 0.60) or 0.60))
        _ModernSlider(
            c_mand,
            self.mandala_intensity_var,
            from_=0.15,
            to=1.0,
            resolution=0.05,
            fmt="{:.0%}",
            bg=BG_SURFACE,
        ).pack(fill=tk.X, pady=(0, 5))
        self.mandala_intensity_var.trace_add("write", lambda *_: self._on_mandala_settings_changed())

        self.keep_hidden_var = tk.BooleanVar(
            value=bool(getattr(self.app.config.ui, "keep_chat_hidden_on_send", True))
        )
        self._make_toggle_with_info(
            c_mand,
            "Mantener solo el fondo al escribir o hablar",
            self.keep_hidden_var,
            "Si está activado y ocultaste el chat ('👁 Ocultar chat'), puedes seguir escribiendo o hablando sin que las burbujas de texto salten en pantalla.\n"
            "Toda la conversación se sigue guardando en segundo plano para cuando pulses '✦ Mostrar chat'.",
            command=self._on_mandala_settings_changed,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(0, 6))

        self._make_soft_btn(
            c_mand,
            "👁 Alternar visualización del chat (Paneo + Difuminado)",
            self._toggle_chat_bubbles_animated,
        ).pack(fill=tk.X)

        c_layout = self._make_card(
            f,
            "Estilo de conversación",
            info="Elige cómo alinear los mensajes en la ventana de chat: uno debajo de otro o tipo conversación (derecha / izquierda).",
        )
        _layout_labels = {
            "stacked": "Uno debajo de otro (clásico)",
            "user_right": "Conversación (Tú derecha · IA izquierda)",
            "ai_right": "Invertida (IA derecha · Tú izquierda)",
        }
        cur_layout = getattr(self.app.config.ui, "chat_layout", "stacked") or "stacked"
        self.chat_layout_var = tk.StringVar(value=_layout_labels.get(cur_layout, _layout_labels["stacked"]))
        layout_combo = ttk.Combobox(
            c_layout,
            textvariable=self.chat_layout_var,
            values=list(_layout_labels.values()),
            state="readonly",
        )
        layout_combo.pack(fill=tk.X, pady=(2, 2))
        layout_combo.bind("<<ComboboxSelected>>", self._on_chat_layout_changed)

        c_pre = self._make_card(
            f,
            "Paleta rápida (presets)",
            info="Aplica un conjunto completo de colores para la ventana y los estados del ícono en la bandeja del sistema.",
        )
        self.theme_preset_var = tk.StringVar(value=self.app.config.theme.preset)
        preset_combo = ttk.Combobox(
            c_pre,
            textvariable=self.theme_preset_var,
            values=list(THEME_PRESETS.keys()) + ["Personalizado"],
            state="readonly",
        )
        preset_combo.pack(fill=tk.X, pady=(2, 2))
        preset_combo.bind("<<ComboboxSelected>>", self._on_theme_preset_selected)

        self._theme_vars: dict[str, tk.StringVar] = {}
        self._theme_swatches: dict[str, tk.Label] = {}

        def _add_color_grid(card: tk.Frame, items: list[tuple[str, str, str]]) -> None:
            grid = tk.Frame(card, bg=BG_SURFACE)
            grid.pack(fill=tk.X)
            grid.columnconfigure(0, weight=1)
            for row_i, (attr, label, tip) in enumerate(items):
                cur_val = getattr(self.app.config.theme, attr, "#f59e0b")
                var = tk.StringVar(value=cur_val)
                self._theme_vars[attr] = var

                self._make_label_with_info(grid, label, tip).grid(row=row_i, column=0, sticky="w", pady=2, padx=(0, 6))
                right_cell = tk.Frame(grid, bg=BG_SURFACE)
                right_cell.grid(row=row_i, column=1, sticky="e", pady=2)

                swatch = tk.Label(
                    right_cell,
                    text="   ",
                    bg=cur_val,
                    width=3,
                    cursor="hand2",
                    highlightthickness=1,
                    highlightbackground=BORDER,
                )
                swatch.pack(side=tk.LEFT, padx=(0, 5))
                swatch.bind("<Button-1>", lambda _e, a=attr: self._pick_theme_color(a))
                self._theme_swatches[attr] = swatch

                ent = self._make_entry(right_cell, var, font=("Consolas", 8))
                ent.config(width=9)
                ent.pack(side=tk.LEFT)
                var.trace_add("write", lambda *_, a=attr: self._sync_theme_swatch(a))

        c_win = self._make_card(
            f,
            "Colores de la ventana",
            info="Personaliza el color de acento principal, fondo de lienzo, paneles laterales y tarjetas.",
        )
        _add_color_grid(
            c_win,
            [
                ("accent", "Acento principal", "Color de botones primarios, sliders activos, pestaña seleccionada y foco."),
                ("bg_main", "Fondo principal", "Color del lienzo principal detrás del chat y la consola."),
                ("bg_surface", "Paneles / Chat", "Color de fondo del área de conversación y la barra lateral."),
                ("bg_card", "Tarjetas / Cabecera", "Color de las tarjetas de configuración y la cabecera superior."),
            ],
        )

        c_states = self._make_card(
            f,
            "Colores de íconos y estados (Tray + UI)",
            info="Define el color del anillo luminoso del logo mandala en la bandeja del sistema y los indicadores de estado.",
        )
        _add_color_grid(
            c_states,
            [
                ("state_listening", "Escuchando / Listo", "Color cuando el asistente está listo esperando tu voz o mensaje."),
                ("state_recording", "Grabando voz", "Color cuando el micrófono está grabando tu comando."),
                ("state_thinking", "Pensando", "Color mientras el modelo local Gemma 4 está razonando."),
                ("state_executing", "Ejecutando", "Color mientras corre herramientas (apps, navegador, archivos)."),
                ("state_speaking", "Hablando (TTS)", "Color mientras responde por voz."),
                ("state_confirming", "Confirmación", "Color cuando espera tu confirmación de seguridad."),
                ("state_paused", "Pausado", "Color cuando la escucha 24/7 está en pausa."),
                ("state_error", "Error", "Color de alertas o errores."),
            ],
        )

        tbtns = tk.Frame(f, bg=BG_SIDEBAR)
        tbtns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_primary_btn(tbtns, "Aplicar y guardar tema", self._apply_theme_settings).pack(fill=tk.X, pady=3)
        self._make_btn(tbtns, "Restablecer Ámbar Mandala", self._reset_theme_default).pack(fill=tk.X, pady=2)

    # ------------------------------------------------------------------
    # Tab 5: Sistema
    # ------------------------------------------------------------------

    def _build_system_tab(self) -> None:
        f = self._make_scrollable_tab(self.tab_sys)
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_ui_top = self._make_card(
            f,
            "Interfaz gráfica (Motor UI)",
            "Cambia con 1 clic entre Tkinter (100% completo, ~129 MB RAM) y Rust nativo (animación GPU 60 fps, experimental).",
        )
        cur_ui_eng = str(getattr(self.app.config.ui, "engine", "tkinter") or "tkinter").strip().lower()
        self.ui_engine_var = tk.StringVar(value=cur_ui_eng if cur_ui_eng in ("tkinter", "native") else "tkinter")
        self._ui_radio_tk = tk.Radiobutton(
            c_ui_top,
            text="Tkinter estable (100% paridad · ~129 MB RAM)",
            variable=self.ui_engine_var,
            value="tkinter",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=FG_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            anchor="w",
        )
        self._ui_radio_tk.pack(fill=tk.X, anchor="w", pady=1)
        self._ui_radio_native = tk.Radiobutton(
            c_ui_top,
            text="Rust nativo GPU 60 fps (experimental · 0 Chromium)",
            variable=self.ui_engine_var,
            value="native",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=FG_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            anchor="w",
        )
        self._ui_radio_native.pack(fill=tk.X, anchor="w", pady=1)
        self._make_soft_btn(
            c_ui_top, "Aplicar motor UI y reiniciar", self._apply_ui_engine_and_restart
        ).pack(fill=tk.X, pady=(4, 1))

        c_stat = self._make_card(
            f,
            "Telemetría local",
            info="Estado en tiempo real de Ollama, VRAM usada por la RTX 5070, herramientas, skills y servidores MCP.",
        )
        stat_wrap, self.sys_status_box = self._make_scrollable_text(
            c_stat, bg=BG_INPUT, fg=FG_SECONDARY, font=("Consolas", 8), padx=8, pady=6, height=9
        )
        stat_wrap.pack(fill=tk.X, pady=2)

        self.autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        self._make_toggle_with_info(
            c_stat,
            "Iniciar automáticamente con Windows",
            self.autostart_var,
            "Inicia el servicio de voz 24/7 en la bandeja del sistema automáticamente al encender tu PC.",
            command=self._toggle_autostart,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(8, 0))

        self.orb_var = tk.BooleanVar(value=bool(getattr(self.app.config.ui, "show_orb", False)))
        self._make_toggle_with_info(
            c_stat,
            "Mostrar orbe flotante siempre encima",
            self.orb_var,
            "Pequeño widget translúcido que muestra el estado en vivo (click = hablar, doble click = abrir Studio).",
            command=self._toggle_orb_ui,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(4, 0))

        self.adhd_var = tk.BooleanVar(value=bool(getattr(self.app.config.ui, "adhd_focus_mode", False)))
        self._make_toggle_with_info(
            c_stat,
            "Modo Enfoque / TDAH (Un paso a la vez)",
            self.adhd_var,
            "Accesibilidad estilo OpenUltron: responde siempre con el siguiente paso inmediato primero, en frases cortas y un paso a la vez.",
            command=self._toggle_adhd_focus_ui,
            bg=BG_SURFACE,
        ).pack(fill=tk.X, anchor="w", pady=(4, 0))

        c_hk = self._make_card(
            f,
            "Atajos globales de teclado",
            info="Invoca o cancela el asistente desde cualquier aplicación. Ejemplo: ctrl+space, ctrl+shift+x, alt+j.",
        )
        hk_grid = tk.Frame(c_hk, bg=BG_SURFACE)
        hk_grid.pack(fill=tk.X)
        hk_grid.columnconfigure(1, weight=1)
        tk.Label(hk_grid, text="Invocar:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.hk_invoke_var = tk.StringVar(value=getattr(self.app.config.ui, "hotkey_invoke", "ctrl+space"))
        self._make_entry(hk_grid, self.hk_invoke_var, font=("Consolas", 8)).grid(row=0, column=1, sticky="ew", pady=2, ipady=2)

        tk.Label(hk_grid, text="Cancelar:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.hk_cancel_var = tk.StringVar(value=getattr(self.app.config.ui, "hotkey_cancel", "ctrl+shift+x"))
        self._make_entry(hk_grid, self.hk_cancel_var, font=("Consolas", 8)).grid(row=1, column=1, sticky="ew", pady=2, ipady=2)

        tk.Label(hk_grid, text="Pausar/Reanudar:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(
            row=2, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.hk_pause_var = tk.StringVar(value=getattr(self.app.config.ui, "hotkey_pause", "ctrl+alt+p"))
        self._make_entry(hk_grid, self.hk_pause_var, font=("Consolas", 8)).grid(row=2, column=1, sticky="ew", pady=2, ipady=2)

        tk.Label(hk_grid, text="Panel de control:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(
            row=3, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.hk_panel_var = tk.StringVar(value=getattr(self.app.config.ui, "hotkey_panel", "ctrl+alt+j"))
        self._make_entry(hk_grid, self.hk_panel_var, font=("Consolas", 8)).grid(row=3, column=1, sticky="ew", pady=2, ipady=2)
        self._make_soft_btn(c_hk, "Guardar atajos globales", self._save_hotkeys_settings).pack(fill=tk.X, pady=(6, 0))

        c_tel = self._make_card(
            f,
            "Ahorro y rendimiento (OpenJarvis)",
            info="Trazas locales sin secretos (data/traces.jsonl): latencia, tok/s, energía (Wh) y ahorro estimado frente a APIs cloud.",
        )
        self.telemetry_summary_lbl = tk.Label(
            c_tel,
            text="Cargando métricas...",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Consolas", 8),
            justify=tk.LEFT,
            anchor="w",
        )
        self.telemetry_summary_lbl.pack(fill=tk.X, pady=(0, 6))
        tel_btns = tk.Frame(c_tel, bg=BG_SURFACE)
        tel_btns.pack(fill=tk.X)
        self._make_btn(tel_btns, "↻ Actualizar", self._refresh_telemetry_card, padx=8, pady=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self._make_btn(tel_btns, "Reiniciar contador", lambda: (clear_traces(), self._refresh_telemetry_card()), padx=8, pady=3).pack(side=tk.RIGHT, padx=(3, 0))
        self._refresh_telemetry_card()

        c_api = self._make_card(
            f,
            "Servidor API local (OpenAI-compatible)",
            info="Expone /health, /v1/models y /v1/chat/completions (con SSE) SOLO en loopback 127.0.0.1 para evitar exposición de red.",
        )
        api_row = tk.Frame(c_api, bg=BG_SURFACE)
        api_row.pack(fill=tk.X, pady=(0, 4))
        tk.Label(api_row, text="Puerto:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(0, 6))
        self.api_port_var = tk.StringVar(value=str(self.app.config.api_server.port))
        api_port_ent = self._make_entry(api_row, self.api_port_var, font=("Consolas", 8))
        api_port_ent.configure(width=8)
        api_port_ent.pack(side=tk.LEFT, ipady=2)
        self.api_status_lbl = tk.Label(api_row, text="Inactivo", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8, "bold"))
        self.api_status_lbl.pack(side=tk.RIGHT)
        self.api_toggle_var = tk.BooleanVar(value=bool(self.app.config.api_server.enabled))
        _ModernToggle(
            c_api,
            "Activar servidor en 127.0.0.1",
            self.api_toggle_var,
            command=self._toggle_api_server_ui,
            bg=BG_SURFACE,
            wrap=True,
        ).pack(fill=tk.X, anchor="w")
        self._make_soft_btn(
            c_api, "📱 Vincular mi teléfono (HUD Móvil con clave)...", self._open_phone_link_dialog
        ).pack(fill=tk.X, pady=(6, 0))

        c_acts = self._make_card(f, "Acciones rápidas")
        self._make_primary_btn(
            c_acts, "🔒 Privacidad, Permisos y Conectores (Control Total)...", self._open_privacy_sovereignty_dialog
        ).pack(fill=tk.X, pady=2)
        self._make_soft_btn(
            c_acts, "📚 Base de Conocimiento Local (RAG FTS5)...", self._open_knowledge_base_dialog
        ).pack(fill=tk.X, pady=2)
        self._make_soft_btn(
            c_acts, "🩺 Diagnóstico del sistema (Doctor)...", self._open_doctor_dialog
        ).pack(fill=tk.X, pady=2)
        self._make_soft_btn(
            c_acts, "⏰ Programador de tareas (Cron)...", self._open_scheduler_dialog
        ).pack(fill=tk.X, pady=2)
        self._make_soft_btn(
            c_acts, "⟳ Buscar e instalar actualizaciones (GitHub)", self._open_updater_dialog
        ).pack(fill=tk.X, pady=2)
        self._make_btn(c_acts, "↻ Refrescar todo (config, modelos, skills)", self._refresh_all_async).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(c_acts, "📜 Historial de comandos y errores...", self._open_command_history_dialog).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(c_acts, "Gestionar VRAM y modelos en GPU", self._open_vram_dialog).pack(fill=tk.X, pady=2)
        self._make_btn(c_acts, "Limpiar historial de conversación", self._clear_chat).pack(fill=tk.X, pady=2)
        self._make_btn(c_acts, "Abrir Edge rápido con CDP (30 ms)", self._open_fast_edge).pack(fill=tk.X, pady=2)
        self._make_btn(
            c_acts, "Abrir carpeta del proyecto", lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT)])
        ).pack(fill=tk.X, pady=2)
        self._make_btn(
            c_acts,
            "Abrir carpeta de Memoria y Gems",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "memory")]),
        ).pack(fill=tk.X, pady=2)
        self._make_btn(c_acts, "Abrir archivo de logs", self._open_logs).pack(fill=tk.X, pady=2)

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_btn(
            btns,
            "Reiniciar Asistente de IA Local",
            self._restart_jarvis,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
        ).pack(fill=tk.X, pady=2)

    # ------------------------------------------------------------------
    # Modales interactivos
    # ------------------------------------------------------------------

    def _check_updates_async(self, silent: bool = True) -> None:
        if self._checking_updates:
            return
        self._checking_updates = True

        def worker() -> None:
            try:
                info = check_for_updates()
            except Exception as exc:
                info = UpdateInfo(ok=False, error=str(exc))
            finally:
                self._checking_updates = False
            self._enqueue("update_check", (info, silent))

        threading.Thread(target=worker, name="JarvisUpdateCheck", daemon=True).start()

    def _apply_update_badge(self, info: UpdateInfo, silent: bool = True) -> None:
        self._latest_update_info = info
        if info.ok and info.has_update:
            cnt = max(1, info.behind_count)
            self.update_btn.config(
                bg=GREEN_SOFT,
                fg=GREEN,
                hover_bg=_mix_hex(BG_CANVAS, GREEN, 0.28),
                border_color=GREEN,
            )
            self._sync_header_dynamic_labels()
            self._log_console(
                f"⬆ Nueva actualización disponible en GitHub ({cnt} cambio(s) nuevo(s) -> {info.remote_sha}). "
                "Haz clic en '⬆ Actualizar' en la barra superior para instalarla en 1 clic.",
                "ok",
            )
        elif info.ok:
            self.update_btn.config(
                bg=BG_ELEVATED,
                fg=FG_PRIMARY,
                hover_bg=BG_HOVER,
                border_color=BORDER,
            )
            self._sync_header_dynamic_labels()
            if not silent:
                self._log_console(f"✓ {self.assistant_name} está en la última versión ({info.local_sha}).", "info")

    def _open_updater_dialog(self) -> None:
        win = _DarkModal(self.root, f"Actualizaciones Automáticas — {self.assistant_name}", width=690, height=480)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text="Actualizaciones Automáticas desde GitHub",
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(11, 2))
        tk.Label(
            hdr,
            text="Detecta mejoras nuevas en WarMachine027/jarvis-agent y actualiza conservando tu config.yaml, memoria, sesiones y modelos.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        # Anclar pie y barra de progreso en la base ANTES del cuerpo expandible (evita recortes en pantallas 150% DPI)
        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))

        prog_card = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        prog_card.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(0, 6))
        prog_lbl = tk.Label(
            prog_card,
            text="Consultando estado del repositorio en GitHub...",
            bg=BG_SURFACE,
            fg=ACCENT_TEXT,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        prog_lbl.pack(fill=tk.X, padx=12, pady=(6, 3))
        prog_bar = ttk.Progressbar(prog_card, mode="determinate", maximum=100, style="Studio.Horizontal.TProgressbar")
        prog_bar.pack(fill=tk.X, padx=12, pady=(0, 8))

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(10, 6))

        ver_card = tk.Frame(body, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        ver_card.pack(fill=tk.X, pady=(0, 8))
        state_lbl = tk.Label(
            ver_card,
            text="⟳ Buscando actualizaciones...",
            bg=BG_SURFACE,
            fg=ACCENT_TEXT,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        )
        state_lbl.pack(fill=tk.X, padx=12, pady=(8, 2))
        ver_detail_lbl = tk.Label(
            ver_card,
            text=f"Versión instalada actualmente: {get_local_version_label()}",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Consolas", 8),
            anchor="w",
        )
        ver_detail_lbl.pack(fill=tk.X, padx=12, pady=(0, 8))

        tk.Label(
            body,
            text="NOVEDADES Y CAMBIOS DETECTADOS EN GITHUB",
            bg=BG_CANVAS,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", pady=(0, 3))
        c_wrap, c_txt = self._make_scrollable_text(
            body, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=12, pady=10
        )
        c_wrap.pack(fill=tk.BOTH, expand=True)

        state_box: dict[str, Any] = {"busy": False, "info": None}

        def _set_details(text: str) -> None:
            c_txt.config(state=tk.NORMAL)
            c_txt.delete("1.0", tk.END)
            c_txt.insert("1.0", text)
            c_txt.config(state=tk.DISABLED)

        def _render_info(info: UpdateInfo) -> None:
            state_box["info"] = info
            self._apply_update_badge(info, silent=True)
            if not info.ok:
                state_lbl.config(text="⚠ No se pudo verificar GitHub", fg=RED)
                ver_detail_lbl.config(text=f"Versión local: {get_local_version_label()}")
                prog_lbl.config(text="Revisa tu conexión a internet e inténtalo de nuevo.", fg="#fda4af")
                prog_bar.config(value=0)
                _set_details(f"Detalle del error:\n{info.error}")
                install_btn.config(state=tk.DISABLED, text="⬇ Actualizar y reiniciar")
                return

            ver_detail_lbl.config(
                text=f"Instalada: {info.local_sha or 'local'}   •   Última en GitHub (main): {info.remote_sha or 'N/D'}"
            )
            if info.has_update:
                cnt = max(1, info.behind_count)
                state_lbl.config(text=f"⬆ ¡Hay {cnt} actualización(es) lista(s) para instalar!", fg=GREEN)
                prog_lbl.config(
                    text="Pulsa '⬇ Actualizar y reiniciar ahora' para descargar, actualizar accesos directos y reiniciar.",
                    fg=GREEN,
                )
                prog_bar.config(value=0)
                lines = [f"Se descargarán e instalarán automáticamente {cnt} cambio(s) nuevo(s):\n"]
                for c in info.commits:
                    lines.append(f"  • [{c.get('sha', '')}] ({c.get('date', '')})  {c.get('message', '')}")
                lines.append(
                    "\nAl actualizar se conservan intactos:\n"
                    "  ✓ Tu configuración personal (config.yaml)\n"
                    "  ✓ Tus modelos de Ollama y voces locales (models/)\n"
                    "  ✓ Tu memoria, Gems y sesiones del navegador (data/)\n"
                    "  ✓ Se renueva el acceso directo único 'Jarvis' en tu Escritorio y se reinicia solo."
                )
                _set_details("\n".join(lines))
                install_btn.config(
                    state=tk.NORMAL,
                    text=f"⬇ Actualizar y reiniciar ahora ({cnt})",
                    bg=GREEN,
                    fg="#04130e",
                    hover_bg="#34d399",
                    border_color="#059669",
                )
            else:
                state_lbl.config(text=f"✓ {self.assistant_name} ya está actualizado a la última versión", fg=GREEN)
                prog_lbl.config(text="No hay cambios pendientes por descargar.", fg=FG_SECONDARY)
                prog_bar.config(value=100)
                _set_details(
                    f"Estás ejecutando la versión más reciente disponible en GitHub:\n\n"
                    f"  • Commit actual: {info.local_sha} — {info.local_summary}\n"
                    f"  • Rama remota:   origin/main ({info.remote_sha})\n\n"
                    "Cuando subas o se publique cualquier cambio nuevo en GitHub, este panel lo detectará automáticamente."
                )
                install_btn.config(
                    state=tk.DISABLED,
                    text="✓ Ya estás al día",
                    bg=ACCENT,
                    fg="#090b10",
                    hover_bg=ACCENT_BRIGHT,
                    border_color=ACCENT_HOVER,
                )

        def _do_check() -> None:
            if state_box["busy"]:
                return
            state_box["busy"] = True
            recheck_btn.config(state=tk.DISABLED, text="⟳ Comprobando...")
            install_btn.config(state=tk.DISABLED)
            state_lbl.config(text="⟳ Consultando GitHub...", fg=ACCENT_TEXT)
            prog_lbl.config(text="Conectando con github.com/WarMachine027/jarvis-agent...", fg=ACCENT_TEXT)
            prog_bar.config(value=15)
            _set_details("Comprobando commits recientes en origin/main...")

            def worker() -> None:
                info = check_for_updates()

                def done() -> None:
                    state_box["busy"] = False
                    if not win.winfo_exists():
                        self._apply_update_badge(info, silent=True)
                        return
                    recheck_btn.config(state=tk.NORMAL, text="⟳ Volver a comprobar")
                    _render_info(info)

                self.root.after(0, done)

            threading.Thread(target=worker, name="JarvisModalUpdateCheck", daemon=True).start()

        def _do_install() -> None:
            if state_box["busy"]:
                return
            state_box["busy"] = True
            install_btn.config(state=tk.DISABLED, text="⏳ Actualizando...")
            recheck_btn.config(state=tk.DISABLED)
            close_btn.config(state=tk.DISABLED)
            state_lbl.config(text="⏳ Descargando e instalando actualización...", fg=ACCENT_TEXT)

            def on_prog(msg: str, pct: int) -> None:
                if win.winfo_exists():
                    win.after(0, lambda m=msg, p=pct: (prog_lbl.config(text=m, fg=ACCENT_TEXT), prog_bar.config(value=p)))

            def worker() -> None:
                ok, detail = apply_update(progress_cb=on_prog)

                def done() -> None:
                    state_box["busy"] = False
                    if not win.winfo_exists():
                        return
                    if ok:
                        state_lbl.config(text=f"✓ ¡Actualizado a {detail}! Reiniciando...", fg=GREEN)
                        prog_lbl.config(
                            text=f"✓ Actualización {detail} instalada. Cerrando y abriendo la nueva versión...",
                            fg=GREEN,
                        )
                        prog_bar.config(value=100)
                        self._log_console(f"Actualización {detail} aplicada. Reiniciando aplicación...", "ok")
                        restart_updated_application()
                        self.root.after(400, self._on_close)
                    else:
                        state_lbl.config(text="✗ Error durante la actualización", fg=RED)
                        prog_lbl.config(text=detail, fg="#fda4af")
                        _set_details(f"No se pudo completar la actualización automática:\n\n{detail}")
                        recheck_btn.config(state=tk.NORMAL, text="⟳ Volver a comprobar")
                        close_btn.config(state=tk.NORMAL)
                        install_btn.config(state=tk.NORMAL, text="⬇ Reintentar actualización")

                self.root.after(0, done)

            threading.Thread(target=worker, name="JarvisApplyUpdate", daemon=True).start()

        recheck_btn = self._make_btn(foot, "⟳ Volver a comprobar", _do_check)
        recheck_btn.pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            foot,
            "Abrir repositorio en GitHub",
            lambda: webbrowser.open("https://github.com/WarMachine027/jarvis-agent"),
        ).pack(side=tk.LEFT)

        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT, padx=(6, 0))
        install_btn = self._make_primary_btn(foot, "⬇ Actualizar y reiniciar ahora", _do_install, padx=14, pady=5)
        install_btn.pack(side=tk.RIGHT)
        install_btn.config(state=tk.DISABLED)

        _do_check()

    def _open_model_manager_dialog(self, prefill_model: str = "") -> None:
        win = _DarkModal(self.root, "Gestor y Catálogo de Modelos de IA Locales (Ollama)", width=900, height=740)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Modelos de IA Locales — Catálogo Completo (Ollama)", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text=f"{len(MODEL_CATALOG)} modelos de Google, Qwen, Meta, DeepSeek, Mistral, Microsoft, OpenAI, NVIDIA, IBM y comunidad abierta.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        # ---- Pie del modal anclado ABAJO ANTES de body para que NUNCA quede recortado en pantallas DPI 125-150% ----
        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(2, 8))
        self._make_btn(foot, "ollama.com/library", lambda: webbrowser.open("https://ollama.com/library")).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(
            foot,
            "Abrir PowerShell (ollama list)",
            lambda: subprocess.Popen(["cmd", "/c", "start", "powershell", "-NoExit", "-Command", "ollama list"]),
        ).pack(side=tk.LEFT)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=6)

        # ---- 1. Modelos instalados ----
        tk.Label(body, text="MODELOS INSTALADOS EN TU PC", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", pady=(0, 2)
        )
        lwrap = tk.Frame(body, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER)
        lwrap.pack(fill=tk.X, pady=(0, 5))
        m_list = tk.Listbox(
            lwrap,
            height=3,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Consolas", 9),
        )
        m_list.pack(fill=tk.X, padx=8, pady=4)

        def _installed_tags() -> set[str]:
            return {m.get("name", "") for m in self._installed_models if m.get("name")}

        def _is_tag_installed(tag: str) -> bool:
            inst = _installed_tags()
            return any(n == tag or n.startswith(f"{tag}:") or tag.startswith(f"{n}:") for n in inst)

        def _fill_installed() -> None:
            m_list.delete(0, tk.END)
            if not self._installed_models:
                m_list.insert(tk.END, "  (No se detectaron modelos — verifica que Ollama esté abierto)")
            for m in self._installed_models:
                mark = "★ " if m.get("name") == self.app.config.llm.model else "  "
                m_list.insert(tk.END, f"{mark}{m.get('name')}   ({m.get('size_gb', 0)} GB)")

        _fill_installed()

        def _use_selected() -> None:
            sel = m_list.curselection()
            if not sel or sel[0] >= len(self._installed_models):
                return
            self._switch_model_with_prompt(self._installed_models[sel[0]]["name"], close_parent=win)

        def _uninstall_selected() -> None:
            sel = m_list.curselection()
            if not sel or sel[0] >= len(self._installed_models):
                prog_lbl.config(text="⚠ Selecciona primero un modelo de la lista superior para desinstalar.", fg=ACCENT)
                return
            _uninstall_model_tag(self._installed_models[sel[0]]["name"])

        l_btns = tk.Frame(body, bg=BG_CANVAS)
        l_btns.pack(fill=tk.X, pady=(0, 8))
        self._make_primary_btn(l_btns, "Usar seleccionado", _use_selected).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            l_btns,
            "🗑 Desinstalar seleccionado",
            _uninstall_selected,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_soft_btn(
            l_btns, "⏻ Cerrar VRAM (0 MB)", lambda: (self._release_vram_async(), self._refresh_status_async())
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            l_btns, "↻ Actualizar", lambda: (self._refresh_models_async(), win.after(600, lambda: (_fill_installed(), _render_catalog())))
        ).pack(side=tk.RIGHT)

        # ---- 2. Presupuesto de VRAM (Slider) + Recomendación inteligente ----
        vram_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2)
        vram_rc.pack(fill=tk.X, pady=(0, 6))
        vram_card = vram_rc.body
        vtop = tk.Frame(vram_card, bg=BG_SURFACE)
        vtop.pack(fill=tk.X, padx=12, pady=(6, 2))
        tk.Label(
            vtop,
            text="VRAM / MEMORIA QUE QUIERES DESTINAR (0 GB = SOLO CPU / PORTÁTIL)",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(side=tk.LEFT)
        filter_by_vram_var = tk.BooleanVar(value=True)
        _ModernToggle(
            vtop,
            "Ocultar modelos que excedan mi VRAM",
            filter_by_vram_var,
            command=lambda: _render_catalog(),
            bg=BG_SURFACE,
            font=("Segoe UI", 7),
        ).pack(side=tk.RIGHT)

        vram_var = tk.DoubleVar(value=12.0)
        v_slider_row = tk.Frame(vram_card, bg=BG_SURFACE)
        v_slider_row.pack(fill=tk.X, padx=12, pady=(0, 2))
        _ModernSlider(v_slider_row, vram_var, from_=0.0, to=48.0, resolution=1.0, fmt="{:.0f} GB", bg=BG_SURFACE).pack(
            fill=tk.X
        )

        rec_lbl = tk.Label(
            vram_card,
            text="",
            bg=BG_SURFACE,
            fg=ACCENT_TEXT,
            font=("Segoe UI", 8, "bold"),
            justify=tk.LEFT,
            anchor="w",
        )
        rec_lbl.pack(fill=tk.X, padx=12, pady=(0, 6))
        vram_card.bind(
            "<Configure>",
            lambda e, lbl=rec_lbl: lbl.configure(wraplength=max(240, e.width - 28)) if e.width > 120 else None,
            add="+",
        )

        # ---- 3. Barra de filtros multicriterio ----
        fbar = tk.Frame(body, bg=BG_CANVAS)
        fbar.pack(fill=tk.X, pady=(0, 5))

        provider_var = tk.StringVar(value="Todos")
        size_var = tk.StringVar(value="Cualquiera")
        cap_var = tk.StringVar(value="Todas")
        sort_var = tk.StringVar(value="Recomendado")
        search_var = tk.StringVar(value="")

        def _make_filter_combo(lbl_txt: str, var: tk.StringVar, values: list[str] | tuple[str, ...], width: int) -> None:
            grp = tk.Frame(fbar, bg=BG_CANVAS)
            grp.pack(side=tk.LEFT, padx=(0, 6))
            tk.Label(grp, text=lbl_txt, bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
            cb = ttk.Combobox(grp, textvariable=var, values=list(values), state="readonly", width=width)
            cb.pack()
            cb.bind("<<ComboboxSelected>>", lambda _e: _render_catalog())

        _make_filter_combo("CREADOR", provider_var, ALL_PROVIDERS, 10)
        _make_filter_combo("PESO MÁX.", size_var, ("Cualquiera", "≤ 2 GB", "≤ 4 GB", "≤ 8 GB", "≤ 12 GB", "≤ 20 GB"), 8)
        _make_filter_combo("CAPACIDAD", cap_var, ("Todas", "Visión", "Tools", "Código", "Razonamiento", "Solo CPU"), 9)
        _make_filter_combo("ORDENAR", sort_var, ("Recomendado", "Menor peso", "Mayor capacidad", "Mejor para portátil (CPU)", "Alfabético (A–Z)"), 12)

        sgrp = tk.Frame(fbar, bg=BG_CANVAS)
        sgrp.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(sgrp, text="BUSCAR", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        sent = self._make_entry(sgrp, search_var, font=("Segoe UI", 8))
        sent.pack(fill=tk.X, ipady=3)

        count_lbl = tk.Label(body, text="", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold"), anchor="w")
        count_lbl.pack(fill=tk.X, pady=(0, 3))

        # ---- 5. Barra de descarga y progreso (anclada ABAJO de body antes del catálogo scrollable) ----
        guide_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER_FOCUS, radius=11, pad=2)
        guide_rc.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 2))
        guide = guide_rc.body
        dl_row = tk.Frame(guide, bg=BG_SURFACE)
        dl_row.pack(fill=tk.X, padx=12, pady=(7, 3))
        tk.Label(dl_row, text="Tag a instalar:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        pull_var = tk.StringVar(value=prefill_model or "gemma4:e2b")
        self._make_entry(dl_row, pull_var).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3, padx=(0, 6))

        prog_lbl = tk.Label(
            guide,
            text="Selecciona 'Descargar' en cualquier tarjeta o escribe un tag arriba para ver el progreso en vivo.",
            bg=BG_SURFACE,
            fg=ACCENT_TEXT,
            font=("Consolas", 8, "bold"),
            justify=tk.LEFT,
            anchor="w",
        )
        prog_lbl.pack(fill=tk.X, padx=12, pady=(0, 3))
        guide.bind(
            "<Configure>",
            lambda e, lbl=prog_lbl: lbl.configure(wraplength=max(240, e.width - 28)) if e.width > 120 else None,
            add="+",
        )
        prog_bar = ttk.Progressbar(guide, style="Studio.Horizontal.TProgressbar", mode="determinate", maximum=100)
        prog_bar.pack(fill=tk.X, padx=12, pady=(0, 8))

        # ---- 4. Lista scrollable de tarjetas (ocupa el espacio flexible restante) ----
        cat_rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        cat_rc.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(0, 2))
        cat_outer = cat_rc.body

        cat_canvas = tk.Canvas(cat_outer, bg=BG_INPUT, highlightthickness=0, bd=0, height=160)
        cat_sb = ttk.Scrollbar(cat_outer, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=cat_canvas.yview)
        cat_inner = tk.Frame(cat_canvas, bg=BG_INPUT)
        cat_win_id = cat_canvas.create_window((0, 0), window=cat_inner, anchor="nw")
        cat_canvas.configure(yscrollcommand=cat_sb.set)
        cat_sb.pack(side=tk.RIGHT, fill=tk.Y)
        cat_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        cat_inner.bind("<Configure>", lambda _e: cat_canvas.configure(scrollregion=cat_canvas.bbox("all")))
        cat_canvas.bind("<Configure>", lambda e: cat_canvas.itemconfig(cat_win_id, width=e.width))
        self._bind_touch_pan(cat_canvas)

        card_pull_btns: dict[str, Any] = {}

        def _sync_installed_now() -> None:
            """Consulta Ollama en segundo plano y refresca de inmediato la lista de instalados y las tarjetas."""
            def _fetch() -> None:
                self.app.llm.ensure_server_running(wait_seconds=4.0)
                fresh = self.app.llm.list_models()
                self._enqueue("models", fresh)
                try:
                    if win.winfo_exists():
                        win.after(0, lambda f=fresh: (self._apply_models_list(f), _fill_installed(), _render_catalog()))
                except (tk.TclError, RuntimeError):
                    pass

            threading.Thread(target=_fetch, daemon=True).start()

        def _set_bar_indeterminate(active: bool) -> None:
            if active:
                if str(prog_bar.cget("mode")) != "indeterminate":
                    prog_bar.config(mode="indeterminate")
                    prog_bar.start(14)
            else:
                try:
                    prog_bar.stop()
                except Exception:
                    pass
                if str(prog_bar.cget("mode")) != "determinate":
                    prog_bar.config(mode="determinate")

        def _sync_pull_ui(rerender: bool = False) -> None:
            if not win.winfo_exists():
                return
            with self._model_pull_lock:
                act = self._model_pull_active_tag
                pct = self._model_pull_pct
                msg = self._model_pull_msg
                fg = self._model_pull_msg_fg or ACCENT_TEXT
                cancelling = bool(self._model_pull_cancel_ev is not None and self._model_pull_cancel_ev.is_set())
            prog_lbl.config(text=msg, fg=fg)
            if act and pct is None:
                _set_bar_indeterminate(True)
            else:
                _set_bar_indeterminate(False)
                prog_bar["value"] = int(pct) if pct is not None else 0
            if act:
                pull_btn.config(state=tk.DISABLED, text="Descargando...")
                cancel_pull_btn.config(
                    state=tk.DISABLED if cancelling else tk.NORMAL,
                    text="Cancelando..." if cancelling else "✕ Cancelar",
                )
                cb_ref = card_pull_btns.get(act)
                if cb_ref is not None and cb_ref.winfo_exists():
                    cb_ref.config(
                        state=tk.DISABLED,
                        text=f"⏳ {pct}%" if pct is not None else "⏳ ...",
                    )
            else:
                pull_btn.config(state=tk.NORMAL, text="Descargar (ollama pull)")
                cancel_pull_btn.config(state=tk.DISABLED, text="✕ Cancelar")
            if rerender:
                self._apply_models_list(self._installed_models)
                _fill_installed()
                _render_catalog()

        def _cancel_active_pull() -> None:
            with self._model_pull_lock:
                ev = self._model_pull_cancel_ev
                tag = self._model_pull_active_tag
                if ev is None or not tag:
                    return
                ev.set()
                self._model_pull_msg = f"⏹ Cancelando descarga de '{tag}'..."
                self._model_pull_msg_fg = RED
            self._log_console(f"Cancelando descarga de modelo Ollama: {tag}...", "warn")
            _sync_pull_ui(False)

        def _start_pull(target_override: str = "") -> None:
            target = (target_override or pull_var.get()).strip()
            if not target:
                return
            with self._model_pull_lock:
                if self._model_pull_active_tag:
                    busy_tag = self._model_pull_active_tag
                    self._model_pull_msg = f"⏳ Ya se está descargando '{busy_tag}'. Espera o pulsa '✕ Cancelar'."
                    self._model_pull_msg_fg = ACCENT_BRIGHT
                    already = True
                else:
                    cancel_ev = threading.Event()
                    self._model_pull_active_tag = target
                    self._model_pull_pct = 0
                    self._model_pull_cancel_ev = cancel_ev
                    self._model_pull_msg = f"⏳ Iniciando descarga de '{target}' en Ollama..."
                    self._model_pull_msg_fg = ACCENT_BRIGHT
                    already = False
            if already:
                _sync_pull_ui(False)
                return
            pull_var.set(target)
            _sync_pull_ui(False)

            def _worker() -> None:
                def _cb(status: str, pct: Optional[int]) -> None:
                    with self._model_pull_lock:
                        if self._model_pull_active_tag != target:
                            return
                        if cancel_ev.is_set():
                            return
                        self._model_pull_pct = pct
                        if pct is not None:
                            self._model_pull_msg = f"⬇ [{target}] {status} ({pct}%)"
                        else:
                            self._model_pull_msg = f"⏳ [{target}] {status}"
                        self._model_pull_msg_fg = ACCENT_TEXT
                    self._enqueue(
                        "call",
                        lambda: self._model_pull_ui_cb(False) if self._model_pull_ui_cb is not None else None,
                    )

                self.app.llm.ensure_server_running(wait_seconds=6.0)
                ok = self.app.llm.pull_model(target, progress_cb=_cb, cancel_event=cancel_ev)
                fresh_models = self.app.llm.list_models()
                self._enqueue("models", fresh_models)
                inst_now = {m.get("name", "") for m in fresh_models if m.get("name")}
                is_inst = any(n == target or n.startswith(f"{target}:") or target.startswith(f"{n}:") for n in inst_now)

                with self._model_pull_lock:
                    was_cancelled = cancel_ev.is_set()
                    self._model_pull_active_tag = ""
                    self._model_pull_cancel_ev = None
                    if was_cancelled:
                        self._model_pull_pct = 0
                        self._model_pull_msg = f"⏹ Descarga de '{target}' cancelada por el usuario."
                        self._model_pull_msg_fg = ACCENT_BRIGHT
                        log_msg, log_kind = f"Descarga de modelo cancelada: {target}", "warn"
                    elif ok and is_inst:
                        self._model_pull_pct = 100
                        self._model_pull_msg = f"✓ '{target}' instalado correctamente en Ollama. Haz clic en 'Usar ahora' para activarlo."
                        self._model_pull_msg_fg = GREEN
                        log_msg, log_kind = f"Modelo Ollama instalado: {target}", "ok"
                    else:
                        self._model_pull_pct = 0
                        self._model_pull_msg = f"✗ No se pudo completar la descarga de '{target}'. Verifica tu conexión o el tag."
                        self._model_pull_msg_fg = RED
                        log_msg, log_kind = f"Error descargando modelo: {target}", "err"

                self._enqueue("call", lambda m=log_msg, k=log_kind: self._log_console(m, k))
                self._enqueue(
                    "call",
                    lambda: self._model_pull_ui_cb(True) if self._model_pull_ui_cb is not None else None,
                )

            threading.Thread(target=_worker, name=f"OllamaPull-{target}", daemon=True).start()

        cancel_pull_btn = self._make_btn(
            dl_row,
            "✕ Cancelar",
            _cancel_active_pull,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=9,
            pady=4,
        )
        cancel_pull_btn.config(state=tk.DISABLED)
        cancel_pull_btn.pack(side=tk.RIGHT, padx=(6, 0))
        pull_btn = self._make_primary_btn(dl_row, "Descargar (ollama pull)", _start_pull)
        pull_btn.pack(side=tk.RIGHT)
        self._model_pull_ui_cb = _sync_pull_ui

        def _on_model_modal_close() -> None:
            with self._model_pull_lock:
                act = self._model_pull_active_tag
                pct = self._model_pull_pct
            if not act:
                if self._model_pull_ui_cb is _sync_pull_ui:
                    self._model_pull_ui_cb = None
                win.destroy()
                return

            pct_txt = f" ({pct}%)" if pct is not None else ""
            prompt = _DarkModal(win, "Descarga de modelo en curso", width=490, height=210)
            p_body = tk.Frame(prompt, bg=BG_CANVAS)
            p_body.pack(fill=tk.BOTH, expand=True, padx=18, pady=14)
            tk.Label(
                p_body,
                text=f"⏳ Se está descargando '{act}'{pct_txt}",
                bg=BG_CANVAS,
                fg="#ffffff",
                font=("Segoe UI", 10, "bold"),
                anchor="w",
            ).pack(fill=tk.X, pady=(0, 6))
            tk.Label(
                p_body,
                text=(
                    "¿Deseas cancelar la descarga o dejarla continuar en segundo plano?\n"
                    "Si continúa, puedes reabrir esta ventana para ver el progreso o cancelarla."
                ),
                bg=BG_CANVAS,
                fg=FG_SECONDARY,
                font=("Segoe UI", 8),
                justify=tk.LEFT,
                wraplength=445,
                anchor="w",
            ).pack(fill=tk.X, pady=(0, 14))
            p_btns = tk.Frame(p_body, bg=BG_CANVAS)
            p_btns.pack(fill=tk.X, side=tk.BOTTOM)

            def _keep_bg() -> None:
                if self._model_pull_ui_cb is _sync_pull_ui:
                    self._model_pull_ui_cb = None
                self._log_console(
                    f"Descarga de '{act}' continúa en segundo plano. Reabre 'Añadir / Cambiar modelo' para ver el progreso o cancelarla.",
                    "info",
                )
                prompt.destroy()
                win.destroy()

            def _cancel_and_close() -> None:
                _cancel_active_pull()
                if self._model_pull_ui_cb is _sync_pull_ui:
                    self._model_pull_ui_cb = None
                prompt.destroy()
                win.destroy()

            self._make_primary_btn(p_btns, "Continuar en 2º plano", _keep_bg, padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
            self._make_btn(
                p_btns,
                "Cancelar descarga",
                _cancel_and_close,
                bg=RED_SOFT,
                fg="#fda4af",
                hover_bg=RED_HOVER,
                border_color="#5b1f2d",
                padx=10,
                pady=4,
            ).pack(side=tk.LEFT)
            self._make_soft_btn(p_btns, "Seguir aquí", prompt.destroy, padx=10, pady=4).pack(side=tk.RIGHT)

        win.protocol("WM_DELETE_WINDOW", _on_model_modal_close)
        close_btn.config(command=_on_model_modal_close)

        def _uninstall_model_tag(tag: str) -> None:
            m_info = next((m for m in self._installed_models if m.get("name") == tag), None)
            size_gb = float(m_info.get("size_gb", 0) or 0) if m_info else 0.0
            size_txt = f" (~{size_gb:.1f} GB)" if size_gb > 0 else ""

            is_active = tag == self.app.config.llm.model
            others = [m.get("name", "") for m in self._installed_models if m.get("name") and m.get("name") != tag]
            if is_active and not others:
                prog_lbl.config(
                    text=f"⚠ '{tag}' es el único modelo instalado. Instala otro antes de eliminarlo.",
                    fg=ACCENT,
                )
                return

            extra_msg = (
                f"\n\nNota: '{tag}' está activo; se cambiará automáticamente a '{others[0]}'."
                if is_active
                else ""
            )
            if not self._ask_rounded_confirm(
                "Desinstalar modelo de Ollama",
                f"¿Eliminar el modelo local '{tag}'{size_txt} de tu disco para liberar espacio?{extra_msg}",
                parent=win,
                yes_text="Sí, desinstalar",
                no_text="Cancelar",
            ):
                return

            prog_lbl.config(text=f"⏳ Desinstalando '{tag}'...", fg=ACCENT_TEXT)

            def _del_worker() -> None:
                if is_active:
                    try:
                        self.app.llm.unload_vram(tag)
                    except Exception:
                        pass
                ok = self.app.llm.delete_model(tag)
                fresh = self.app.llm.list_models()

                def _del_done() -> None:
                    if not win.winfo_exists():
                        return
                    if ok:
                        if is_active and others:
                            new_m = others[0]
                            self.app.config.llm.model = new_m
                            self.model_var.set(new_m)
                            save_config(self.app.config, self.config_path)
                            self._apply_window_identity()
                            self.model_pill.config(text=f"⬡ {new_m}")
                            self._refresh_capabilities_async(new_m)
                        self._apply_models_list(fresh)
                        _fill_installed()
                        _render_catalog()
                        self._refresh_status_async()
                        prog_lbl.config(
                            text=f"✓ Modelo '{tag}' desinstalado{size_txt}. Espacio liberado.",
                            fg=GREEN,
                        )
                        self._log_console(f"Modelo Ollama desinstalado: {tag}{size_txt}", "warn")
                    else:
                        prog_lbl.config(text=f"✗ No se pudo eliminar '{tag}'.", fg=RED)

                win.after(0, _del_done)

            threading.Thread(target=_del_worker, name=f"OllamaDelete-{tag}", daemon=True).start()

        def _max_size_from_combo() -> Optional[float]:
            val = size_var.get()
            return {"≤ 2 GB": 2.0, "≤ 4 GB": 4.0, "≤ 8 GB": 8.0, "≤ 12 GB": 12.0, "≤ 20 GB": 20.0}.get(val)

        _render_job: dict[str, Optional[str]] = {"id": None}

        def _schedule_render(*_args: Any) -> None:
            if _render_job["id"] is not None:
                try:
                    win.after_cancel(_render_job["id"])
                except Exception:
                    pass
            if win.winfo_exists():
                _render_job["id"] = win.after(90, _render_catalog)

        def _render_catalog() -> None:
            _render_job["id"] = None
            if not win.winfo_exists():
                return
            card_pull_btns.clear()
            for w in cat_inner.winfo_children():
                w.destroy()

            vram_budget = float(vram_var.get())
            rec_item, rec_msg = recommend_for_vram(vram_budget)
            rec_tag = rec_item.tag if rec_item else ""
            rec_lbl.config(text=f"★ Recomendación ({int(vram_budget)} GB VRAM): {rec_msg}")

            prov = provider_var.get()
            max_sz = _max_size_from_combo()
            cap = cap_var.get()
            q = search_var.get().strip().lower()
            hide_over = bool(filter_by_vram_var.get())

            def _matches(it: ModelCatalogItem) -> bool:
                if prov != "Todos" and it.provider != prov:
                    return False
                if max_sz is not None and it.size_gb > max_sz:
                    return False
                if hide_over and it.min_vram_gb > vram_budget:
                    return False
                if cap == "Visión" and not it.vision:
                    return False
                if cap == "Tools" and not it.tools:
                    return False
                if cap == "Código" and not it.coding:
                    return False
                if cap == "Razonamiento" and not it.reasoning:
                    return False
                if cap == "Solo CPU" and it.min_vram_gb > 0:
                    return False
                if q:
                    blob = f"{it.tag} {it.provider} {it.best_for} {it.audience} {it.hw_label}".lower()
                    if q not in blob:
                        return False
                return True

            shown = [it for it in MODEL_CATALOG if _matches(it)]
            order = sort_var.get()
            if order == "Menor peso":
                shown.sort(key=lambda it: (it.size_gb, it.tag))
            elif order == "Mayor capacidad":
                shown.sort(key=lambda it: (-it.size_gb, it.tag))
            elif order == "Mejor para portátil (CPU)":
                shown.sort(key=lambda it: (it.min_vram_gb > 0, not it.tools, it.size_gb, it.tag))
            elif order == "Alfabético (A–Z)":
                shown.sort(key=lambda it: it.tag.lower())
            else:  # Recomendado
                shown.sort(key=lambda it: (it.tag != rec_tag, it.min_vram_gb > vram_budget, -(it.size_gb if it.min_vram_gb <= vram_budget else -it.size_gb), it.tag))

            count_lbl.config(
                text=f"Mostrando {len(shown)} de {len(MODEL_CATALOG)} modelos  ·  VRAM máx.: {int(vram_budget)} GB"
                + (" (filtro activo)" if hide_over else "")
            )

            if not shown:
                tk.Label(
                    cat_inner,
                    text="Ningún modelo coincide con los filtros actuales.\nPrueba subir el slider de VRAM o desactivar 'Ocultar modelos que excedan mi VRAM'.",
                    bg=BG_INPUT,
                    fg=FG_MUTED,
                    font=("Segoe UI", 9),
                    justify=tk.CENTER,
                    pady=28,
                ).pack(fill=tk.X)
                return

            for it in shown:
                installed = _is_tag_installed(it.tag)
                is_active = it.tag == self.app.config.llm.model
                is_rec = it.tag == rec_tag
                card_border = BORDER_FOCUS if (is_active or is_rec) else BORDER
                card_rc = _RoundedCard(cat_inner, bg=BG_SURFACE, parent_bg=BG_INPUT, border_color=card_border, radius=11, pad=2)
                card_rc.pack(fill=tk.X, padx=8, pady=(5, 0))
                card = card_rc.body

                top = tk.Frame(card, bg=BG_SURFACE)
                top.pack(fill=tk.X, padx=10, pady=(6, 2))
                prefix = "★ " if is_active else ("✦ " if is_rec else "")
                tk.Label(
                    top,
                    text=f"{prefix}{it.tag}",
                    bg=BG_SURFACE,
                    fg=ACCENT_BRIGHT if (is_active or is_rec or it.provider == "Google") else FG_PRIMARY,
                    font=("Consolas", 9, "bold"),
                ).pack(side=tk.LEFT)
                tk.Label(top, text=f" {it.provider} ", bg=BG_ELEVATED, fg=FG_SECONDARY, font=("Segoe UI", 7, "bold"), padx=4).pack(
                    side=tk.LEFT, padx=(6, 3)
                )
                tier_bg = GREEN_SOFT if it.tier in ("ultra", "laptop") else ACCENT_SOFT
                tier_fg = GREEN if it.tier in ("ultra", "laptop") else ACCENT_TEXT
                tk.Label(top, text=f" {TIER_LABELS.get(it.tier, it.tier.upper())} ", bg=tier_bg, fg=tier_fg, font=("Segoe UI", 7, "bold"), padx=4).pack(
                    side=tk.LEFT, padx=2
                )
                if is_rec:
                    tk.Label(top, text=" RECOMENDADO ", bg=ACCENT, fg="#090b10", font=("Segoe UI", 6, "bold"), padx=4).pack(
                        side=tk.LEFT, padx=3
                    )
                if installed:
                    tk.Label(top, text=" ✓ INSTALADO ", bg=GREEN_SOFT, fg=GREEN, font=("Segoe UI", 6, "bold"), padx=4).pack(
                        side=tk.LEFT, padx=3
                    )

                caps = []
                if it.vision:
                    caps.append("👁 Visión")
                if it.tools:
                    caps.append("🛠 Tools")
                if it.coding:
                    caps.append("💻 Código")
                if it.reasoning:
                    caps.append("🧠 Raz.")
                if caps:
                    tk.Label(top, text=" · ".join(caps), bg=BG_SURFACE, fg=BLUE_INFO, font=("Segoe UI", 7, "bold")).pack(
                        side=tk.LEFT, padx=6
                    )

                if installed:
                    if not is_active:
                        self._make_btn(
                            top,
                            "Desinstalar",
                            lambda t=it.tag: _uninstall_model_tag(t),
                            bg=RED_SOFT,
                            fg="#fda4af",
                            hover_bg=RED_HOVER,
                            border_color="#5b1f2d",
                            padx=7,
                            pady=2,
                        ).pack(side=tk.RIGHT, padx=(4, 0))
                    self._make_soft_btn(
                        top,
                        "★ Activo" if is_active else "Usar ahora",
                        lambda t=it.tag: self._switch_model_with_prompt(t, close_parent=win),
                        padx=8,
                        pady=2,
                    ).pack(side=tk.RIGHT)
                else:
                    with self._model_pull_lock:
                        is_downloading = self._model_pull_active_tag == it.tag
                        dl_pct = self._model_pull_pct
                    dl_txt = (
                        f"⏳ {dl_pct}%"
                        if (is_downloading and dl_pct is not None)
                        else ("⏳ ..." if is_downloading else "Descargar")
                    )
                    cbtn = self._make_primary_btn(top, dl_txt, lambda t=it.tag: _start_pull(t), padx=9, pady=2)
                    if is_downloading:
                        cbtn.config(state=tk.DISABLED)
                    cbtn.pack(side=tk.RIGHT)
                    card_pull_btns[it.tag] = cbtn

                vram_tag = "Solo CPU (0 GB)" if it.min_vram_gb == 0 else f"≥ {int(it.min_vram_gb)} GB VRAM"
                meta = tk.Frame(card, bg=BG_SURFACE)
                meta.pack(fill=tk.X, padx=10, pady=(1, 6))
                tk.Label(
                    meta,
                    text=f"Peso: {it.size_label}   •   Mín.: {vram_tag}   •   HW: {it.hw_label}",
                    bg=BG_SURFACE,
                    fg=FG_PRIMARY,
                    font=("Segoe UI", 7, "bold"),
                    anchor="w",
                ).pack(fill=tk.X)
                tk.Label(
                    meta,
                    text=f"{it.best_for}  —  Ideal para: {it.audience}",
                    bg=BG_SURFACE,
                    fg=FG_SECONDARY,
                    font=("Segoe UI", 8),
                    justify=tk.LEFT,
                    wraplength=800,
                    anchor="w",
                ).pack(fill=tk.X, pady=(1, 0))
            tk.Frame(cat_inner, bg=BG_INPUT, height=8).pack()
            cat_canvas.yview_moveto(0)

        vram_var.trace_add("write", _schedule_render)
        search_var.trace_add("write", _schedule_render)
        _render_catalog()
        _sync_pull_ui(False)
        _sync_installed_now()

    def _open_voice_clone_dialog(self) -> None:
        """Modal con las 2 opciones locales de voz propia: clonación rápida XTTS-v2 (WAV) e importación Piper (.onnx + .json)."""
        import shutil
        import wave
        import numpy as np
        import sounddevice as sd

        custom_dir = PROJECT_ROOT / "models" / "voices_custom"
        piper_dir = PROJECT_ROOT / "models" / "piper"
        custom_dir.mkdir(parents=True, exist_ok=True)
        piper_dir.mkdir(parents=True, exist_ok=True)

        win = _DarkModal(self.root, "Clonar o Importar Mi Voz (100% Local)", width=780, height=660)
        hdr_card = _RoundedCard(win, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2)
        hdr_card.pack(side=tk.TOP, fill=tk.X, padx=16, pady=(12, 0))
        hdr = hdr_card.body
        tk.Label(hdr, text="Tu Propia Voz — Clonación e Importación Local", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2)
        )
        tk.Label(
            hdr,
            text="Opción 1 (XTTS-v2, 12–15 s): zero-shot, NO exige transcripción (analiza tu timbre).  Opción 2 (Piper .onnx): usa audio + transcripción entrenada.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        self._make_btn(foot, "Abrir models/voices_custom", lambda: subprocess.Popen(["explorer.exe", str(custom_dir)])).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(foot, "Abrir models/piper", lambda: subprocess.Popen(["explorer.exe", str(piper_dir)])).pack(side=tk.LEFT)
        self._make_btn(foot, "Cerrar", win.close_animated).pack(side=tk.RIGHT)

        nb_card = _RoundedCard(win, bg=BG_SIDEBAR, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True)
        nb_card.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)
        nb = ttk.Notebook(nb_card.body)
        nb.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # ---------------- TAB 1: Clonación rápida XTTS-v2 (WAV 10–20 s) ----------------
        t_xtts = ttk.Frame(nb)
        nb.add(t_xtts, text="Opción 1: Clonación rápida (WAV 12 s)")

        x_card_rc = _RoundedCard(t_xtts, bg=BG_SURFACE, parent_bg=BG_SIDEBAR, border_color=BORDER, radius=11, pad=2)
        x_card_rc.pack(fill=tk.X, padx=10, pady=(10, 6))
        x_card = x_card_rc.body
        xtts_status_lbl = tk.Label(
            x_card,
            text="Motor XTTS-v2: INSTALADO ✓" if is_xtts_installed() else "Motor XTTS-v2: No instalado (opcional, ~2–4 GB; ideal con GPU NVIDIA)",
            bg=BG_SURFACE,
            fg=GREEN if is_xtts_installed() else ACCENT_TEXT,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        xtts_status_lbl.pack(side=tk.LEFT, padx=12, pady=8, fill=tk.X, expand=True)

        def _install_xtts() -> None:
            if is_xtts_installed():
                return
            xtts_install_btn.config(state=tk.DISABLED, text="Instalando...")
            clone_log_lbl.config(text="Instalando PyTorch + Torchaudio + Coqui TTS (sin límite de tiempo)...", fg=ACCENT_TEXT)

            def worker() -> None:
                py_exe = str(PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")
                if not Path(py_exe).exists():
                    py_exe = sys.executable

                # Detectar GPU NVIDIA para elegir el wheel ligero de CPU (~200 MB) o CUDA (~2 GB)
                has_gpu = False
                try:
                    out = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                        text=True,
                        timeout=3,
                        creationflags=0x08000000,
                    ).strip()
                    has_gpu = bool(out)
                except Exception:
                    has_gpu = False

                torch_idx = "https://download.pytorch.org/whl/cu124" if has_gpu else "https://download.pytorch.org/whl/cpu"
                cmds = [
                    ([py_exe, "-m", "pip", "install", "torch", "torchaudio", "--index-url", torch_idx], "Instalando PyTorch + Torchaudio..."),
                    ([py_exe, "-m", "pip", "install", "coqui-tts"], "Instalando coqui-tts..."),
                ]
                ok = True
                last_err = ""
                for cmd, label in cmds:
                    if win.winfo_exists():
                        win.after(0, lambda l=label: clone_log_lbl.config(text=l, fg=ACCENT_TEXT))
                    proc = subprocess.run(
                        cmd,
                        cwd=str(PROJECT_ROOT),
                        capture_output=True,
                        text=True,
                        timeout=None,
                        creationflags=0x08000000,
                    )
                    if proc.returncode != 0:
                        ok = False
                        lines = (proc.stderr or proc.stdout or "Error desconocido").strip().splitlines()
                        last_err = lines[-1] if lines else "Error desconocido"
                        break

                def done() -> None:
                    if not win.winfo_exists():
                        return
                    if ok and is_xtts_installed():
                        xtts_status_lbl.config(text="Motor XTTS-v2: INSTALADO ✓", fg=GREEN)
                        xtts_install_btn.config(state=tk.DISABLED, text="✓ Instalado")
                        clone_log_lbl.config(text="✓ Motor XTTS-v2 instalado completo (PyTorch + Torchaudio + Coqui).", fg=GREEN)
                    else:
                        xtts_install_btn.config(state=tk.NORMAL, text="Reintentar instalación")
                        clone_log_lbl.config(text=f"✗ Error instalando XTTS-v2: {last_err}", fg=RED)

                win.after(0, done)

            threading.Thread(target=worker, daemon=True).start()

        xtts_install_btn = self._make_soft_btn(
            x_card,
            "✓ Instalado" if is_xtts_installed() else "Instalar motor XTTS-v2",
            _install_xtts,
            padx=10,
            pady=3,
        )
        xtts_install_btn.pack(side=tk.RIGHT, padx=10, pady=6)
        if is_xtts_installed():
            xtts_install_btn.config(state=tk.DISABLED)

        # Nombre del perfil + 3 modos guiados de grabación / transcripción
        form = tk.Frame(t_xtts, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        form.pack(fill=tk.X, padx=10, pady=(0, 6))
        tk.Label(form, text="1. NOMBRE DE LA VOZ (SIN ESPACIOS)", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", padx=12, pady=(7, 2)
        )
        cname_var = tk.StringVar(value="mi_voz")
        self._make_entry(form, cname_var).pack(fill=tk.X, padx=12, ipady=2, pady=(0, 6))

        guided_text = (
            "Hola, soy tu asistente local y esta es una muestra clara de mi voz. "
            "¿Qué tarea quieres completar hoy? ¡Perfecto! Puedo abrir tus programas, "
            "revisar archivos y ayudarte con rapidez y naturalidad."
        )
        tk.Label(
            form,
            text="2. TEXTO GUÍA RECOMENDADO (LEE EN VOZ NORMAL PARA MÁXIMA FIDELIDAD) O ESCRIBE TU TRANSCRIPCIÓN (.TXT OPCIONAL)",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(0, 2))
        transcript_box = tk.Text(
            form,
            height=3,
            wrap=tk.WORD,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            font=("Segoe UI", 9),
            padx=8,
            pady=5,
        )
        transcript_box.pack(fill=tk.X, padx=12, pady=(0, 6))
        transcript_box.insert("1.0", guided_text)

        act_row = tk.Frame(form, bg=BG_SURFACE)
        act_row.pack(fill=tk.X, padx=12, pady=(0, 8))

        clone_log_lbl = tk.Label(
            t_xtts,
            text="Consejo: sin ruido de fondo, micrófono a ~15 cm. Si escribes transcripción se guarda en .txt (útil también para entrenar Piper).",
            bg=BG_SIDEBAR,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
        )
        clone_log_lbl.pack(fill=tk.X, padx=12, pady=(0, 4))

        tk.Label(t_xtts, text="MUESTRAS GUARDADAS (models/voices_custom/)", bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", padx=12, pady=(2, 2)
        )
        c_list = tk.Listbox(
            t_xtts, height=4, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, font=("Consolas", 9),
        )
        c_list.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))

        def _refresh_cloned_list() -> None:
            c_list.delete(0, tk.END)
            items = list_cloned_voices()
            if not items:
                c_list.insert(tk.END, "  (Aún no hay muestras guardadas)")
            for rel in items:
                mark = "★ " if rel == self.app.config.voice.tts.clone_ref_wav else "  "
                txt_path = PROJECT_ROOT / Path(rel).with_suffix(".txt")
                txt_tag = "  [+ .txt]" if txt_path.exists() else ""
                c_list.insert(tk.END, f"{mark}{rel}{txt_tag}")

        def _save_optional_transcript(wav_dest: Path, label_text: str) -> bool:
            txt = transcript_box.get("1.0", tk.END).strip()
            if txt:
                txt_dest = wav_dest.with_suffix(".txt")
                txt_dest.write_text(txt, encoding="utf-8")
                return True
            return False

        def _record_sample(duration_sec: int = 12, mode_label: str = "libre") -> None:
            raw_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", cname_var.get().strip().lower()).strip("_") or "mi_voz"
            dest = custom_dir / f"{raw_name}.wav"
            rec_free_btn.config(state=tk.DISABLED)
            rec_guided_btn.config(state=tk.DISABLED)
            rec_tr_btn.config(state=tk.DISABLED)
            clone_log_lbl.config(
                text=f"🎙 Grabando ({mode_label}) {duration_sec} s... habla claro cerca del micrófono.",
                fg=ACCENT_TEXT,
            )

            def worker() -> None:
                sr = 24000
                try:
                    data = sd.rec(
                        int(duration_sec * sr),
                        samplerate=sr,
                        channels=1,
                        dtype="int16",
                        device=self.app.config.voice.input_device,
                    )
                    sd.wait()
                    with wave.open(str(dest), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(sr)
                        wf.writeframes(np.asarray(data, dtype=np.int16).tobytes())
                    saved_txt = False
                    if mode_label != "libre":
                        saved_txt = _save_optional_transcript(dest, mode_label)
                    extra = " + transcripción .txt" if saved_txt else ""
                    ok, msg = True, f"✓ Guardada ({mode_label}): {dest.name} ({duration_sec} s, 24 kHz{extra})."
                except Exception as exc:
                    ok, msg = False, f"✗ Error grabando micrófono: {exc}"

                def done() -> None:
                    if not win.winfo_exists():
                        return
                    rec_free_btn.config(state=tk.NORMAL)
                    rec_guided_btn.config(state=tk.NORMAL)
                    rec_tr_btn.config(state=tk.NORMAL)
                    clone_log_lbl.config(text=msg, fg=GREEN if ok else RED)
                    _refresh_cloned_list()

                win.after(0, done)

            threading.Thread(target=worker, daemon=True).start()

        def _import_wav() -> None:
            path = filedialog.askopenfilename(
                parent=win,
                title="Seleccionar muestra de voz (.wav / .mp3 / .m4a)",
                filetypes=[("Audio de voz", "*.wav *.mp3 *.m4a *.ogg *.flac"), ("Todos", "*.*")],
            )
            if not path:
                return
            src = Path(path)
            raw_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", cname_var.get().strip().lower()).strip("_") or src.stem
            dest = custom_dir / f"{raw_name}{src.suffix.lower() or '.wav'}"
            shutil.copy2(src, dest)
            saved_txt = _save_optional_transcript(dest, "import")
            extra = " + transcripción .txt" if saved_txt else ""
            clone_log_lbl.config(
                text=f"✓ Importada: {dest.name}{extra}. Pulsa '⚡ Clonar en Kokoro ONNX' abajo para activarla en 1 seg.",
                fg=GREEN,
            )
            _refresh_cloned_list()

        def _clone_into_kokoro_onnx() -> None:
            raw_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", cname_var.get().strip().lower()).strip("_") or "mi_voz"
            items = sorted(p for p in custom_dir.iterdir() if p.suffix.lower() in (".wav", ".mp3", ".m4a", ".ogg", ".flac"))
            sel = c_list.curselection()
            if sel and sel[0] < len(items):
                src_audio = items[sel[0]]
            elif (custom_dir / f"{raw_name}.wav").exists():
                src_audio = custom_dir / f"{raw_name}.wav"
            elif items:
                src_audio = items[0]
            else:
                clone_log_lbl.config(text="⚠ Primero graba 12–15 s o importa un archivo de audio arriba.", fg=ACCENT_TEXT)
                return

            kokoro_clone_btn.config(state=tk.DISABLED, text="Clonando en ONNX...")
            clone_log_lbl.config(text=f"⚡ Clonando '{src_audio.name}' en Kokoro-82M ONNX (sin PyTorch)...", fg=BLUE_INFO)

            def _w() -> None:
                ok_c, pack_key, msg_c = enroll_custom_kokoro_voice(
                    src_audio,
                    raw_name,
                    progress_cb=lambda m: win.winfo_exists() and win.after(0, lambda: clone_log_lbl.config(text=m, fg=BLUE_INFO)),
                )

                def _done() -> None:
                    if not win.winfo_exists():
                        return
                    kokoro_clone_btn.config(state=tk.NORMAL, text="⚡ Clonar en Kokoro ONNX (1 s · Sin PyTorch)")
                    clone_log_lbl.config(text=msg_c, fg=GREEN if ok_c else RED)
                    if ok_c:
                        self.tts_engine_var.set("kokoro")
                        self.app.config.voice.tts.engine = "kokoro"
                        self.app.config.voice.tts.kokoro_voice = pack_key
                        self._refresh_voice_key_options()
                        self.voice_key_var.set(pack_key)
                        if self.app.tts is not None:
                            self.app.tts.config = self.app.config.voice.tts
                            self.app.tts.reset_engine()
                        save_config(self.app.config, self.config_path)
                        self._log_console(msg_c, "ok")

                win.after(0, _done)

            threading.Thread(target=_w, daemon=True).start()

        def _use_selected_clone() -> None:
            items = list_cloned_voices()
            sel = c_list.curselection()
            if not items:
                return
            chosen = items[sel[0]] if sel and sel[0] < len(items) else items[0]
            self.tts_engine_var.set("clone")
            self.app.config.voice.tts.engine = "clone"
            self.app.config.voice.tts.clone_ref_wav = chosen
            self._refresh_voice_key_options()
            if self.app.tts is not None:
                self.app.tts.config = self.app.config.voice.tts
                self.app.tts.reset_engine()
            save_config(self.app.config, self.config_path)
            clone_log_lbl.config(text=f"✓ Voz clonada activada: {chosen}", fg=GREEN)
            _refresh_cloned_list()

        rec_free_btn = self._make_btn(act_row, "🎙 Libre (12 s)", lambda: _record_sample(12, "libre"), padx=8, pady=4)
        rec_free_btn.pack(side=tk.LEFT, padx=(0, 4))
        rec_guided_btn = self._make_primary_btn(
            act_row,
            "📖 Texto guiado (15 s)",
            lambda: (transcript_box.delete("1.0", tk.END), transcript_box.insert("1.0", guided_text), _record_sample(15, "guiado")),
            padx=9,
            pady=4,
        )
        rec_guided_btn.pack(side=tk.LEFT, padx=(0, 4))
        rec_tr_btn = self._make_btn(act_row, "📝 + Transcripción (15 s)", lambda: _record_sample(15, "con texto"), padx=8, pady=4)
        rec_tr_btn.pack(side=tk.LEFT, padx=(0, 4))
        self._make_btn(act_row, "📂 Audio", _import_wav, padx=8, pady=4).pack(side=tk.LEFT, padx=(0, 4))
        self._make_soft_btn(act_row, "✓ Usar XTTS", _use_selected_clone, padx=8, pady=4).pack(side=tk.RIGHT)

        kokoro_bar = tk.Frame(form, bg=BG_SURFACE)
        kokoro_bar.pack(fill=tk.X, padx=12, pady=(0, 8))
        kokoro_clone_btn = self._make_primary_btn(
            kokoro_bar,
            "⚡ Clonar en Kokoro ONNX (1 s · Sin PyTorch · Recomendado CPU y GPU)",
            _clone_into_kokoro_onnx,
            padx=10,
            pady=5,
        )
        kokoro_clone_btn.pack(fill=tk.X)
        _refresh_cloned_list()

        # ---------------- TAB 2: Voz propia Piper (.onnx + .json) ----------------
        t_piper = ttk.Frame(nb)
        nb.add(t_piper, text="Opción 2: Voz Piper (.onnx ultraligera CPU)")

        p_card = tk.Frame(t_piper, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        p_card.pack(fill=tk.X, padx=10, pady=(10, 6))
        tk.Label(
            p_card,
            text="Importa tu propia voz Piper entrenada (.onnx + .json) — ~60 MB, instantánea en CPU y 100% offline.",
            bg=BG_SURFACE,
            fg=FG_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=(8, 4))

        p_status = tk.Label(p_card, text="Selecciona el archivo .onnx (y su .onnx.json).", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        p_status.pack(fill=tk.X, padx=12, pady=(0, 6))

        def _import_piper_pair() -> None:
            onnx_path = filedialog.askopenfilename(
                parent=win,
                title="Selecciona tu modelo Piper (.onnx)",
                filetypes=[("Modelo Piper ONNX", "*.onnx")],
            )
            if not onnx_path:
                return
            src_onnx = Path(onnx_path)
            src_json = Path(f"{onnx_path}.json")
            if not src_json.exists():
                j_pick = filedialog.askopenfilename(
                    parent=win,
                    title=f"Selecciona el archivo de configuración (.onnx.json) para {src_onnx.name}",
                    filetypes=[("Configuración JSON", "*.json")],
                )
                if not j_pick:
                    p_status.config(text="Cancelado: se requiere el par .onnx + .onnx.json.", fg=ACCENT_TEXT)
                    return
                src_json = Path(j_pick)

            dst_onnx = piper_dir / src_onnx.name
            dst_json = piper_dir / f"{src_onnx.name}.json"
            shutil.copy2(src_onnx, dst_onnx)
            shutil.copy2(src_json, dst_json)

            rel = f"models/piper/{src_onnx.name}"
            self.tts_engine_var.set("piper")
            self.app.config.voice.tts.engine = "piper"
            self.app.config.voice.tts.voice_model = rel
            self.app.config.voice.tts.voice_config = f"{rel}.json"
            self._refresh_voice_key_options()
            if self.app.tts is not None:
                self.app.tts.config = self.app.config.voice.tts
                self.app.tts.reset_engine()
            save_config(self.app.config, self.config_path)
            p_status.config(text=f"✓ Importada y activada: {rel}", fg=GREEN)
            self._log_console(f"Voz Piper propia importada y activada: {rel}", "ok")

        self._make_primary_btn(p_card, "📂 Importar par .onnx + .json...", _import_piper_pair, padx=14, pady=5).pack(
            anchor="w", padx=12, pady=(0, 10)
        )

        _, guide_box = self._make_scrollable_text(t_piper, bg=BG_INPUT, fg=FG_SECONDARY, font=("Consolas", 8), padx=12, pady=10)
        guide_box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        guide_box.config(state=tk.NORMAL)
        guide_box.insert(
            "1.0",
            "¿CÓMO CREAR TU PROPIA VOZ PIPER ULTRALIGERA (CPU, 100% OFFLINE)?\n\n"
            "1. Graba entre 10 y 30 minutos de audio limpio leyendo frases variadas en español\n"
            "   (formato WAV mono, 22050 Hz, sin música ni eco de habitación).\n"
            "2. Prepara un archivo metadata.csv (nombre_audio|texto exacto hablado).\n"
            "3. Haz fine-tuning sobre una voz base española de Piper (ej. es_MX-ald-medium)\n"
            "   usando piper-train en una GPU (tu RTX 5070 o un notebook gratuito en Google Colab).\n"
            "4. Exporta el checkpoint con piper_train.export_onnx → obtendrás:\n"
            "      • mi_voz.onnx\n"
            "      • mi_voz.onnx.json\n"
            "5. Pulsa 'Importar par .onnx + .json...' arriba (o cópialos a models/piper/).\n\n"
            "Ventaja: una vez exportada, pesa solo ~60 MB, suena muy natural y responde\n"
            "en menos de 1 segundo incluso en portátiles sin GPU.\n",
        )
        guide_box.config(state=tk.DISABLED)

        # ---------------- TAB 3: Modelo RVC v2 (.zip / .pth + .index · Actores Reales) ----------------
        t_rvc = ttk.Frame(nb)
        nb.add(t_rvc, text="Opción 3: Modelo RVC v2 (.zip / .pth + .index)")

        rvc_card = tk.Frame(t_rvc, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        rvc_card.pack(fill=tk.X, padx=10, pady=(10, 6))
        tk.Label(
            rvc_card,
            text="Importa cualquier modelo de voz RVC v2 (.zip o .pth + .index) — 100% local en PyTorch + ONNX (CPU o GPU).",
            bg=BG_SURFACE,
            fg=FG_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=(8, 4))

        rvc_row = tk.Frame(rvc_card, bg=BG_SURFACE)
        rvc_row.pack(fill=tk.X, padx=12, pady=(2, 6))
        tk.Label(rvc_row, text="Nombre:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT)
        rvc_name_var = tk.StringVar(value="mi_actor_rvc")
        tk.Entry(rvc_row, textvariable=rvc_name_var, bg=BG_INPUT, fg=FG_PRIMARY, insertbackground=FG_PRIMARY, relief=tk.FLAT, width=22).pack(
            side=tk.LEFT, padx=(6, 14), ipady=3
        )
        tk.Label(rvc_row, text="Prosodia base:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT)
        rvc_gen_var = tk.StringVar(value="Masculina (es_MX)")
        ttk.Combobox(
            rvc_row,
            textvariable=rvc_gen_var,
            values=["Masculina (es_MX)", "Femenina (es_MX)"],
            state="readonly",
            width=18,
        ).pack(side=tk.LEFT, padx=(6, 0))

        rvc_status = tk.Label(
            rvc_card,
            text="Acepta paquetes .zip directos de Hugging Face / Weights / AI Hub o archivos .pth + .index.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
        )
        rvc_status.pack(fill=tk.X, padx=12, pady=(0, 6))

        def _import_rvc_pkg() -> None:
            pkg_path = filedialog.askopenfilename(
                parent=win,
                title="Selecciona paquete RVC v2 (.zip o .pth)",
                filetypes=[("Modelo RVC v2 (.zip / .pth)", "*.zip *.pth")],
            )
            if not pkg_path:
                return
            idx_pick = ""
            if pkg_path.lower().endswith(".pth"):
                idx_pick = filedialog.askopenfilename(
                    parent=win,
                    title="Opcional: selecciona el archivo .index (o Cancela si no tiene)",
                    filetypes=[("Índice FAISS RVC", "*.index")],
                ) or ""
            try:
                g_str = "female" if rvc_gen_var.get().lower().startswith("fem") else "male"
                rvc_key = import_rvc_voice_package(pkg_path, rvc_name_var.get(), index_path=idx_pick or None, donor_gender=g_str)
                self.tts_engine_var.set("rvc")
                self.app.config.voice.tts.engine = "rvc"
                self.app.config.voice.tts.rvc_voice = rvc_key
                self._refresh_voice_key_options()
                if self.app.tts is not None:
                    self.app.tts.config = self.app.config.voice.tts
                    self.app.tts.reset_engine()
                save_config(self.app.config, self.config_path)
                rvc_status.config(text=f"✓ Modelo RVC v2 importado y activado: {rvc_key}", fg=GREEN)
                self._log_console(f"★ Modelo RVC v2 importado y activado: {rvc_key}", "ok")
            except Exception as exc:
                rvc_status.config(text=f"✗ {exc}", fg=RED)

        self._make_primary_btn(rvc_card, "📂 Importar modelo RVC v2 (.zip o .pth)...", _import_rvc_pkg, padx=14, pady=5).pack(
            anchor="w", padx=12, pady=(0, 10)
        )

    def _open_voice_manager_dialog(self) -> None:
        win = _DarkModal(self.root, "Gestor, Instalador y Desinstalador de Voces (1 Clic)", width=780, height=650)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Motores TTS — Instalar o Desinstalar Voces en 1 Clic", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text=f"{len(VOICE_CATALOG)} paquetes offline (Kokoro + Piper ES / EN / PT / FR / IT / DE) + SAPI5 + {len(EDGE_SPANISH_VOICES)} voces Edge Neural.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        # ---- Pie propio del Gestor de Voces anclado ABAJO antes de body ----
        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 10))
        self._make_btn(
            foot, "Abrir models/kokoro", lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "models" / "kokoro")])
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            foot, "Abrir models/piper", lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "models" / "piper")])
        ).pack(side=tk.LEFT)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=6)

        # Barra de filtros de voces + buscador por nombre
        vbar = tk.Frame(body, bg=BG_CANVAS)
        vbar.pack(fill=tk.X, pady=(0, 5))
        region_var = tk.StringVar(value="Todas")
        status_var = tk.StringVar(value="Todas")
        search_var = tk.StringVar(value="")

        for lbl, var, vals, wd in (
            ("REGIÓN / IDIOMA", region_var, ("Todas", "Personajes", "Kokoro", "México", "España", "Argentina", "Inglés", "Portugués", "Francés", "Italiano", "Alemán"), 13),
            ("ESTADO", status_var, ("Todas", "Instaladas", "No instaladas"), 13),
        ):
            grp = tk.Frame(vbar, bg=BG_CANVAS)
            grp.pack(side=tk.LEFT, padx=(0, 8))
            tk.Label(grp, text=lbl, bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
            cb = ttk.Combobox(grp, textvariable=var, values=list(vals), state="readonly", width=wd)
            cb.pack()
            cb.bind("<<ComboboxSelected>>", lambda _e: _render_voices())

        s_grp = tk.Frame(vbar, bg=BG_CANVAS)
        s_grp.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        tk.Label(s_grp, text="BUSCAR POR NOMBRE", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        s_row = tk.Frame(s_grp, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER)
        s_row.pack(fill=tk.X)
        s_ent = tk.Entry(
            s_row,
            textvariable=search_var,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 8),
        )
        s_ent.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 2), pady=2)
        s_ent.bind("<KeyRelease>", lambda _e: _render_voices())
        s_clr = tk.Button(
            s_row,
            text="×",
            command=lambda: (search_var.set(""), _render_voices(), s_ent.focus_set()),
            bg=BG_INPUT,
            fg=FG_MUTED,
            activebackground=BG_INPUT,
            activeforeground=FG_PRIMARY,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=4,
        )
        s_clr.pack(side=tk.RIGHT)

        v_count_lbl = tk.Label(vbar, text="", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 8, "bold"))
        v_count_lbl.pack(side=tk.RIGHT, anchor="s", pady=4)

        def _sync_dl_ui(rerender: bool = False) -> None:
            if not win.winfo_exists():
                return
            with self._voice_dl_lock:
                msg = self._voice_dl_msg
                pct = self._voice_dl_pct
                q_n = len(self._voice_dl_queue)
                act = bool(self._voice_dl_active_id)
            suffix = f"  [Cola: {q_n}]" if q_n else ""
            prog_lbl.config(text=f"{msg}{suffix}")
            prog_bar.config(value=pct if (act or pct > 0) else 0)
            if rerender:
                _render_voices()

        self._voice_dl_ui_cb = _sync_dl_ui

        def _on_modal_close() -> None:
            if self._voice_dl_ui_cb is _sync_dl_ui:
                self._voice_dl_ui_cb = None
            with self._voice_dl_lock:
                busy = bool(self._voice_dl_active_id or self._voice_dl_queue)
            if busy:
                self._log_console(
                    "Las descargas de voces siguen en segundo plano (no se cancelaron al cerrar la ventana).",
                    "info",
                )
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _on_modal_close)
        close_btn.config(command=_on_modal_close)

        prog_lbl = tk.Label(body, text=self._voice_dl_msg, bg=BG_CANVAS, fg=FG_MUTED, font=("Consolas", 8), anchor="w")
        prog_lbl.pack(fill=tk.X, pady=(0, 2))
        prog_bar = ttk.Progressbar(body, style="Studio.Horizontal.TProgressbar", mode="determinate", maximum=100)
        prog_bar.pack(fill=tk.X, pady=(0, 6))

        # Contenedor scrollable redondeado para muchas voces
        list_rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        list_rc.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        list_outer = list_rc.body
        v_canvas = tk.Canvas(list_outer, bg=BG_INPUT, highlightthickness=0, bd=0)
        v_sb = ttk.Scrollbar(list_outer, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=v_canvas.yview)
        v_inner = tk.Frame(v_canvas, bg=BG_INPUT)
        v_win_id = v_canvas.create_window((0, 0), window=v_inner, anchor="nw")
        v_canvas.configure(yscrollcommand=v_sb.set)
        v_sb.pack(side=tk.RIGHT, fill=tk.Y)
        v_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        v_inner.bind("<Configure>", lambda _e: v_canvas.configure(scrollregion=v_canvas.bbox("all")))
        v_canvas.bind("<Configure>", lambda e: v_canvas.itemconfig(v_win_id, width=e.width))
        self._bind_touch_pan(v_canvas)

        def _render_voices() -> None:
            for w in v_inner.winfo_children():
                w.destroy()
            reg = region_var.get()
            st_f = status_var.get()
            q = (search_var.get() or "").strip().lower()
            shown: list[VoiceCatalogItem] = []
            inst_total = 0
            for it in VOICE_CATALOG:
                inst = is_item_installed(it)
                if inst:
                    inst_total += 1
                if reg != "Todas" and it.region != reg:
                    continue
                if st_f == "Instaladas" and not inst:
                    continue
                if st_f == "No instaladas" and inst:
                    continue
                if q:
                    hay = f"{it.label} {it.id} {it.engine} {it.region} {it.lang}".lower()
                    if q not in hay:
                        continue
                shown.append(it)
            v_count_lbl.config(text=f"Mostrando {len(shown)} · {inst_total} instaladas")

            for item in shown:
                installed = is_item_installed(item)
                card_rc = _RoundedCard(
                    v_inner,
                    bg=BG_SURFACE,
                    parent_bg=BG_INPUT,
                    border_color=BORDER_FOCUS if installed else BORDER,
                    radius=11,
                    pad=2,
                )
                card_rc.pack(fill=tk.X, padx=8, pady=(5, 0))
                card = card_rc.body

                # Empaquetar botones a la derecha PRIMERO para que jamás se recorten con nombres largos
                right = tk.Frame(card, bg=BG_SURFACE)
                right.pack(side=tk.RIGHT, padx=(6, 10), pady=7)

                left = tk.Frame(card, bg=BG_SURFACE)
                left.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 4), pady=7)
                v_title_lbl = tk.Label(
                    left,
                    text=item.label,
                    bg=BG_SURFACE,
                    fg=FG_PRIMARY,
                    font=("Segoe UI", 9, "bold"),
                    justify=tk.LEFT,
                    wraplength=340,
                    anchor="w",
                )
                v_title_lbl.pack(fill=tk.X, anchor="w")
                v_meta_lbl = tk.Label(
                    left,
                    text=f"Motor: {item.engine.upper()}  •  Región: {item.region or item.lang}  •  Calidad: {item.quality or 'Estándar'}  •  Peso: {item.size_mb}  •  100% offline",
                    bg=BG_SURFACE,
                    fg=FG_MUTED,
                    font=("Segoe UI", 7),
                    justify=tk.LEFT,
                    wraplength=340,
                    anchor="w",
                )
                v_meta_lbl.pack(fill=tk.X, anchor="w")
                left.bind(
                    "<Configure>",
                    lambda e, l1=v_title_lbl, l2=v_meta_lbl: (
                        l1.configure(wraplength=max(160, e.width - 10)),
                        l2.configure(wraplength=max(160, e.width - 10)),
                    ) if e.width > 100 else None,
                    add="+",
                )

                if installed:
                    def _uninstall_it(it: VoiceCatalogItem) -> None:
                        if not self._ask_rounded_confirm(
                            "Desinstalar voz",
                            f"¿Eliminar los archivos locales de:\n{it.label}\n({it.size_mb})?",
                            parent=win,
                            yes_text="Sí, desinstalar",
                            no_text="Cancelar",
                        ):
                            return
                        ok, freed_mb = uninstall_voice_item(it)
                        if ok:
                            prog_lbl.config(text=f"✓ {it.label} desinstalada ({freed_mb} MB liberados).")
                            self._log_console(f"Voz desinstalada: {it.id} ({freed_mb} MB liberados).", "warn")
                            self._refresh_voice_key_options()
                            _render_voices()
                        else:
                            prog_lbl.config(text=f"✗ No se pudo desinstalar {it.label}.")

                    self._make_soft_btn(
                        right, "✓ Usar", lambda it=item: self._activate_voice_catalog_item(it), padx=9, pady=3
                    ).pack(side=tk.LEFT, padx=(0, 5))
                    self._make_btn(
                        right,
                        "Desinstalar",
                        lambda it=item: _uninstall_it(it),
                        bg=RED_SOFT,
                        fg="#fda4af",
                        hover_bg=RED_HOVER,
                        border_color="#5b1f2d",
                        padx=8,
                        pady=3,
                    ).pack(side=tk.LEFT)
                else:
                    with self._voice_dl_lock:
                        is_active = self._voice_dl_active_id == item.id
                        q_pos = next((idx + 1 for idx, qi in enumerate(self._voice_dl_queue) if qi.id == item.id), 0)
                    if is_active:
                        self._make_btn(
                            right, "Descargando…", lambda: None, padx=10, pady=3
                        ).pack(side=tk.LEFT)
                    elif q_pos > 0:
                        self._make_btn(
                            right, f"En cola #{q_pos}", lambda: None, padx=10, pady=3
                        ).pack(side=tk.LEFT)
                    else:
                        self._make_primary_btn(
                            right,
                            "Instalar (1 clic)",
                            lambda it=item: self._enqueue_voice_download(it),
                            padx=10,
                            pady=3,
                        ).pack(side=tk.LEFT)

            tk.Frame(v_inner, bg=BG_INPUT, height=8).pack()
            v_canvas.yview_moveto(0)

        _render_voices()
        _sync_dl_ui(False)

        # Tarjeta informativa SAPI5 y Edge Neural redondeada
        extra_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2)
        extra_rc.pack(fill=tk.X, pady=(0, 4))
        extra = extra_rc.body
        sapi_cnt = len(list_sapi_voices())
        tk.Label(
            extra,
            text=f"• Windows SAPI5 (sin descargas, offline): {sapi_cnt} voz/voces detectadas en Windows.\n"
            f"• Edge Neural TTS (opcional, requiere internet): {len(EDGE_SPANISH_VOICES)} voces neuronales en español de toda Hispanoamérica y España.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=6)

    def _notify_voice_dl_ui(self, rerender: bool = False) -> None:
        cb = self._voice_dl_ui_cb
        if cb is not None and self.root.winfo_exists():
            try:
                self.root.after(0, lambda: cb(rerender))
            except Exception:
                pass

    def _enqueue_voice_download(self, item: VoiceCatalogItem) -> None:
        """Encola una voz en segundo plano (FIFO); auto-encola base RVC v2 si falta para actores neuronales."""
        extras: list[VoiceCatalogItem] = []
        if item.engine == "rvc" and item.id != "rvc_base_frontends" and "cortana" not in item.id.lower():
            base_it = next((v for v in VOICE_CATALOG if v.id == "rvc_base_frontends"), None)
            if base_it is not None and not is_item_installed(base_it):
                extras.append(base_it)
        with self._voice_dl_lock:
            for cand in (*extras, item):
                if self._voice_dl_active_id == cand.id or any(x.id == cand.id for x in self._voice_dl_queue):
                    continue
                self._voice_dl_queue.append(cand)
            pos = len(self._voice_dl_queue)
            already_running = self._voice_dl_running
            if already_running:
                self._voice_dl_msg = f"En cola (#{pos}): {item.label}"
            else:
                self._voice_dl_msg = f"Preparando descarga: {item.label}..."
                self._voice_dl_pct = 0.0
                self._voice_dl_running = True
        short_lbl = item.label.split("(")[0].strip()
        if already_running:
            self._log_console(f"Voz añadida a la cola (#{pos}): {short_lbl}", "info")
        self._notify_voice_dl_ui(True)
        if not already_running:
            threading.Thread(target=self._run_voice_download_queue, name="VoiceDownloadQueue", daemon=True).start()

    def _run_voice_download_queue(self) -> None:
        """Procesa descargas de voces una por una en segundo plano."""
        while True:
            with self._voice_dl_lock:
                if not self._voice_dl_queue:
                    self._voice_dl_running = False
                    self._voice_dl_active_id = None
                    self._voice_dl_active_label = ""
                    break
                it = self._voice_dl_queue.pop(0)
                self._voice_dl_active_id = it.id
                self._voice_dl_active_label = it.label
                self._voice_dl_msg = f"Descargando: {it.label}..."
                self._voice_dl_pct = 0.0
            self._notify_voice_dl_ui(True)
            short_lbl = it.label.split("(")[0].strip()
            self._enqueue("console", ("info", f"Descargando voz en segundo plano: {short_lbl}..."))

            def _prog(msg: str, pct: Optional[int]) -> None:
                with self._voice_dl_lock:
                    self._voice_dl_msg = msg
                    if pct is not None:
                        self._voice_dl_pct = float(pct)
                self._notify_voice_dl_ui(False)

            ok = False
            try:
                ok = install_voice_item(it, progress_cb=_prog)
            except Exception as exc:
                self._enqueue("console", ("err", f"Error descargando '{short_lbl}': {exc}"))

            with self._voice_dl_lock:
                is_last = not self._voice_dl_queue
                self._voice_dl_msg = (
                    f"✓ {short_lbl} instalada." if ok else f"✗ Error instalando {short_lbl}."
                )
                self._voice_dl_pct = 100.0 if ok else 0.0
                self._voice_dl_active_id = None

            def _finish_on_ui(item_done: VoiceCatalogItem = it, success: bool = ok, last_one: bool = is_last) -> None:
                if success:
                    self._refresh_voice_key_options()
                    if last_one:
                        self._activate_voice_catalog_item(item_done)
                        self._log_console(f"✓ Voz instalada y activada: {item_done.label}", "ok")
                    else:
                        self._log_console(f"✓ Voz instalada (continúa cola): {item_done.label}", "ok")
                else:
                    self._log_console(f"✗ Error instalando voz: {item_done.label}", "err")
                self._notify_voice_dl_ui(True)

            try:
                self.root.after(0, _finish_on_ui)
            except Exception:
                pass
        self._notify_voice_dl_ui(True)

    def _activate_voice_catalog_item(self, item: VoiceCatalogItem) -> None:
        v = self.app.config.voice
        v.tts.engine = item.engine
        if item.engine == "rvc":
            v.tts.rvc_voice = item.voice_key or "char_jarvis"
            v.tts.kokoro_voice = v.tts.rvc_voice
            self.voice_key_var.set(v.tts.rvc_voice)
        elif item.engine == "kokoro":
            v.tts.kokoro_voice = item.voice_key or "em_alex"
            self.voice_key_var.set(v.tts.kokoro_voice)
        elif item.engine == "piper":
            v.tts.voice_model = item.voice_key
            v.tts.voice_config = f"{item.voice_key}.json"
            self.voice_key_var.set(item.voice_key)
        self.tts_engine_var.set(item.engine)
        self._refresh_voice_key_options()
        if self.app.tts is not None:
            self.app.tts.config = v.tts
            self.app.tts.reset_engine()
        save_config(self.app.config, self.config_path)
        self._append_system(f"Voz activada: {item.label}")

    def _open_gems_manager_dialog(self) -> None:
        """Gestor completo de Gems locales: crear, ver, editar, renombrar, activar/desactivar y eliminar."""
        win = _DarkModal(self.root, "Gestor de Gems — Perfiles Especializados", width=800, height=580)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="Gems Locales — Crear, Editar y Eliminar", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Cada Gem es un perfil con instrucciones propias (ej. Ingeniería, Programación, Tutor de Inglés) guardado en data/memory/gems/.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        status_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(
            foot,
            "Abrir carpeta gems",
            lambda: subprocess.Popen(["explorer.exe", str(self.app.memory.gems_dir)]),
        ).pack(side=tk.RIGHT, padx=(6, 0))
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=6)

        # ---- Columna izquierda: lista de Gems ----
        left_col = tk.Frame(body, bg=BG_SURFACE, width=250, highlightthickness=1, highlightbackground=BORDER)
        left_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left_col.pack_propagate(False)

        tk.Label(left_col, text="MIS GEMS", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", padx=10, pady=(8, 3)
        )
        g_list = tk.Listbox(
            left_col,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Segoe UI", 9),
        )
        g_list.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        l_btns = tk.Frame(left_col, bg=BG_SURFACE)
        l_btns.pack(fill=tk.X, padx=8, pady=(0, 8))

        # ---- Columna derecha: editor ----
        right_col = tk.Frame(body, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        right_col.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        tk.Label(right_col, text="NOMBRE DEL GEM", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", padx=12, pady=(10, 2)
        )
        gem_name_var = tk.StringVar(value="")
        name_ent = self._make_entry(right_col, gem_name_var, font=("Segoe UI", 10))
        name_ent.pack(fill=tk.X, padx=12, ipady=4, pady=(0, 8))

        tk.Label(
            right_col,
            text="INSTRUCCIONES PERSONALIZADAS (MARKDOWN)",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(0, 2))
        b_wrap, b_txt = self._make_scrollable_text(
            right_col, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=10, pady=8
        )
        b_wrap.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        b_txt.config(state=tk.NORMAL)

        r_btns = tk.Frame(right_col, bg=BG_SURFACE)
        r_btns.pack(fill=tk.X, padx=12, pady=(0, 10))

        state_box: dict[str, Any] = {"items": [], "editing_id": None}

        def _fill_editor(gem_id: Optional[str]) -> None:
            state_box["editing_id"] = gem_id
            b_txt.delete("1.0", tk.END)
            if gem_id is None:
                gem_name_var.set("")
                b_txt.insert(
                    "1.0",
                    "Describe cómo debe comportarse el asistente cuando este Gem esté activo.\n"
                    "Ejemplo:\n"
                    "- Responde como un ingeniero senior experto en SolidWorks.\n"
                    "- Da pasos concretos, fórmulas claras y revisa tolerancias.",
                )
                return
            title, body_md = self.app.memory.get_gem_content(gem_id)
            gem_name_var.set(title)
            b_txt.insert("1.0", body_md)

        def _refresh_list(select_id: Optional[str] = None) -> None:
            items = self.app.memory._list_gem_names()
            state_box["items"] = items
            g_list.delete(0, tk.END)
            active = self.app.memory.active_gem_name
            if not items:
                g_list.insert(tk.END, "  (Sin Gems creados)")
                return
            sel_idx = None
            for idx, g in enumerate(items):
                mark = "★ " if g["id"] == active else "· "
                g_list.insert(tk.END, f" {mark}{g['title']}")
                if select_id and g["id"] == select_id:
                    sel_idx = idx
            if sel_idx is not None:
                g_list.selection_clear(0, tk.END)
                g_list.selection_set(sel_idx)
                g_list.see(sel_idx)

        def _on_select(_e: Any = None) -> None:
            items = state_box["items"]
            sel = g_list.curselection()
            if not items or not sel or sel[0] >= len(items):
                return
            gid = items[sel[0]]["id"]
            _fill_editor(gid)
            status_lbl.config(text=f"Editando: {items[sel[0]]['title']} [{gid}.md]", fg=FG_SECONDARY)

        g_list.bind("<<ListboxSelect>>", _on_select)

        def _new_gem() -> None:
            g_list.selection_clear(0, tk.END)
            _fill_editor(None)
            name_ent.focus_set()
            status_lbl.config(text="Creando nuevo Gem — escribe nombre e instrucciones y pulsa Guardar.", fg=ACCENT_TEXT)

        def _save_gem(activate_after: bool = False) -> None:
            name = gem_name_var.get().strip()
            body_md = b_txt.get("1.0", tk.END).strip()
            if not name:
                status_lbl.config(text="⚠ Escribe un nombre para el Gem.", fg=ACCENT)
                name_ent.focus_set()
                return
            old_id = state_box["editing_id"]
            was_active = bool(old_id and self.app.memory.active_gem_name == old_id)
            from jarvis.core.memory import _slug

            new_id = _slug(name)
            self.app.memory.create_or_update_gem(name, body_md)
            if old_id and old_id != new_id:
                self.app.memory.delete_gem(old_id)
                if was_active:
                    self.app.memory.activate_gem(new_id)
            if activate_after:
                self.app.memory.activate_gem(new_id)
            state_box["editing_id"] = new_id
            self._refresh_gems()
            _refresh_list(select_id=new_id)
            msg = f"✓ Gem '{name}' guardado y activado." if activate_after else f"✓ Gem '{name}' guardado."
            status_lbl.config(text=msg, fg=GREEN)
            self._log_console(msg, "ok")

        def _toggle_active() -> None:
            items = state_box["items"]
            sel = g_list.curselection()
            if not items or not sel or sel[0] >= len(items):
                status_lbl.config(text="⚠ Selecciona un Gem de la lista.", fg=ACCENT)
                return
            gid = items[sel[0]]["id"]
            if self.app.memory.active_gem_name == gid:
                self.app.memory.deactivate_gem()
                msg = f"Gem '{gid}' desactivado."
            else:
                self.app.memory.activate_gem(gid)
                msg = f"★ Gem '{gid}' activado."
            self._refresh_gems()
            _refresh_list(select_id=gid)
            status_lbl.config(text=msg, fg=GREEN)
            self._log_console(msg, "ok")

        def _delete_selected() -> None:
            items = state_box["items"]
            sel = g_list.curselection()
            if not items or not sel or sel[0] >= len(items):
                status_lbl.config(text="⚠ Selecciona un Gem de la lista para eliminar.", fg=ACCENT)
                return
            g = items[sel[0]]
            if not self._ask_rounded_confirm(
                "Eliminar Gem",
                f"¿Eliminar permanentemente el Gem '{g['title']}' ({g['id']}.md)?",
                parent=win,
                yes_text="Sí, eliminar",
                no_text="Cancelar",
            ):
                return
            res = self.app.memory.delete_gem(g["id"])
            if res.ok:
                self._refresh_gems()
                _refresh_list()
                _fill_editor(None)
                status_lbl.config(text=f"🗑 Gem '{g['title']}' eliminado.", fg=GREEN)
                self._log_console(f"Gem eliminado: {g['id']}", "warn")
            else:
                status_lbl.config(text=f"✗ {res.output}", fg=RED)

        self._make_primary_btn(l_btns, "＋ Nuevo Gem", _new_gem, padx=8, pady=4).pack(fill=tk.X, pady=(0, 3))
        row_la = tk.Frame(l_btns, bg=BG_SURFACE)
        row_la.pack(fill=tk.X)
        self._make_soft_btn(row_la, "★ Activar", _toggle_active, padx=8, pady=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        self._make_btn(
            row_la,
            "🗑 Eliminar",
            _delete_selected,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=8,
            pady=3,
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))

        self._make_primary_btn(r_btns, "💾 Guardar y activar", lambda: _save_gem(True), padx=12, pady=4).pack(side=tk.RIGHT, padx=(6, 0))
        self._make_soft_btn(r_btns, "💾 Guardar cambios", lambda: _save_gem(False), padx=12, pady=4).pack(side=tk.RIGHT)

        _refresh_list()
        if state_box["items"]:
            active_id = self.app.memory.active_gem_name
            first_id = active_id if any(g["id"] == active_id for g in state_box["items"]) else state_box["items"][0]["id"]
            _refresh_list(select_id=first_id)
            _fill_editor(first_id)
        else:
            _fill_editor(None)

    def _open_skills_mcp_guide_dialog(self, initial_tab: str = "skills") -> None:
        win = _DarkModal(self.root, "Centro de Skills & MCP — Conectores en 1 Clic", width=880, height=700)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Centro de Skills & MCP", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(12, 2)
        )
        tk.Label(
            hdr,
            text="Extiende las capacidades del agente con manuales SKILL.md y servidores externos MCP.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        nb = ttk.Notebook(win)
        nb.pack(fill=tk.BOTH, expand=True, padx=14, pady=10)

        # ---- Tab Skills ----
        ts = ttk.Frame(nb)
        nb.add(ts, text="Cómo añadir Skills")
        _, sbox = self._make_scrollable_text(ts, bg=BG_SURFACE, fg=FG_SECONDARY, font=("Consolas", 8), padx=12, pady=10)
        sbox.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        sbox.config(state=tk.NORMAL)
        sbox.insert(
            "1.0",
            "¿QUÉ ES UN SKILL?\n"
            "Un skill es un manual paso a paso (SKILL.md) que el agente carga bajo demanda.\n\n"
            "DÓNDE COLOCAR TUS SKILLS (se descubren automáticamente):\n"
            "  • data/skills/<nombre>/SKILL.md                 (solo este proyecto)\n"
            "  • ~/.gemini/antigravity/builtin/skills/         (skills integradas de Antigravity)\n"
            "  • ~/.gemini/config/plugins/<plugin>/skills/     (plugins instalados en Antigravity)\n\n"
            "FORMATO OBLIGATORIO DE SKILL.md:\n"
            "---\n"
            "name: mi-skill\n"
            "description: Cuándo debe activarse este skill (ej. revisar informes IEEE en LaTeX).\n"
            "---\n\n"
            "# Instrucciones paso a paso\n"
            "1. Primer paso...\n"
            "2. Segundo paso...\n",
        )
        sbox.config(state=tk.DISABLED)

        crow = tk.Frame(ts, bg=BG_SIDEBAR)
        crow.pack(fill=tk.X, padx=8, pady=(0, 8))
        new_skill_var = tk.StringVar(value="mi-nuevo-skill")
        self._make_entry(crow, new_skill_var).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3, padx=(0, 6))

        def _create_skill() -> None:
            raw = re.sub(r"[^a-zA-Z0-9_-]+", "-", new_skill_var.get().strip().lower()).strip("-")
            if not raw:
                return
            sk_dir = PROJECT_ROOT / "data" / "skills" / raw
            sk_file = sk_dir / "SKILL.md"
            sk_dir.mkdir(parents=True, exist_ok=True)
            if not sk_file.exists():
                sk_file.write_text(
                    f"---\nname: {raw}\ndescription: Describe aquí cuándo debe usarse este skill.\n---\n\n"
                    f"# {raw}\n\n1. Paso uno...\n2. Paso dos...\n",
                    encoding="utf-8",
                )
            self._refresh_skills()
            os.startfile(str(sk_file))  # type: ignore[attr-defined]
            self._log_console(f"Skill creado: {sk_file}", "ok")

        self._make_primary_btn(crow, "＋ Crear SKILL.md", _create_skill).pack(side=tk.LEFT, padx=(0, 5))
        self._make_btn(
            crow,
            "Abrir data/skills",
            lambda: (
                (PROJECT_ROOT / "data" / "skills").mkdir(parents=True, exist_ok=True),
                subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "skills")]),
            ),
        ).pack(side=tk.RIGHT)

        # ---- Tab MCP (Catálogo dinámico de fichas + Auto-descubrimiento de plugins/skills) ----
        tm = ttk.Frame(nb)
        nb.add(tm, text="Conectar MCP (Fichas)")

        from jarvis.core.mcp_catalog import (
            MCPCatalogItem,
            build_mcp_catalog,
            get_node_version,
            is_node_installed,
            is_uvx_installed,
            load_local_mcp_config,
            remove_mcp_server_entry,
            resolve_node_executable,
            save_mcp_server_entry,
            set_windows_user_env_var,
        )

        # Barra superior: estado Node.js + Recargar MCP + Filtro + Búsqueda
        top_bar = tk.Frame(tm, bg=BG_SIDEBAR)
        top_bar.pack(fill=tk.X, padx=10, pady=(8, 4))

        node_status_lbl = tk.Label(
            top_bar,
            text="",
            bg=BG_SIDEBAR,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        node_status_lbl.pack(side=tk.LEFT)

        install_node_btn = self._make_soft_btn(
            top_bar,
            "⬇ Instalar Node.js LTS (opcional)",
            lambda: _install_nodejs_async(),
            padx=8,
            pady=3,
        )

        mcp_action_lbl = tk.Label(
            tm,
            text="Cada plugin/skill con MCP y los conectores populares de la comunidad aparecen como su propia ficha.",
            bg=BG_SIDEBAR,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
            justify=tk.LEFT,
            wraplength=820,
        )
        mcp_action_lbl.pack(fill=tk.X, padx=12, pady=(0, 4))

        def _update_node_banner() -> None:
            if not win.winfo_exists():
                return
            if is_node_installed():
                ver = get_node_version()
                uv_s = "  ·  uvx ✓" if is_uvx_installed() else "  ·  uvx: opcional (Python)"
                node_status_lbl.config(text=f"● Node.js {ver} listo (npx ✓){uv_s}", fg=GREEN)
                install_node_btn.pack_forget()
            else:
                uv_s = "  ·  uvx ✓" if is_uvx_installed() else ""
                node_status_lbl.config(text=f"○ Node.js no instalado (solo necesario para MCPs npx){uv_s}", fg=ACCENT_BRIGHT)
                install_node_btn.pack(side=tk.LEFT, padx=(8, 0))

        def _install_nodejs_async() -> None:
            install_node_btn.config(state=tk.DISABLED, text="Instalando Node.js...")
            mcp_action_lbl.config(text="⬇ Instalando Node.js LTS vía winget... (puede tardar 1–2 min)", fg=BLUE_INFO)

            def _w() -> None:
                try:
                    rc = subprocess.call(
                        [
                            "winget", "install", "--id", "OpenJS.NodeJS.LTS", "-e",
                            "--accept-package-agreements", "--accept-source-agreements", "--silent",
                        ],
                        creationflags=0x08000000 if os.name == "nt" else 0,
                    )
                    ok = rc == 0 or is_node_installed()
                    msg = (
                        f"✓ Node.js {get_node_version()} instalado y listo."
                        if ok
                        else f"⚠ winget devolvió código {rc}. Abriendo https://nodejs.org/..."
                    )
                except Exception as exc:
                    ok = False
                    msg = f"⚠ No se pudo ejecutar winget ({exc}). Instala desde https://nodejs.org/."

                def _fin() -> None:
                    if not win.winfo_exists():
                        return
                    if not ok:
                        webbrowser.open("https://nodejs.org/")
                    install_node_btn.config(state=tk.NORMAL, text="⬇ Instalar Node.js LTS (opcional)")
                    mcp_action_lbl.config(text=msg, fg=GREEN if ok else ACCENT_BRIGHT)
                    _update_node_banner()
                    _render_cards()

                self._enqueue("call", _fin)

            threading.Thread(target=_w, name="InstallNodeJS", daemon=True).start()

        def _reload_mcp_async() -> None:
            if not hasattr(self.app, "mcp") or not self.app.mcp:
                mcp_action_lbl.config(text="⚠ El puente MCP no está inicializado en esta sesión.", fg=RED)
                return
            mcp_action_lbl.config(text="↻ Recargando y conectando servidores MCP...", fg=BLUE_INFO)

            def _w() -> None:
                try:
                    n = self.app.mcp.start_and_register(self.app.tools)
                    msg = f"✓ MCP recargado: {n} herramienta(s) activa(s)."
                    col = GREEN
                except Exception as exc:
                    msg = f"⚠ Error recargando MCP: {exc}"
                    col = RED

                def _fin() -> None:
                    if not win.winfo_exists():
                        return
                    mcp_action_lbl.config(text=msg, fg=col)
                    _render_cards()

                self._enqueue("call", _fin)

            threading.Thread(target=_w, name="MCPReload", daemon=True).start()

        self._make_primary_btn(top_bar, "↻ Recargar MCP", _reload_mcp_async, padx=10, pady=3).pack(side=tk.RIGHT)

        # Barra de filtros + búsqueda
        filter_row = tk.Frame(tm, bg=BG_SIDEBAR)
        filter_row.pack(fill=tk.X, padx=10, pady=(0, 6))
        cat_filter = tk.StringVar(value="all")
        search_var = tk.StringVar(value="")
        filter_btns: dict[str, Any] = {}

        def _set_filter(val: str) -> None:
            cat_filter.set(val)
            for k, b in filter_btns.items():
                try:
                    b.configure(bg=ACCENT_SOFT if k == val else BG_ELEVATED, fg=ACCENT_TEXT if k == val else FG_SECONDARY)
                except Exception:
                    pass
            _render_cards()

        for f_key, f_lbl in (
            ("all", "Todas"),
            ("installed", "Mis plugins"),
            ("community", "Comunidad"),
            ("discovered", "Auto-detectadas"),
            ("connected", "Configuradas"),
        ):
            btn_f = self._make_btn(filter_row, f_lbl, lambda fk=f_key: _set_filter(fk), padx=9, pady=2)
            btn_f.pack(side=tk.LEFT, padx=(0, 4))
            filter_btns[f_key] = btn_f

        tk.Label(filter_row, text="Buscar:", bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(10, 4))
        s_ent = self._make_entry(filter_row, search_var)
        s_ent.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2)

        # Contenedor scrollable para las fichas MCP
        cards_host = tk.Frame(tm, bg=BG_CANVAS, highlightthickness=1, highlightbackground=BORDER)
        cards_host.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))
        cards_canvas = tk.Canvas(cards_host, bg=BG_CANVAS, highlightthickness=0, bd=0)
        cards_sb = ttk.Scrollbar(cards_host, orient=tk.VERTICAL, command=cards_canvas.yview, style="Dark.Vertical.TScrollbar")
        cards_canvas.configure(yscrollcommand=cards_sb.set)
        cards_sb.pack(side=tk.RIGHT, fill=tk.Y)
        cards_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        cards_inner = tk.Frame(cards_canvas, bg=BG_CANVAS)
        cards_win_id = cards_canvas.create_window((0, 0), window=cards_inner, anchor="nw")
        cards_inner.bind("<Configure>", lambda _e: cards_canvas.configure(scrollregion=cards_canvas.bbox("all")))
        cards_canvas.bind("<Configure>", lambda e: cards_canvas.itemconfigure(cards_win_id, width=max(320, e.width - 6)))

        def _on_mcp_wheel(ev: tk.Event) -> None:
            try:
                if cards_canvas.winfo_exists():
                    cards_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")
            except Exception:
                pass

        cards_canvas.bind_all("<MouseWheel>", _on_mcp_wheel, add="+")
        win.bind("<Destroy>", lambda e: cards_canvas.unbind_all("<MouseWheel>") if e.widget is win else None)

        def _prompt_api_key_and_save(item: MCPCatalogItem) -> None:
            kd = _DarkModal(win, f"Configurar {item.title}", width=480, height=300)
            kh = tk.Frame(kd, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
            kh.pack(fill=tk.X)
            tk.Label(kh, text=f"{item.icon} Conectar {item.title}", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 11, "bold")).pack(
                anchor="w", padx=14, pady=(10, 2)
            )
            tk.Label(
                kh,
                text="Las claves se guardan como variable de entorno de Windows (nunca en texto plano en mcp_config.json).",
                bg=BG_SURFACE,
                fg=FG_SECONDARY,
                font=("Segoe UI", 8),
                wraplength=440,
                justify=tk.LEFT,
            ).pack(anchor="w", padx=14, pady=(0, 8))

            kb = tk.Frame(kd, bg=BG_CANVAS)
            kb.pack(fill=tk.BOTH, expand=True, padx=14, pady=10)
            var_entries: dict[str, tk.StringVar] = {}
            for vs in item.variables:
                row_v = tk.Frame(kb, bg=BG_CANVAS)
                row_v.pack(fill=tk.X, pady=(0, 6))
                tk.Label(row_v, text=f"{vs.title} ({vs.name}):", bg=BG_CANVAS, fg=FG_PRIMARY, font=("Segoe UI", 8, "bold")).pack(anchor="w")
                if vs.description:
                    tk.Label(row_v, text=vs.description, bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7), wraplength=430, justify=tk.LEFT).pack(anchor="w")
                sv = tk.StringVar(value=os.environ.get(vs.name, ""))
                ent = tk.Entry(
                    row_v, textvariable=sv, show="*", bg=BG_INPUT, fg="#ffffff", insertbackground="#ffffff",
                    relief=tk.FLAT, highlightthickness=1, highlightbackground=BORDER, font=("Consolas", 9),
                )
                ent.pack(fill=tk.X, pady=(3, 2), ipady=4)
                if vs.link:
                    self._make_btn(row_v, f"🌐 Obtener clave en {vs.link[:40]}...", lambda u=vs.link: webbrowser.open(u), padx=6, pady=2).pack(anchor="w")
                var_entries[vs.name] = sv

            kf = tk.Frame(kd, bg=BG_CANVAS)
            kf.pack(fill=tk.X, padx=14, pady=(0, 12))

            def _save_keys() -> None:
                missing = [k for k, v in var_entries.items() if not v.get().strip()]
                if missing:
                    mcp_action_lbl.config(text=f"⚠ Falta completar: {', '.join(missing)}.", fg=ACCENT_BRIGHT)
                    return
                for k, v in var_entries.items():
                    set_windows_user_env_var(k, v.get().strip())
                save_mcp_server_entry(item.server_id, dict(item.config_entry))
                kd.destroy()
                mcp_action_lbl.config(text=f"✓ Guardado '{item.title}' y variable(s) de entorno en Windows. Recargando MCP...", fg=GREEN)
                _render_cards()
                _reload_mcp_async()

            self._make_primary_btn(kf, "Guardar y conectar", _save_keys, padx=12, pady=4).pack(side=tk.RIGHT, padx=(6, 0))
            self._make_btn(kf, "Cancelar", kd.destroy, padx=10, pady=4).pack(side=tk.RIGHT)

        def _connect_item(item: MCPCatalogItem) -> None:
            if item.auth_mode == "sidecar_only":
                mcp_action_lbl.config(
                    text=f"ℹ '{item.title}' es un panel visual interno de Antigravity; no se conecta como MCP externo.",
                    fg=FG_SECONDARY,
                )
                return
            if item.requires_node and not is_node_installed():
                mcp_action_lbl.config(
                    text=f"⚠ '{item.title}' requiere Node.js. Pulsa '⬇ Instalar Node.js LTS (opcional)' arriba.",
                    fg=ACCENT_BRIGHT,
                )
                return
            if item.requires_uvx and not is_uvx_installed():
                mcp_action_lbl.config(
                    text=f"⚠ '{item.title}' requiere Python `uvx`. Instálalo con: pip install uv (abriendo guía oficial).",
                    fg=ACCENT_BRIGHT,
                )
                if item.guide_url:
                    webbrowser.open(item.guide_url)
                return
            if item.auth_mode == "api_key" and item.variables:
                _prompt_api_key_and_save(item)
                return
            if item.auth_mode == "guide_only":
                if item.config_entry:
                    save_mcp_server_entry(item.server_id, dict(item.config_entry))
                if item.guide_url:
                    webbrowser.open(item.guide_url)
                mcp_action_lbl.config(
                    text=f"📖 Guía oficial abierta para '{item.title}'. {item.guide_text.replace(chr(10), ' ')}",
                    fg=BLUE_INFO,
                )
                _render_cards()
                return

            entry = dict(item.config_entry)
            if item.default_folder_arg:
                chosen_dir = filedialog.askdirectory(
                    parent=win,
                    title=f"Elige la carpeta que podrá usar '{item.title}'",
                    initialdir=str(Path.home()),
                )
                if not chosen_dir:
                    return
                args_copy = list(entry.get("args") or [])
                if args_copy:
                    args_copy[-1] = chosen_dir
                entry["args"] = args_copy

            save_mcp_server_entry(item.server_id, entry)
            if item.auth_mode == "oauth_remote" and item.remote_login_url:
                npx_bin = resolve_node_executable("npx")
                if npx_bin:
                    try:
                        subprocess.Popen(
                            ["cmd", "/c", "start", f"MCP Login - {item.title}", npx_bin, "-y", "mcp-remote", item.remote_login_url],
                            cwd=str(PROJECT_ROOT),
                        )
                        mcp_action_lbl.config(
                            text=f"🌐 Inicio de sesión abierto para '{item.title}'. Autoriza en tu navegador y luego pulsa '↻ Recargar MCP'.",
                            fg=BLUE_INFO,
                        )
                    except Exception as exc:
                        mcp_action_lbl.config(text=f"Error lanzando login de {item.title}: {exc}", fg=RED)
                else:
                    webbrowser.open(item.guide_url or item.remote_login_url)
                    mcp_action_lbl.config(text=f"✓ Guardado '{item.title}'. Instala Node.js para OAuth automático.", fg=ACCENT_BRIGHT)
                _render_cards()
                return

            mcp_action_lbl.config(text=f"✓ '{item.title}' añadido a mcp_config.json. Conectando...", fg=GREEN)
            _render_cards()
            _reload_mcp_async()

        def _disconnect_item(item: MCPCatalogItem) -> None:
            remove_mcp_server_entry(item.server_id)
            mcp_action_lbl.config(text=f"🗑 '{item.title}' eliminado de mcp_config.json. Pulsa '↻ Recargar MCP' para aplicar.", fg=FG_SECONDARY)
            _render_cards()

        def _render_cards(*_: Any) -> None:
            if not win.winfo_exists():
                return
            for w in cards_inner.winfo_children():
                w.destroy()

            status = self.app.mcp.get_status() if hasattr(self.app, "mcp") and self.app.mcp else {}
            local_servers = (load_local_mcp_config().get("mcpServers") or {})
            items = build_mcp_catalog(skill_manager=getattr(self.app, "skills", None))
            q = search_var.get().strip().lower()
            cf = cat_filter.get()

            shown: list[MCPCatalogItem] = []
            for it in items:
                is_cfg = it.server_id in local_servers and not (local_servers.get(it.server_id) or {}).get("disabled")
                is_conn = bool((status.get(it.server_id) or {}).get("connected"))
                if cf == "installed" and it.category != "installed":
                    continue
                if cf == "community" and it.category != "community":
                    continue
                if cf == "discovered" and it.category != "discovered":
                    continue
                if cf == "connected" and not (is_cfg or is_conn):
                    continue
                if q and q not in it.title.lower() and q not in it.description.lower() and q not in it.server_id.lower() and q not in it.transport_label.lower():
                    continue
                shown.append(it)

            if not shown:
                tk.Label(
                    cards_inner,
                    text="No hay conectores que coincidan con ese filtro.",
                    bg=BG_CANVAS,
                    fg=FG_MUTED,
                    font=("Segoe UI", 9),
                    pady=24,
                ).pack()
                return

            for it in shown:
                st_info = status.get(it.server_id) or {}
                is_conn = bool(st_info.get("connected"))
                is_cfg = it.server_id in local_servers and not (local_servers.get(it.server_id) or {}).get("disabled")
                err_txt = str(st_info.get("error") or "")

                b_col = GREEN if is_conn else (BORDER_FOCUS if is_cfg else BORDER)
                rc = _RoundedCard(cards_inner, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=b_col, radius=10, pad=2)
                rc.pack(fill=tk.X, padx=8, pady=4)
                cb = rc.body

                hdr_r = tk.Frame(cb, bg=BG_SURFACE)
                hdr_r.pack(fill=tk.X, padx=10, pady=(7, 2))
                tk.Label(hdr_r, text=f"{it.icon}  {it.title}", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
                sk_badge = f" · {it.skills_count} skill(s)" if it.skills_count else ""
                cat_lbl = {"installed": "Plugin", "community": "Comunidad", "discovered": "Auto-detectado"}.get(it.category, "MCP")
                self._make_pill(hdr_r, f"{cat_lbl}{sk_badge}", bg=BG_ELEVATED, fg=FG_SECONDARY).pack(side=tk.LEFT, padx=(6, 0))
                self._make_pill(hdr_r, it.transport_label, bg=ACCENT_SOFT, fg=ACCENT_TEXT).pack(side=tk.LEFT, padx=(5, 0))

                if is_conn:
                    self._make_pill(hdr_r, f"● Conectado ({st_info.get('tools', 0)} tools)", bg="#0f2f1e", fg=GREEN).pack(side=tk.RIGHT)
                elif is_cfg:
                    self._make_pill(hdr_r, "◐ Configurado" if not err_txt else "⚠ Revisar", bg="#2a2210", fg=ACCENT_BRIGHT).pack(side=tk.RIGHT)
                elif it.auth_mode == "sidecar_only":
                    self._make_pill(hdr_r, "Solo Antigravity", bg=BG_ELEVATED, fg=FG_MUTED).pack(side=tk.RIGHT)

                tk.Label(
                    cb, text=it.description, bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8),
                    anchor="w", justify=tk.LEFT, wraplength=780,
                ).pack(fill=tk.X, padx=10, pady=(1, 2))
                if err_txt and is_cfg and not is_conn:
                    tk.Label(
                        cb, text=f"Último error: {err_txt[:150]}", bg=BG_SURFACE, fg=RED,
                        font=("Consolas", 7), anchor="w", justify=tk.LEFT, wraplength=780,
                    ).pack(fill=tk.X, padx=10, pady=(0, 2))

                act_r = tk.Frame(cb, bg=BG_SURFACE)
                act_r.pack(fill=tk.X, padx=10, pady=(3, 7))
                if it.guide_url:
                    self._make_btn(act_r, "📖 Guía oficial", lambda u=it.guide_url: webbrowser.open(u), padx=8, pady=2).pack(side=tk.LEFT, padx=(0, 5))
                if it.local_alt_hint:
                    tk.Label(act_r, text=it.local_alt_hint, bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7)).pack(side=tk.LEFT, padx=(4, 0))

                if is_cfg:
                    self._make_btn(
                        act_r, "✕ Quitar", lambda x=it: _disconnect_item(x),
                        bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d", padx=8, pady=2,
                    ).pack(side=tk.RIGHT, padx=(5, 0))

                if it.auth_mode == "sidecar_only":
                    pass
                elif it.auth_mode == "oauth_remote":
                    self._make_primary_btn(
                        act_r, "🔗 Re-autenticar" if is_cfg else "🔗 Conectar e iniciar sesión",
                        lambda x=it: _connect_item(x), padx=10, pady=3,
                    ).pack(side=tk.RIGHT)
                elif it.auth_mode == "api_key":
                    self._make_primary_btn(
                        act_r, "🔑 Actualizar API Key" if is_cfg else "🔑 Configurar API Key",
                        lambda x=it: _connect_item(x), padx=10, pady=3,
                    ).pack(side=tk.RIGHT)
                elif it.auth_mode == "guide_only":
                    self._make_soft_btn(
                        act_r, "📖 Configurar / Abrir guía", lambda x=it: _connect_item(x), padx=10, pady=3,
                    ).pack(side=tk.RIGHT)
                else:
                    self._make_primary_btn(
                        act_r, "↻ Reconectar" if is_cfg else "⚡ Conectar en 1 clic",
                        lambda x=it: _connect_item(x), padx=10, pady=3,
                    ).pack(side=tk.RIGHT)

        search_var.trace_add("write", _render_cards)
        _update_node_banner()
        _set_filter("all")

        def _edit_mcp(path: Path) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or not path.read_text(encoding="utf-8", errors="replace").strip():
                ex = PROJECT_ROOT / "mcp_config.example.json"
                path.write_text(
                    ex.read_text(encoding="utf-8") if ex.exists() else '{\n  "mcpServers": {}\n}\n',
                    encoding="utf-8",
                )
            os.startfile(str(path))  # type: ignore[attr-defined]

        mrow = tk.Frame(tm, bg=BG_SIDEBAR)
        mrow.pack(fill=tk.X, padx=10, pady=(0, 8))
        self._make_btn(mrow, "Editar mcp_config.json", lambda: _edit_mcp(PROJECT_ROOT / "mcp_config.json")).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(
            mrow, "Abrir global ~/.gemini/config/mcp_config.json", lambda: _edit_mcp(Path.home() / ".gemini" / "config" / "mcp_config.json")
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(mrow, "↻ Refrescar fichas", lambda: (_update_node_banner(), _render_cards())).pack(side=tk.RIGHT)

        if initial_tab == "mcp":
            nb.select(tm)

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(fill=tk.X, padx=14, pady=(0, 10))
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

    def _open_vram_dialog(self) -> None:
        win = _DarkModal(self.root, "Control de VRAM y Modelos en GPU", width=580, height=400)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Memoria de Video (VRAM) — GPU", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(12, 2)
        )
        tk.Label(
            hdr,
            text="Descarga el modelo activo o todos los modelos de Ollama para liberar el 100% de la VRAM.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)
        vwrap, txt = self._make_scrollable_text(body, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=12, pady=10, height=9)
        vwrap.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        def _refresh_view() -> None:
            def _worker() -> None:
                vram_res = self.app._get_vram_status()
                running = self.app.llm.get_running_models() if self.app.llm.is_server_running() else []
                lines = []
                if vram_res.ok and isinstance(vram_res.output, dict):
                    lines.append(f"GPU: {vram_res.output.get('gpu')}")
                    lines.append(
                        f"Usada: {vram_res.output.get('vram_used')}  |  "
                        f"Libre: {vram_res.output.get('vram_free')}  |  Total: {vram_res.output.get('vram_total')}"
                    )
                else:
                    lines.append("GPU: No se pudo consultar nvidia-smi.")
                lines.append("\nModelos de Ollama en VRAM:")
                if running:
                    for m in running:
                        lines.append(f"  • {m.get('name')}  —  {m.get('vram_gb')} GB VRAM")
                else:
                    lines.append("  (Ninguno cargado — 0 MB usados por el asistente)")
                content = "\n".join(lines)
                try:
                    if win.winfo_exists():
                        win.after(
                            0,
                            lambda: (
                                txt.config(state=tk.NORMAL),
                                txt.delete("1.0", tk.END),
                                txt.insert("1.0", content),
                                txt.config(state=tk.DISABLED),
                            ),
                        )
                except Exception:
                    pass

            threading.Thread(target=_worker, daemon=True).start()

        _refresh_view()

        def _unload_all() -> None:
            self._log_console("Cerrando todos los modelos de Ollama en VRAM...", "warn")

            def _w() -> None:
                n = self.app.llm.unload_all_models()
                self._enqueue("console", ("ok", f"VRAM liberada ({n} modelo(s) descargado(s))."))
                self._refresh_status_async()
                if win.winfo_exists():
                    win.after(300, _refresh_view)

            threading.Thread(target=_w, daemon=True).start()

        row = tk.Frame(body, bg=BG_CANVAS)
        row.pack(fill=tk.X)
        self._make_soft_btn(row, "⏻ Cerrar todos (0 MB VRAM)", _unload_all).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(row, "Precalentar activo", lambda: (self._warmup_async(), win.after(1500, _refresh_view))).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(row, "↻ Actualizar", _refresh_view).pack(side=tk.LEFT)
        self._make_btn(row, "Cerrar", win.destroy).pack(side=tk.RIGHT)

    def _ask_rounded_confirm(
        self,
        title: str,
        message: str,
        parent: Optional[tk.Misc] = None,
        yes_text: str = "Sí, confirmar",
        no_text: str = "Cancelar",
    ) -> bool:
        """Diálogo modal oscuro y redondeado de confirmación (reemplaza el messagebox blanco clásico)."""
        host = parent if isinstance(parent, (tk.Tk, tk.Toplevel)) and parent.winfo_exists() else self.root
        dlg = _DarkModal(self.root, title, width=500, height=235)
        dlg.minsize(420, 200)
        dlg.transient(host)

        ans = {"ok": False}
        card = _RoundedCard(dlg, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER_FOCUS, radius=12, pad=4)
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)
        tk.Label(
            card.body,
            text=title,
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(10, 4))
        tk.Label(
            card.body,
            text=message,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            wraplength=430,
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(0, 14))

        btns = tk.Frame(card.body, bg=BG_SURFACE)
        btns.pack(fill=tk.X, padx=14, pady=(0, 10))

        def _choose(v: bool) -> None:
            ans["ok"] = v
            if dlg.winfo_exists():
                dlg.destroy()

        self._make_btn(btns, no_text, lambda: _choose(False), padx=14, pady=5).pack(side=tk.RIGHT, padx=(6, 0))
        self._make_primary_btn(btns, yes_text, lambda: _choose(True), padx=14, pady=5).pack(side=tk.RIGHT)
        dlg.bind("<Return>", lambda _e: _choose(True))
        dlg.bind("<Escape>", lambda _e: _choose(False))
        dlg.wait_window()
        return ans["ok"]

    def _setup_touch_and_dnd(self) -> None:
        """Activa controles táctiles (arrastre vertical / rueda táctil / zoom) y Drag & Drop nativo Win32."""
        # 1. Enrutamiento inteligente de rueda / gesto táctil de 1-2 dedos en Windows 11
        def _global_wheel(ev: tk.Event) -> None:
            if ev.state & 0x0004:  # Ctrl + rueda / pellizco táctil = zoom del chat
                self._adjust_chat_zoom(1 if ev.delta > 0 else -1)
                return
            w = self.root.winfo_containing(ev.x_root, ev.y_root)
            cur = w
            while cur is not None:
                if isinstance(cur, (tk.Text, tk.Listbox)):
                    cur.yview_scroll(int(-1 * (ev.delta / 120)), "units")
                    return
                if isinstance(cur, tk.Canvas) and cur.cget("yscrollcommand"):
                    cur.yview_scroll(int(-1 * (ev.delta / 120)), "units")
                    return
                cur = getattr(cur, "master", None)

        self.root.bind_all("<MouseWheel>", _global_wheel, add="+")

        # 2. Arrastre táctil (kinetic drag-scroll con dedo) en paneles de lectura y listas
        for widget in (self.chat_canvas, self.console_text, self.skills_listbox, self.sys_status_box):
            self._bind_touch_pan(widget)

        # 3. Atajo global Ctrl+V: dejar pasar pegado normal de texto en campos editables si no hay imagen
        def _root_paste(ev: tk.Event) -> Optional[str]:
            focused = self.root.focus_get()
            if focused is self.input_box:
                return None
            if isinstance(focused, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)):
                try:
                    from PIL import ImageGrab

                    if ImageGrab.grabclipboard() is None:
                        return None
                except Exception:
                    return None
                return None
            return self._on_paste_clipboard(ev)

        self.root.bind("<Control-v>", _root_paste, add="+")
        self.root.bind("<Control-V>", _root_paste, add="+")

        # 4. Drag & Drop nativo desde el Explorador de Windows (WM_DROPFILES)
        self._dnd_target = Win32DropTarget(self.root, self._on_files_dropped)
        self.root.after(180, self._dnd_target.install)

    def _bind_touch_pan(self, widget: tk.Misc) -> None:
        """Permite desplazar suavemente arrastrando en vertical en pantallas táctiles."""
        state = {"y": 0, "moved": False}

        def _start(ev: tk.Event) -> None:
            state["y"] = ev.y_root
            state["moved"] = False

        def _drag(ev: tk.Event) -> Optional[str]:
            dy = state["y"] - ev.y_root
            if abs(dy) >= 14:
                steps = int(dy / 14)
                if steps != 0 and hasattr(widget, "yview_scroll"):
                    widget.yview_scroll(steps, "units")  # type: ignore[attr-defined]
                    state["y"] = ev.y_root
                    state["moved"] = True
                    return "break"
            return None

        widget.bind("<ButtonPress-2>", _start, add="+")
        widget.bind("<B2-Motion>", _drag, add="+")
        if isinstance(widget, (tk.Listbox, tk.Canvas)):
            widget.bind("<ButtonPress-1>", _start, add="+")
            widget.bind("<B1-Motion>", _drag, add="+")

    def _adjust_chat_zoom(self, delta: int) -> None:
        self._chat_font_size = max(8, min(16, self._chat_font_size + delta))
        self.input_box.config(font=("Segoe UI", self._chat_font_size))
        self._rerender_all_bubbles()

    def _refresh_capabilities_async(self, model_name: Optional[str] = None) -> None:
        target = (model_name or self.app.config.llm.model).strip()

        def _worker() -> None:
            caps = self.app.llm.get_capabilities(target, refresh=True)
            self._enqueue("model_caps", (target, caps))

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_capabilities_to_ui(self, model_name: str, caps: ModelCapabilities) -> None:
        """Activa o desactiva menús y controles automáticamente según lo que soporte el modelo elegido."""
        self._current_caps = caps
        summary = caps.badge_summary()
        self.caps_pill.config(
            text=summary,
            fg=BLUE_INFO if caps.tools else ACCENT_TEXT,
            bg=BG_ELEVATED if caps.tools else ACCENT_SOFT,
        )
        self.model_caps_lbl.config(
            text=f"Capacidades ({model_name}): {summary}",
            fg=GREEN if (caps.tools and caps.vision) else (BLUE_INFO if caps.tools else ACCENT_TEXT),
        )

        # 1. Thinking (razonamiento interno)
        self.think_toggle.set_enabled(caps.thinking, disabled_note=" (No compatible)")
        self.show_think_toggle.set_enabled(caps.thinking, disabled_note=" (No compatible)")
        if not caps.thinking:
            self._show_thinking = False

        # 2. Tools & Skills / MCP
        if self.steps_entry is not None:
            self.steps_entry.config(state=tk.NORMAL if caps.tools else tk.DISABLED)
        if caps.tools:
            self.skill_toggle_btn.config(state=tk.NORMAL, text="Activar / Desactivar skill")
            self.skills_listbox.config(fg=FG_PRIMARY)
            self.skills_compat_lbl.config(
                text="✓ Modelo compatible con Tools, Skills y control autónomo de PC.",
                fg=GREEN,
            )
        else:
            self.skill_toggle_btn.config(state=tk.DISABLED, text="No compatible (modelo sin Tools)")
            self.skills_listbox.config(fg=FG_MUTED)
            self.skills_compat_lbl.config(
                text="⚠ Modelo solo conversacional: Tools, Skills y control de PC se desactivaron para evitar errores.",
                fg=ACCENT_TEXT,
            )

        # 3. Visión (fotos / imágenes / videos)
        if caps.vision:
            self.photo_btn.config(state=tk.NORMAL if not self._is_busy else tk.DISABLED, text="🖼 Foto")
        else:
            self.photo_btn.config(state=tk.DISABLED, text="🖼 Sin visión")
            # Si había imágenes/videos pendientes de un modelo anterior, limpiarlos para evitar errores
            incompatible = [p for p in self._pending_attachments if Path(p).suffix.lower() in (IMAGE_EXTS | VIDEO_EXTS)]
            if incompatible:
                for p in incompatible:
                    self._pending_attachments.remove(p)
                self._render_attachments_bar()
                self._log_console(
                    f"Se quitaron {len(incompatible)} imagen(es)/video(s) adjuntos porque '{model_name}' no soporta visión.",
                    "warn",
                )

    def _switch_model_with_prompt(self, new_model: str, close_parent: Optional[tk.Toplevel] = None) -> None:
        old_model = self.app.config.llm.model
        new_model = new_model.strip()
        if not new_model:
            return
        installed_names = {m.get("name", "") for m in self._installed_models}
        if installed_names and not any(n == new_model or n.startswith(f"{new_model}:") for n in installed_names):
            self._open_model_manager_dialog(prefill_model=new_model)
            return
        unload_old = False
        if new_model != old_model and self._running_models:
            unload_old = self._ask_rounded_confirm(
                "Cambiar modelo local",
                f"Vas a cambiar de '{old_model}' a '{new_model}'.\n\n"
                "¿Deseas descargar el modelo anterior de la VRAM ahora mismo?",
                parent=close_parent or self.root,
                yes_text="Sí, liberar VRAM",
                no_text="No por ahora",
            )
        self.model_var.set(new_model)
        self.app.config.llm.model = new_model
        save_config(self.app.config, self.config_path)
        self._apply_window_identity()
        self.model_pill.config(text=f"⬡ {new_model}")
        self._log_console(f"Modelo activo cambiado a: {new_model}", "ok")
        self._refresh_capabilities_async(new_model)
        if unload_old:
            threading.Thread(
                target=lambda: (self.app.llm.unload_vram(old_model), self._refresh_status_async()), daemon=True
            ).start()
        else:
            self._refresh_status_async()
        if close_parent is not None and close_parent.winfo_exists():
            close_parent.destroy()

    def _on_model_selected(self, _event: Any = None) -> None:
        chosen = self.model_var.get().strip()
        if chosen and chosen != self.app.config.llm.model:
            self._switch_model_with_prompt(chosen)

    # ------------------------------------------------------------------
    # Helpers de UI / Consola / Cola
    # ------------------------------------------------------------------

    def _attach_live_voice_telemetry(self) -> None:
        """Conecta logs, estados y transcripciones en vivo del servicio 24/7 unificado con la consola y el chat."""
        # 1. Transcripción de voz en vivo -> burbujas reales en el chat
        def _on_voice_transcript(role: str, text: str) -> None:
            clean = (text or "").strip()
            if not clean:
                return
            ts = datetime.now().strftime("%H:%M")
            if role == "user":
                self._enqueue("add_bubble", ("user", f"TÚ · VOZ · {ts}", clean))
            else:
                self._enqueue("add_bubble", ("bot", f"{self.assistant_name.upper()} · VOZ · {ts}", clean))

        self.app.voice_transcript_cb = _on_voice_transcript

        # 2. Estado en vivo -> indicador superior (dot + etiqueta)
        state_palette = {
            "listening": (GREEN, "Escuchando"),
            "recording": (BLUE_INFO, "Grabando voz..."),
            "thinking": (VIOLET, "Pensando..."),
            "executing": (ACCENT, "Ejecutando..."),
            "speaking": (ACCENT_TEXT, "Hablando..."),
            "confirming": (ACCENT, "Confirmando..."),
            "paused": (FG_MUTED, "Escucha pausada"),
            "error": (RED, "Error"),
        }

        def _on_state_evt(new_state: Any, detail: str) -> None:
            key = getattr(new_state, "name", str(new_state)).lower()
            col, base_lbl = state_palette.get(key, (FG_SECONDARY, key))
            lbl = detail.strip() if detail and len(detail.strip()) <= 36 else base_lbl
            self._enqueue("status", (col, lbl))
            self._enqueue("voice_busy", key in ("recording", "thinking", "executing", "speaking", "confirming"))

        try:
            self.app.state.subscribe(_on_state_evt)
        except Exception:
            pass

        # 3. Logging Handler en vivo -> Consola inferior (filtra HTTP/ruido técnico)
        ui_self = self

        class _StudioConsoleHandler(logging.Handler):
            _ALLOWED_PREFIXES = ("jarvis.", "faster_whisper")
            _SKIP_SUBSTRINGS = (
                "HTTP Request:",
                "No se pudo recargar config",
                "Wake stream status:",
            )

            def emit(self, record: logging.LogRecord) -> None:
                try:
                    lname = record.name or ""
                    if not lname.startswith(self._ALLOWED_PREFIXES) and lname != "jarvis":
                        return
                    msg = record.getMessage()
                    if any(s in msg for s in self._SKIP_SUBSTRINGS):
                        return
                    short = lname.split(".")[-1]
                    low = msg.lower()
                    if record.levelno >= logging.ERROR:
                        tag = "err"
                    elif (
                        record.levelno >= logging.WARNING
                        or "ignorada" in low
                        or "ignorado" in low
                        or "no coincidió" in low
                        or "descartad" in low
                        or "rechaz" in low
                        or "falló" in low
                        or "pausada" in low
                    ):
                        tag = "warn"
                    elif (
                        "aceptada" in low
                        or "aceptado" in low
                        or "detectada" in low
                        or "reanudada" in low
                        or "cargado" in low
                        or "registrado" in low
                    ):
                        tag = "ok"
                    else:
                        tag = "info"
                    ui_self._enqueue("console", (tag, f"[{short}] {msg}"))
                except Exception:
                    pass

        handler = _StudioConsoleHandler(level=logging.INFO)
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        self._studio_log_handler = handler

    def _enqueue(self, kind: str, payload: Any = None) -> None:
        self._ui_queue.put((kind, payload))

    def _drain_queue(self) -> None:
        try:
            if self._show_sig_file.exists():
                mt_s = self._show_sig_file.stat().st_mtime
                if mt_s > self._last_show_sig_mtime:
                    self._last_show_sig_mtime = mt_s
                    self.show_window()
        except Exception:
            pass
        try:
            if CANCEL_SIGNAL_FILE.exists():
                mt = CANCEL_SIGNAL_FILE.stat().st_mtime
                if mt > self._last_cancel_sig_mtime:
                    self._last_cancel_sig_mtime = mt
                    self._cancel_operation()
        except Exception:
            pass
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "append":
                    tag, text = payload
                    self._append_raw(tag, text)
                elif kind == "console":
                    tag, msg = payload
                    self._log_console(msg, tag)
                elif kind == "status":
                    color, label = payload
                    self.status_dot.config(fg=color)
                    self.status_label.config(text=label)
                elif kind == "busy":
                    self._is_busy = bool(payload)
                    can_cancel = bool(self._is_busy or self._voice_active)
                    self.send_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                    self.cancel_btn.config(state=tk.NORMAL if can_cancel else tk.DISABLED)
                    self.mic_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                    self.attach_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                    self.photo_btn.config(
                        state=tk.DISABLED if (self._is_busy or not self._current_caps.vision) else tk.NORMAL
                    )
                elif kind == "voice_busy":
                    self._voice_active = bool(payload)
                    can_cancel = bool(self._is_busy or self._voice_active)
                    self.cancel_btn.config(state=tk.NORMAL if can_cancel else tk.DISABLED)
                elif kind == "stream_start":
                    self._start_streaming_bubble()
                elif kind == "stream_token":
                    self._append_streaming_token(str(payload))
                elif kind == "add_bubble":
                    role, header, body_txt = payload
                    self._finalize_streaming_if_any()
                    self._push_bubble(role, header, body_txt)
                elif kind == "models":
                    self._apply_models_list(payload)
                elif kind == "model_caps":
                    m_name, caps = payload
                    self._apply_capabilities_to_ui(m_name, caps)
                elif kind == "status_pills":
                    ollama_ok, vram_text, sys_dump, running = payload
                    self._running_models = running
                    self.ollama_pill.config(
                        text="● Ollama" if ollama_ok else "● Ollama OFF",
                        fg=GREEN if ollama_ok else RED,
                        bg=GREEN_SOFT if ollama_ok else RED_SOFT,
                    )
                    self.vram_pill.config(text=vram_text)
                    self._set_sys_status_text(sys_dump)
                elif kind == "set_input":
                    self.input_box.delete("1.0", tk.END)
                    self.input_box.insert("1.0", payload)
                    self._send_text_message()
                elif kind == "confirm_req":
                    summary, event, box = payload
                    box["ans"] = self._ask_rounded_confirm(
                        f"{self.assistant_name} — Confirmación de seguridad",
                        f"{summary}\n\n¿Autorizas ejecutar esta acción?",
                        parent=self.root,
                    )
                    event.set()
                elif kind == "pilot_step":
                    step_n, lbl_p = payload
                    if self._pilot_hud is not None:
                        self._pilot_hud.accent_hex = self.app.config.theme.accent
                        self._pilot_hud.show_step(step_n, lbl_p)
                elif kind == "pilot_done":
                    lbl_d, kind_d = payload
                    if self._pilot_hud is not None:
                        self._pilot_hud.show_done(lbl_d, state_kind=kind_d)
                elif kind == "update_check":
                    info, silent = payload
                    self._apply_update_badge(info, silent=silent)
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            try:
                is_hidden = self.root.state() in ("withdrawn", "iconic")
            except Exception:
                is_hidden = False
            self.root.after(300 if is_hidden else 80, self._drain_queue)

    def _scroll_chat_bottom(self) -> None:
        try:
            self.chat_canvas.update_idletasks()
            vh = max(100, self.chat_canvas.winfo_height())
            if self._content_bottom_y > vh:
                self.chat_canvas.yview_moveto(1.0)
            else:
                self.chat_canvas.yview_moveto(0.0)
            self._render_mandala_once()
        except Exception:
            pass

    def _update_bubble_wraplengths(self) -> None:
        self._chat_wrap_job = None
        if not hasattr(self, "chat_canvas") or not self.chat_canvas.winfo_exists():
            return
        self._layout_canvas_bubbles()
        self._render_mandala_once()

    def _layout_canvas_bubbles(self) -> None:
        """Dibuja todas las burbujas directamente sobre `self.chat_canvas` con soporte de difuminado alpha, paneo fluido y Mandala visible detrás."""
        if not hasattr(self, "chat_canvas") or not self.chat_canvas.winfo_exists():
            return
        c = self.chat_canvas
        c.delete("chat_bubble_item")

        cw = c.winfo_width()
        if cw < 120:
            cw = max(460, self.root.winfo_width() - 430)
        vh = max(180, c.winfo_height())

        alpha = max(0.0, min(1.0, self._chat_alpha))
        if alpha <= 0.015:
            # Chat oculto en modo Showcase: mantener región de scroll limpia
            self._content_bottom_y = vh
            c.configure(scrollregion=(0, 0, cw, vh))
            return

        import tkinter.font as tkfont

        mode = (getattr(self.app.config.ui, "chat_layout", "stacked") or "stacked").strip().lower()
        body_font = ("Segoe UI", self._chat_font_size)
        hdr_font = ("Segoe UI", 8, "bold")
        icon_font = ("Segoe UI", 9)

        y_cursor = 12.0 + self._chat_pan_y
        all_msgs = list(self._chat_messages)
        if self._streaming_active:
            ts = datetime.now().strftime("%H:%M")
            all_msgs.append(
                {
                    "role": "bot",
                    "header": f"{self.assistant_name.upper()} · {self.app.config.llm.model} · {ts} (escribiendo...)",
                    "text": (self._streaming_text or "") + " ▍",
                    "_streaming": "1",
                }
            )

        last_idx = len(all_msgs) - 1
        for idx, msg in enumerate(all_msgs):
            role = msg.get("role", "bot")
            header = msg.get("header", "")
            text = msg.get("text", "")
            is_last = idx == last_idx

            msg_alpha = alpha * (self._entry_alpha if is_last else 1.0)
            msg_y = y_cursor + (self._entry_offset_y if is_last else 0.0)

            if role == "user":
                raw_bg = ACCENT_SOFT
                raw_border = _mix_hex(ACCENT, BG_CANVAS, 0.35)
                raw_hdr_fg = BLUE_INFO if mode == "stacked" else ACCENT_TEXT
                raw_txt_fg = "#f8fafc"
                align_right = mode == "user_right"
                max_frac = 0.75 if mode != "stacked" else 0.94
            elif role == "welcome":
                raw_bg = BG_SURFACE
                raw_border = BORDER_FOCUS
                raw_hdr_fg = ACCENT_BRIGHT
                raw_txt_fg = FG_PRIMARY
                align_right = False
                max_frac = 0.94
            elif role == "err":
                raw_bg = RED_SOFT
                raw_border = "#5b1f2d"
                raw_hdr_fg = RED
                raw_txt_fg = RED
                align_right = False
                max_frac = 0.92
            else:
                raw_bg = BG_SURFACE
                raw_border = BORDER
                raw_hdr_fg = ACCENT_TEXT
                raw_txt_fg = FG_PRIMARY
                align_right = mode == "ai_right"
                max_frac = 0.78 if mode != "stacked" else 0.94

            # Mezcla translúcida sobre BG_SIDEBAR para que el brillo del Mandala se fusione y el fade-out sea 100% continuo
            b_bg = blend_hex(BG_SIDEBAR, raw_bg, 0.84 * msg_alpha)
            b_border = blend_hex(BG_SIDEBAR, raw_border, msg_alpha)
            hdr_fg = blend_hex(BG_SIDEBAR, raw_hdr_fg, msg_alpha)
            txt_fg = blend_hex(BG_SIDEBAR, raw_txt_fg, msg_alpha)
            ic_fg = blend_hex(BG_SIDEBAR, FG_SECONDARY, msg_alpha)

            max_bw = max(240, int(cw * max_frac) - 24)
            inner_wrap = max(180, max_bw - 28)

            # Crear texto primero en coordenadas temporales para medir su caja exacta
            hdr_id = c.create_text(
                0, 0, text=header, fill=hdr_fg, font=hdr_font, anchor="nw", tags=("chat_bubble_item",)
            )
            body_id = c.create_text(
                0,
                0,
                text=text,
                fill=txt_fg,
                font=body_font,
                width=inner_wrap,
                anchor="nw",
                tags=("chat_bubble_item",),
            )
            hb = c.bbox(hdr_id) or (0, 0, 120, 18)
            bb = c.bbox(body_id) or (0, 0, 160, 22)
            hdr_w = hb[2] - hb[0]
            hdr_h = max(16, hb[3] - hb[1])
            body_w = bb[2] - bb[0]
            body_h = max(18, bb[3] - bb[1])

            icons_w = 82 if role == "user" else (56 if role == "bot" else 0)
            content_w = max(hdr_w + icons_w + 16, body_w)
            bw = min(max_bw, max(190, content_w + 28))
            bh = hdr_h + body_h + 22

            x0 = (cw - 14 - bw) if align_right else 14
            x1 = x0 + bw
            y0 = msg_y
            y1 = y0 + bh

            # Dibujar tarjeta redondeada detrás del texto de esta burbuja
            before_ids = set(c.find_all())
            _draw_rounded_rect(c, x0, y0, x1, y1, radius=14, fill=b_bg, outline=b_border, width=1)
            for pid in set(c.find_all()) - before_ids:
                c.addtag_withtag("chat_bubble_item", pid)
                c.tag_lower(pid, hdr_id)

            c.coords(hdr_id, x0 + 14, y0 + 8)
            c.coords(body_id, x0 + 14, y0 + 11 + hdr_h)

            # Iconos interactivos por mensaje (Copiar / Editar / Reintentar / Hablar)
            if role in ("user", "bot") and text and not msg.get("_streaming") and msg_alpha > 0.35:
                ix = x1 - 14
                iy = y0 + 8

                def _bind_ic(sym: str, cb: Callable[[], None]) -> None:
                    nonlocal ix
                    tid = c.create_text(
                        ix, iy, text=sym, fill=ic_fg, activefill=ACCENT_BRIGHT, font=icon_font, anchor="ne", tags=("chat_bubble_item",)
                    )
                    c.tag_bind(tid, "<Button-1>", lambda _e, fn=cb: fn())
                    ix -= 22

                def _do_copy(t: str = text) -> None:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(t)
                    self._log_console("Mensaje copiado al portapapeles.", "ok")

                _bind_ic("⧉", _do_copy)
                if role == "user":
                    _bind_ic("↻", lambda t=text: (not self._is_busy) and (self.input_box.delete("1.0", tk.END), self.input_box.insert("1.0", t), self._send_text_message()))
                    _bind_ic("✎", lambda t=text: (self.input_box.delete("1.0", tk.END), self.input_box.insert("1.0", t), self.input_box.focus_set()))
                elif role == "bot":
                    _bind_ic("🔊", lambda t=text: threading.Thread(target=self._speak_text_worker, args=(t,), daemon=True).start())

            y_cursor += bh + 9.0

        self._content_bottom_y = int(max(vh, y_cursor + 14))
        c.configure(scrollregion=(0, 0, cw, self._content_bottom_y))
        if self._mandala is not None:
            c.tag_lower(NeuralMandalaVisualizer.TAG)

    def _animate_last_bubble_entry(self) -> None:
        if self._entry_anim_job is not None:
            try:
                self.root.after_cancel(self._entry_anim_job)
            except Exception:
                pass
        self._entry_offset_y = 14.0
        self._entry_alpha = 0.25

        def _step(k: int) -> None:
            self._entry_anim_job = None
            if not self.root.winfo_exists():
                return
            t = min(1.0, (k + 1) / 8.0)
            ease = 1.0 - (1.0 - t) ** 3
            self._entry_offset_y = 14.0 * (1.0 - ease)
            self._entry_alpha = 0.25 + 0.75 * ease
            self._layout_canvas_bubbles()
            if k + 1 < 8:
                self._entry_anim_job = self.root.after(16, lambda: _step(k + 1))

        _step(0)

    def _push_bubble(self, role: str, header: str, text: str) -> None:
        entry = {"role": role, "header": header, "text": text}
        self._chat_messages.append(entry)
        # Si el chat está oculto, respetar la preferencia del usuario ('Mantener solo el fondo al escribir o hablar')
        if not self._chat_bubbles_visible:
            keep_only_bg = bool(getattr(self.app.config.ui, "keep_chat_hidden_on_send", True))
            if keep_only_bg:
                self._render_mandala_once()
                return
            if role in ("user", "bot", "err"):
                self._toggle_chat_bubbles_animated(force_visible=True)
        self._animate_last_bubble_entry()
        self._scroll_chat_bottom()

    def _start_streaming_bubble(self) -> None:
        if self._streaming_active:
            return
        self._streaming_active = True
        self._streaming_text = ""
        if not self._chat_bubbles_visible:
            if bool(getattr(self.app.config.ui, "keep_chat_hidden_on_send", True)):
                return
            self._toggle_chat_bubbles_animated(force_visible=True)
        self._layout_canvas_bubbles()
        self._scroll_chat_bottom()

    def _append_streaming_token(self, delta: str) -> None:
        if not self._streaming_active:
            self._start_streaming_bubble()
        self._streaming_text += delta
        if not self._chat_bubbles_visible and bool(getattr(self.app.config.ui, "keep_chat_hidden_on_send", True)):
            return
        if self._stream_flush_job is None and self.root.winfo_exists():
            self._stream_flush_job = self.root.after(40, self._flush_streaming_bubble)

    def _flush_streaming_bubble(self) -> None:
        self._stream_flush_job = None
        if not self._streaming_active or not self.root.winfo_exists():
            return
        self._layout_canvas_bubbles()
        self._scroll_chat_bottom()

    def _finalize_streaming_if_any(self) -> None:
        if self._stream_flush_job is not None:
            try:
                self.root.after_cancel(self._stream_flush_job)
            except Exception:
                pass
            self._stream_flush_job = None
        if self._streaming_active:
            self._layout_canvas_bubbles()
        self._streaming_bubble = None
        self._streaming_hdr_lbl = None
        self._streaming_lbl = None
        self._streaming_text = ""
        self._streaming_active = False

    def _rerender_all_bubbles(self) -> None:
        self._finalize_streaming_if_any()
        self._entry_offset_y = 0.0
        self._entry_alpha = 1.0
        self._layout_canvas_bubbles()
        self._scroll_chat_bottom()

    def _append_raw(self, tag: str, text: str) -> None:
        clean = text.rstrip("\n")
        if not clean:
            return
        if tag == "welcome_title":
            self._push_bubble("welcome", clean, "")
        elif tag == "welcome_body" and self._chat_messages and self._chat_messages[-1]["role"] == "welcome":
            self._chat_messages[-1]["text"] = clean
            self._rerender_all_bubbles()
        elif tag == "err_msg":
            self._push_bubble("err", "ERROR", clean)
        else:
            self._push_bubble("bot", self.assistant_name.upper(), clean)

    def _log_console(self, msg: str, tag: str = "info") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.console_text.config(state=tk.NORMAL)
        self.console_text.insert(tk.END, f"[{ts}] {msg}\n", tag)
        self.console_text.see(tk.END)
        self.console_text.config(state=tk.DISABLED)

    def _clear_console(self) -> None:
        self.console_text.config(state=tk.NORMAL)
        self.console_text.delete("1.0", tk.END)
        self.console_text.config(state=tk.DISABLED)

    def _append_welcome_card(self, name: str, model: str, skills_count: int, tools_count: int, mcp_count: int) -> None:
        self._push_bubble(
            "welcome",
            f"✦ Asistente de IA Local listo (Identidad: {name})",
            f"Modelo: {model}  •  {tools_count} herramientas  •  {skills_count} skills  •  {mcp_count} MCP.",
        )

    def _append_system(self, msg: str) -> None:
        self._log_console(msg, "info")

    def _append_user(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self._push_bubble("user", f"TÚ · {ts}", msg)

    def _set_sys_status_text(self, text: str) -> None:
        self.sys_status_box.config(state=tk.NORMAL)
        self.sys_status_box.delete("1.0", tk.END)
        self.sys_status_box.insert("1.0", text)
        self.sys_status_box.config(state=tk.DISABLED)

    def _gui_confirm(self, summary: str) -> bool:
        ev = threading.Event()
        box: dict[str, bool] = {"ans": False}
        self._enqueue("confirm_req", (summary, ev, box))
        ev.wait(timeout=60.0)
        return box["ans"]

    # ------------------------------------------------------------------
    # Acciones de chat
    # ------------------------------------------------------------------

    def _on_enter_key(self, event: tk.Event) -> str:
        if not (event.state & 0x0001):
            self._send_text_message()
            return "break"
        return ""

    def _on_shift_enter_key(self, _event: tk.Event) -> str:
        return ""

    def _add_attachment_paths(self, paths: list[str], source: str = "selector") -> int:
        added = 0
        blocked_visual: list[str] = []
        for raw_p in paths:
            p = Path(raw_p)
            if not p.exists() or not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext in (IMAGE_EXTS | VIDEO_EXTS) and not self._current_caps.vision:
                blocked_visual.append(p.name)
                continue
            sp = str(p)
            if sp not in self._pending_attachments:
                self._pending_attachments.append(sp)
                added += 1
        if blocked_visual:
            msg = (
                f"Imagen/video no compatible con '{self.app.config.llm.model}' (sin 👁 Visión): "
                f"{', '.join(blocked_visual[:3])}."
            )
            self._log_console(msg, "warn")
            self.status_dot.config(fg=ACCENT)
            self.status_label.config(text="Modelo actual sin visión")
        if added:
            self._render_attachments_bar()
            self._log_console(f"{added} archivo(s) añadido(s) desde {source}.", "ok")
        return added

    def _on_paste_clipboard(self, _event: Optional[tk.Event] = None) -> Optional[str]:
        """Soporte de Ctrl+V para pegar capturas/fotos del portapapeles o archivos copiados en el Explorador."""
        try:
            from PIL import Image, ImageGrab

            clip = ImageGrab.grabclipboard()
        except Exception:
            return None

        if clip is None:
            return None

        # Caso 1: Imagen en el portapapeles (Win+Shift+S, navegador, WhatsApp, Paint)
        if hasattr(clip, "save"):
            if not self._current_caps.vision:
                self._log_console(
                    f"No se puede pegar la foto: el modelo '{self.app.config.llm.model}' no soporta 👁 Visión.",
                    "warn",
                )
                self.status_dot.config(fg=ACCENT)
                self.status_label.config(text="Sin visión en este modelo")
                return "break"
            try:
                clip_dir = Path(tempfile.gettempdir()) / "jarvis_clipboard"
                clip_dir.mkdir(parents=True, exist_ok=True)
                out_path = clip_dir / f"captura_{datetime.now().strftime('%H%M%S_%f')[:9]}.png"
                clip.save(out_path, format="PNG")
                self._add_attachment_paths([str(out_path)], source="portapapeles (Ctrl+V)")
                return "break"
            except Exception as exc:
                self._log_console(f"Error al pegar imagen del portapapeles: {exc}", "err")
                return "break"

        # Caso 2: Lista de archivos copiados con Ctrl+C en el Explorador de Windows
        if isinstance(clip, list) and clip:
            self._add_attachment_paths([str(p) for p in clip], source="portapapeles (Ctrl+V)")
            return "break"

        return None

    def _on_files_dropped(self, paths: list[str]) -> None:
        """Recibe archivos arrastrados y soltados directamente sobre la ventana."""
        if not paths:
            return
        self._add_attachment_paths(paths, source="arrastrar y soltar")
        self.input_box.focus_set()

    def _pick_visual_media(self) -> None:
        if not self._current_caps.vision:
            self._log_console(
                f"El modelo '{self.app.config.llm.model}' no soporta visión. Elige uno con 👁 Visión (ej. gemma4:e4b).",
                "warn",
            )
            return
        paths = filedialog.askopenfilenames(
            title="Adjuntar fotos, imágenes o videos para visión",
            filetypes=[
                ("Fotos y videos", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.mp4 *.mkv *.avi *.mov *.webm"),
                ("Imágenes", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff"),
                ("Videos", "*.mp4 *.mkv *.avi *.mov *.webm *.wmv *.m4v"),
            ],
            parent=self.root,
        )
        if paths:
            self._add_attachment_paths(list(paths), source="selector visual")

    def _pick_attachments(self) -> None:
        if self._current_caps.vision:
            ftypes = [
                (
                    "Todos los soportados",
                    "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mkv *.avi *.mov *.webm "
                    "*.pdf *.docx *.xlsx *.xlsm *.txt *.md *.csv *.json *.yaml *.yml *.py *.js *.ts *.zip *.mp3 *.wav *.ogg",
                ),
                ("Documentos y código", "*.pdf *.docx *.xlsx *.xlsm *.txt *.md *.csv *.json *.yaml *.yml *.py *.js *.ts *.zip"),
                ("Imágenes y videos", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.mp4 *.mkv *.avi *.mov *.webm"),
                ("Todos los archivos", "*.*"),
            ]
        else:
            ftypes = [
                (
                    "Documentos, código y archivos (modelo sin visión)",
                    "*.pdf *.docx *.xlsx *.xlsm *.txt *.md *.csv *.json *.yaml *.yml *.py *.js *.ts *.zip *.mp3 *.wav *.ogg",
                ),
                ("Todos los archivos", "*.*"),
            ]
        paths = filedialog.askopenfilenames(
            title="Adjuntar documentos o archivos locales",
            filetypes=ftypes,
            parent=self.root,
        )
        if paths:
            self._add_attachment_paths(list(paths), source="selector de archivos")

    def _remove_attachment(self, path: str) -> None:
        if path in self._pending_attachments:
            self._pending_attachments.remove(path)
            self._render_attachments_bar()

    def _render_attachments_bar(self) -> None:
        for child in self.attachments_bar.winfo_children():
            child.destroy()
        if not self._pending_attachments:
            self.attachments_bar.pack_forget()
            return
        if not self.attachments_bar.winfo_ismapped():
            self.attachments_bar.pack(fill=tk.X, pady=(0, 4), before=self.composer_card)
        for p in self._pending_attachments:
            name = Path(p).name
            ext = Path(p).suffix.lower()
            icon = (
                "🖼" if ext in IMAGE_EXTS
                else "🎬" if ext in VIDEO_EXTS
                else "📄" if ext in {".pdf", ".docx", ".xlsx", ".xlsm"}
                else "🎵" if ext in {".mp3", ".wav", ".ogg", ".m4a"}
                else "📎"
            )
            chip_btn = self._make_soft_btn(
                self.attachments_bar,
                f"{icon} {name[:24]}   ×",
                lambda target=p: self._remove_attachment(target),
                padx=9,
                pady=3,
            )
            chip_btn.pack(side=tk.LEFT, padx=(0, 5), pady=2)
            _HoverTooltip(chip_btn, f"Archivo adjunto:\n{p}\nToca o haz clic para quitar.")

    def _send_text_message(self) -> None:
        if self._is_busy:
            return
        text = self.input_box.get("1.0", tk.END).strip()
        att_list = list(self._pending_attachments)
        if not text and not att_list:
            return
        self.input_box.delete("1.0", tk.END)
        self._pending_attachments.clear()
        self._render_attachments_bar()

        # Comandos visuales instantáneos (<0.05s, cambio inmediato entre los 12 modelos matemáticos)
        if not att_list:
            low_cmd = text.lower().strip(" .,!?¡¿")
            _mode_cmds = {
                "modo mandala": "jarvis_ultron",
                "modo ultron": "jarvis_ultron",
                "modo jarvis": "jarvis_ultron",
                "modo clasico": "classic_logo",
                "modo clásico": "classic_logo",
                "modo logo": "classic_logo",
                "mandala clasico": "classic_logo",
                "mandala clásico": "classic_logo",
                "modo caleidoscopio": "kaleidoscope",
                "modo nucleo": "neural_orb",
                "modo núcleo": "neural_orb",
                "modo lorenz": "lorenz_attractor",
                "atractor de lorenz": "lorenz_attractor",
                "modo lissajous": "lissajous",
                "modo fourier": "fourier_spirograph",
                "modo espirografo": "fourier_spirograph",
                "modo espirógrafo": "fourier_spirograph",
                "modo toroide": "clifford_torus",
                "modo clifford": "clifford_torus",
                "modo fibonacci": "fibonacci_spiral",
                "modo espiral": "fibonacci_spiral",
                "modo cimatica": "chladni_cymatics",
                "modo cimática": "chladni_cymatics",
                "modo chladni": "chladni_cymatics",
                "modo merkaba": "sacred_merkaba",
                "flor de la vida": "sacred_merkaba",
                "modo reactor": "arc_reactor",
                "reactor arc": "arc_reactor",
                "modo teseracto": "hypercube_tesseract",
                "modo hipercubo": "hypercube_tesseract",
                "modo fractal": "sierpinski_fractal",
                "modo sierpinski": "sierpinski_fractal",
                "modo rosa": "rose_maurer",
                "modo maurer": "rose_maurer",
                "modo orbital": "quantum_orbitals",
                "modo atomo": "quantum_orbitals",
                "modo átomo": "quantum_orbitals",
                "modo mobius": "mobius_ribbon",
                "modo möbius": "mobius_ribbon",
                "desactiva el fondo": "off",
            }
            if low_cmd in _mode_cmds:
                m_key = _mode_cmds[low_cmd]
                m_lbl = MANDALA_MODES[m_key]
                self._append_user(text)
                self.mandala_mode_var.set(m_lbl)
                self._on_mandala_settings_changed()
                self._push_bubble("bot", self.assistant_name.upper(), f"Modelo matemático cambiado a: {m_lbl}.")
                self._log_console(f"Fondo animado cambiado a: {m_lbl}", "ok")
                return
            if low_cmd in ("oculta el chat", "ocultar chat", "modo visualizador", "solo fondo"):
                self._toggle_chat_bubbles_animated(force_visible=False)
                return
            if low_cmd in ("muestra el chat", "mostrar chat"):
                self._toggle_chat_bubbles_animated(force_visible=True)
                return

        display_user = text
        if att_list:
            names = ", ".join(Path(p).name for p in att_list)
            display_user = f"{text}\n[📎 Adjuntos: {names}]" if text else f"[📎 Adjuntos: {names}]"
        self._append_user(display_user)

        self._enqueue("busy", True)
        self._enqueue("status", (VIOLET, "Pensando..."))
        speak_live = bool(self.speak_var.get() and not getattr(self.app.config.ui, "silent_mode", False))

        def worker() -> None:
            t0 = time.monotonic()
            tts_q: queue.Queue[Optional[str]] = queue.Queue()
            sent_buf: dict[str, Any] = {"buf": "", "sent_any": False}
            tts_thread: Optional[threading.Thread] = None

            if speak_live:
                def _tts_consumer() -> None:
                    while True:
                        chunk = tts_q.get()
                        if chunk is None or self.app.agent.cancel_event.is_set():
                            break
                        if getattr(self.app.config.ui, "silent_mode", False):
                            break
                        self._speak_text_worker(chunk)

                tts_thread = threading.Thread(target=_tts_consumer, name="JarvisStreamTTS", daemon=True)
                tts_thread.start()

            def _flush_sentences(force_all: bool = False) -> None:
                if not speak_live or self.app.agent.cancel_event.is_set():
                    return
                buf = sent_buf["buf"]
                if force_all:
                    tail = buf.strip()
                    sent_buf["buf"] = ""
                    if tail:
                        sent_buf["sent_any"] = True
                        tts_q.put(tail)
                    return
                parts = re.split(r"(?<=[.!?\n])\s+", buf)
                if len(parts) > 1:
                    for done_s in parts[:-1]:
                        clean_s = done_s.strip()
                        if len(clean_s) >= 8:
                            sent_buf["sent_any"] = True
                            tts_q.put(clean_s)
                    sent_buf["buf"] = parts[-1]

            def on_event(kind: str, payload: dict[str, Any]) -> None:
                if kind == "status":
                    self._enqueue("status", (VIOLET, payload.get("detail", "Pensando...")))
                elif kind == "stream_start":
                    sent_buf["buf"] = ""
                    self._enqueue("stream_start", None)
                elif kind == "token":
                    tok = str(payload.get("text", ""))
                    self._enqueue("stream_token", tok)
                    if speak_live and tok:
                        sent_buf["buf"] += tok
                        _flush_sentences(force_all=False)
                elif kind == "thinking" and self._show_thinking:
                    txt = str(payload.get("text", "")).strip()
                    if txt:
                        self._enqueue("console", ("think", f"THINK: {txt[:420]}"))
                elif kind == "tool_call":
                    args = payload.get("arguments", {})
                    t_name = str(payload.get("name", ""))
                    self._enqueue("status", (ACCENT, f"Ejecutando: {t_name}"))
                    self._enqueue("console", ("tool", f"▸ {t_name}({args})"))
                    if t_name.startswith(("desktop_", "browser_", "whatsapp_")):
                        self._enqueue("pilot_step", (int(payload.get("step") or 1), t_name))
                elif kind == "tool_result":
                    ok = bool(payload.get("ok"))
                    self._enqueue(
                        "console",
                        ("ok" if ok else "err", f"{'✓' if ok else '✗'} {payload.get('name')}: {payload.get('preview', '')[:160]}"),
                    )

            try:
                reply = self.app.agent.run(text, on_event=on_event, attachments=att_list)
                dt = time.monotonic() - t0
                ts = datetime.now().strftime("%H:%M")
                self._enqueue(
                    "add_bubble",
                    ("bot", f"{self.assistant_name.upper()} · {self.app.config.llm.model} · {ts} ({dt:.1f}s)", reply),
                )
                if speak_live and reply and not self.app.agent.cancel_event.is_set():
                    if sent_buf["buf"].strip():
                        _flush_sentences(force_all=True)
                    elif tts_thread is not None and not sent_buf["sent_any"]:
                        # Caso vía rápida (<0.5s) sin tokens en streaming
                        tts_q.put(reply)
            except Exception as exc:
                self._enqueue("add_bubble", ("err", "ERROR", str(exc)))
                self._enqueue("console", ("err", f"Error: {exc}"))
            finally:
                if hasattr(self.app, "pilot_monitor") and self.app.pilot_monitor is not None:
                    self.app.pilot_monitor.end_desktop_run()
                self._enqueue("pilot_done", ("Cancelado" if self.app.agent.cancel_event.is_set() else "Listo", "halt" if self.app.agent.cancel_event.is_set() else "done"))
                if tts_thread is not None:
                    tts_q.put(None)
                self._enqueue("busy", False)
                self._enqueue("status", (GREEN, "Listo"))
                self._refresh_status_async()

        threading.Thread(target=worker, name="JarvisChatWorker", daemon=True).start()

    def _cancel_operation(self) -> None:
        self.app.cancel_current_operation()
        self._finalize_streaming_if_any()
        self._voice_active = False
        self._enqueue("busy", False)
        self._enqueue("voice_busy", False)
        self._enqueue("status", (ACCENT, "Cancelado"))
        self._log_console("■ Operación cancelada por el usuario.", "warn")

    def _toggle_silent_mode_ui(self) -> None:
        cur = bool(getattr(self.app.config.ui, "silent_mode", False))
        nxt = not cur
        self.app.config.ui.silent_mode = nxt
        if nxt:
            self._stop_tts()
            self.app._heartbeat.stop()
        save_config(self.app.config, self.config_path)
        self.silent_btn.config(
            bg=ACCENT_SOFT if nxt else BG_ELEVATED,
            fg=ACCENT_TEXT if nxt else FG_PRIMARY,
        )
        self._sync_header_dynamic_labels()
        self._log_console("🔇 Modo Silencio activado (solo texto)." if nxt else "🔔 Modo Audio reactivado.", "info")

    def _toggle_orb_ui(self) -> None:
        show = bool(self.orb_var.get())
        self.app.config.ui.show_orb = show
        save_config(self.app.config, self.config_path)
        if self._orb is not None:
            if show:
                self._orb.set_theme(self.app.config.theme)
                self._orb.show()
                self._log_console("Orbe flotante activado (siempre encima).", "ok")
            else:
                self._orb.hide()
                self._log_console("Orbe flotante ocultado.", "info")

    def _check_first_run_hardware_profile(self) -> None:
        if getattr(self.app.config.ui, "first_run_hw_checked", False):
            return
        self.app.config.ui.first_run_hw_checked = True
        save_config(self.app.config, self.config_path)

        def _detect() -> None:
            has_gpu = False
            gpu_name = ""
            try:
                out = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                    text=True,
                    timeout=3,
                    creationflags=0x08000000,
                ).strip()
                if out:
                    has_gpu = True
                    gpu_name = out.splitlines()[0].strip()
            except Exception:
                has_gpu = False

            def _prompt() -> None:
                if not self.root.winfo_exists():
                    return
                if has_gpu:
                    msg = f"Se detectó GPU NVIDIA ({gpu_name}).\n¿Aplicar automáticamente el perfil '🖥 Escritorio GPU'?"
                    prof = "desktop"
                else:
                    msg = "No se detectó GPU NVIDIA dedicada (modo portátil CPU).\n¿Aplicar automáticamente el perfil '💻 Portátil CPU'?"
                    prof = "laptop"
                if self._ask_rounded_confirm("Detección automática de hardware", msg, parent=self.root, yes_text="Sí, aplicar", no_text="Dejar actual"):
                    self._apply_hw_profile(prof)

            self.root.after(0, _prompt)

        threading.Thread(target=_detect, daemon=True).start()

    def _open_memory_manager_dialog(self) -> None:
        """Editor visual de Hechos/Enlaces (learned_facts.json) y Playbooks (learned_playbooks.json)."""
        import json

        win = _DarkModal(self.root, "Editor de Memoria Profunda y Playbooks", width=820, height=580)
        hdr_card = _RoundedCard(win, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2)
        hdr_card.pack(side=tk.TOP, fill=tk.X, padx=16, pady=(12, 0))
        hdr = hdr_card.body
        tk.Label(hdr, text="Memoria Profunda y Playbooks Aprendidos", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=14, pady=(8, 2))
        tk.Label(hdr, text="Edita, añade o elimina hechos, enlaces favoritos (Spotify, campus, web) y procedimientos de apps.", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w", padx=14, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 10))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "Cerrar", win.close_animated).pack(side=tk.RIGHT)

        nb_card = _RoundedCard(win, bg=BG_SIDEBAR, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True)
        nb_card.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)
        nb = ttk.Notebook(nb_card.body)
        nb.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        # Tab 1: Hechos y Enlaces
        t_facts = ttk.Frame(nb)
        nb.add(t_facts, text="Hechos y Enlaces")
        f_list_rc = _RoundedCard(t_facts, bg=BG_INPUT, parent_bg=BG_SIDEBAR, border_color=BORDER, radius=11, pad=2, expand_height=True)
        f_list_rc.pack(fill=tk.BOTH, expand=True, padx=10, pady=(8, 6))
        f_list = tk.Listbox(f_list_rc.body, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT, selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, highlightthickness=0, font=("Segoe UI", 9))
        f_list.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        f_form_rc = _RoundedCard(t_facts, bg=BG_SURFACE, parent_bg=BG_SIDEBAR, border_color=BORDER, radius=11, pad=2)
        f_form_rc.pack(fill=tk.X, padx=10, pady=(0, 8))
        f_form = f_form_rc.body
        f_cat_var = tk.StringVar(value="enlace")
        f_txt_var = tk.StringVar(value="")
        tk.Label(f_form, text="Categoría:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(8, 4), pady=6)
        self._make_entry(f_form, f_cat_var, font=("Consolas", 8)).pack(side=tk.LEFT, ipady=2, padx=(0, 8))
        self._make_entry(f_form, f_txt_var, font=("Segoe UI", 9)).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2, padx=(0, 6))

        f_box: dict[str, Any] = {"items": self.app.memory._load_json(self.app.memory.facts_file, [])}

        def _refresh_facts() -> None:
            f_list.delete(0, tk.END)
            for it in f_box["items"]:
                f_list.insert(tk.END, f"[{it.get('category','general')}]  {it.get('fact','')}")

        def _add_fact() -> None:
            txt = f_txt_var.get().strip()
            if not txt:
                return
            self.app.memory.remember_fact(f_cat_var.get().strip() or "general", txt)
            f_box["items"] = self.app.memory._load_json(self.app.memory.facts_file, [])
            f_txt_var.set("")
            _refresh_facts()
            st_lbl.config(text="✓ Guardado en learned_facts.json", fg=GREEN)

        def _del_fact() -> None:
            sel = f_list.curselection()
            if not sel or sel[0] >= len(f_box["items"]):
                return
            del f_box["items"][sel[0]]
            self.app.memory._save_json(self.app.memory.facts_file, f_box["items"])
            _refresh_facts()
            st_lbl.config(text="🗑 Hecho eliminado.", fg=GREEN)

        self._make_primary_btn(f_form, "＋ Guardar", _add_fact, padx=10, pady=3).pack(side=tk.LEFT, padx=(0, 4))
        self._make_btn(f_form, "🗑 Borrar", _del_fact, bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d", padx=9, pady=3).pack(side=tk.LEFT, padx=(0, 8))
        _refresh_facts()

        # Tab 2: Playbooks de Apps
        t_pb = ttk.Frame(nb)
        nb.add(t_pb, text="Playbooks de Apps")
        p_list_rc = _RoundedCard(t_pb, bg=BG_INPUT, parent_bg=BG_SIDEBAR, border_color=BORDER, radius=11, pad=2, expand_height=True)
        p_list_rc.pack(fill=tk.BOTH, expand=True, padx=10, pady=(8, 6))
        p_list = tk.Listbox(p_list_rc.body, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT, selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, highlightthickness=0, font=("Segoe UI", 9))
        p_list.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        p_form_rc = _RoundedCard(t_pb, bg=BG_SURFACE, parent_bg=BG_SIDEBAR, border_color=BORDER, radius=11, pad=2)
        p_form_rc.pack(fill=tk.X, padx=10, pady=(0, 8))
        p_form = p_form_rc.body
        p_app_var = tk.StringVar(value="")
        p_task_var = tk.StringVar(value="")
        p_steps_var = tk.StringVar(value="")
        self._make_entry(p_form, p_app_var, font=("Segoe UI", 8)).pack(side=tk.LEFT, ipady=2, padx=(6, 4), pady=6)
        self._make_entry(p_form, p_task_var, font=("Segoe UI", 8)).pack(side=tk.LEFT, ipady=2, padx=(0, 4))
        self._make_entry(p_form, p_steps_var, font=("Segoe UI", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2, padx=(0, 4))
        p_box: dict[str, Any] = {"items": self.app.memory._load_json(self.app.memory.playbooks_file, [])}

        def _refresh_pbs() -> None:
            p_list.delete(0, tk.END)
            for pb in p_box["items"]:
                p_list.insert(tk.END, f"[{pb.get('app','')}] {pb.get('task','')} → {pb.get('steps','')}")

        def _add_pb() -> None:
            if not p_app_var.get().strip() or not p_steps_var.get().strip():
                return
            self.app.memory.save_app_playbook(p_app_var.get().strip(), p_task_var.get().strip() or "general", p_steps_var.get().strip())
            p_box["items"] = self.app.memory._load_json(self.app.memory.playbooks_file, [])
            p_steps_var.set("")
            _refresh_pbs()
            st_lbl.config(text="✓ Playbook guardado en learned_playbooks.json", fg=GREEN)

        def _del_pb() -> None:
            sel = p_list.curselection()
            if not sel or sel[0] >= len(p_box["items"]):
                return
            del p_box["items"][sel[0]]
            self.app.memory._save_json(self.app.memory.playbooks_file, p_box["items"])
            _refresh_pbs()
            st_lbl.config(text="🗑 Playbook eliminado.", fg=GREEN)

        self._make_primary_btn(p_form, "＋", _add_pb, padx=9, pady=3).pack(side=tk.LEFT, padx=(0, 3))
        self._make_btn(p_form, "🗑", _del_pb, bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d", padx=9, pady=3).pack(side=tk.LEFT, padx=(0, 6))
        _refresh_pbs()

    def _open_command_history_dialog(self) -> None:
        """Historial exportable de comandos ejecutados con estado (éxito / error) para depuración."""
        win = _DarkModal(self.root, "Historial de Comandos Ejecutados y Errores", width=800, height=560)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="Historial de Comandos y Errores", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=16, pady=(10, 2))
        tk.Label(hdr, text="Revisa, copia o exporta el resultado de cada herramienta o rutina ejecutada.", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 10))

        only_err_var = tk.BooleanVar(value=False)
        top_bar = tk.Frame(win, bg=BG_CANVAS)
        top_bar.pack(fill=tk.X, padx=16, pady=(8, 4))
        c_wrap, box = self._make_scrollable_text(win, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 8), padx=10, pady=8)
        c_wrap.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 4))

        def _render() -> str:
            items = load_command_history(limit=250)
            if only_err_var.get():
                items = [it for it in items if not it.get("ok")]
            lines = []
            for it in items:
                mark = "✓ OK " if it.get("ok") else "✗ ERR"
                lines.append(f"[{it.get('ts','')}] {mark} | {it.get('tool','')} | Q: {it.get('query','')}\n    -> {it.get('output','')}")
            txt = "\n\n".join(lines) if lines else "(Sin registros aún)"
            box.config(state=tk.NORMAL)
            box.delete("1.0", tk.END)
            box.insert("1.0", txt)
            box.config(state=tk.DISABLED)
            return txt

        _ModernToggle(top_bar, "Solo errores (✗)", only_err_var, command=_render, bg=BG_CANVAS).pack(side=tk.LEFT)
        self._make_btn(top_bar, "↻ Refrescar", _render).pack(side=tk.RIGHT)

        def _copy_all() -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(_render())
            self._log_console("Historial de comandos copiado al portapapeles.", "ok")

        def _export() -> None:
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".txt", filetypes=[("Texto", "*.txt"), ("Markdown", "*.md")], initialfile="command_history.txt")
            if path:
                Path(path).write_text(_render(), encoding="utf-8")

        self._make_soft_btn(foot, "📋 Copiar todo", _copy_all).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(foot, "💾 Exportar...", _export).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(foot, "🗑 Limpiar", lambda: (clear_command_history(), _render()), bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d").pack(side=tk.LEFT)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)
        _render()

    def _apply_hw_profile(self, profile: str) -> None:
        cfg = self.app.config
        if profile == "low_end":
            cfg.llm.num_ctx = 2560
            cfg.llm.think = False
            cfg.llm.num_predict = 256
            cfg.llm.keep_alive = "10m"
            cfg.llm.max_agent_steps = 5
            cfg.voice.stt.model_size = "base"
            cfg.voice.stt.wake_model_size = "base"
            cfg.voice.stt.beam_size = 1
            # Si hay un modelo rápido instalado (qwen3:1.7b / llama3.2:1b), usarlo para texto/tools
            # y reservar qwen3-vl:4b SOLO para imágenes (evita cuelgues de 3–5 min en CPU)
            inst = {m.get("name", "") for m in self.app.llm.list_models()}
            for cand in ("qwen3:1.7b", "llama3.2:1b", "gemma3:1b", "gemma4:e2b"):
                if cand in inst:
                    cfg.llm.model = cand
                    cfg.engine.fast_model = cand
                    break
            for vcand in ("qwen3-vl:4b", "gemma4:e2b", "gemma4:e4b"):
                if vcand in inst:
                    cfg.engine.vision_model = vcand
                    cfg.engine.smart_routing = True
                    break
            label = f"Portátil Gama Baja ({cfg.llm.model}, num_ctx=2560, think=off, STT base/base, visión bajo demanda)"
        elif profile == "laptop":
            cfg.llm.num_ctx = 4096
            cfg.llm.think = False
            cfg.llm.num_predict = 384
            cfg.llm.keep_alive = "25m"
            cfg.llm.max_agent_steps = 6
            cfg.voice.stt.model_size = "small"
            cfg.voice.stt.wake_model_size = "base"
            cfg.voice.stt.beam_size = 2
            inst = {m.get("name", "") for m in self.app.llm.list_models()}
            if "qwen3:1.7b" in inst and "vl" in (cfg.llm.model or "").lower():
                cfg.engine.vision_model = cfg.llm.model
                cfg.llm.model = "qwen3:1.7b"
                cfg.engine.fast_model = "qwen3:1.7b"
                cfg.engine.smart_routing = True
            label = f"Portátil CPU ({cfg.llm.model}, num_ctx=4096, think=off, keep_alive=25m, STT small/base)"
        else:
            cfg.llm.num_ctx = 12288
            cfg.llm.think = False
            cfg.llm.num_predict = 1024
            cfg.llm.keep_alive = "90s"
            cfg.llm.max_agent_steps = 10
            cfg.voice.stt.model_size = "small"
            cfg.voice.stt.wake_model_size = "base"
            cfg.voice.stt.beam_size = 3
            label = "Escritorio GPU (num_ctx=12288, num_predict=1024, keep_alive=90s, STT small/base beam=3)"
        save_config(cfg, self.config_path)
        self.app.llm.config = cfg.llm
        self.ctx_var.set(str(cfg.llm.num_ctx))
        self.think_var.set(cfg.llm.think)
        self.predict_var.set(str(cfg.llm.num_predict))
        self.keep_alive_var.set(str(cfg.llm.keep_alive))
        self.steps_var.set(str(cfg.llm.max_agent_steps))
        if hasattr(self, "stt_model_var"):
            self.stt_model_var.set(cfg.voice.stt.model_size)
        if hasattr(self, "stt_wake_model_var"):
            self.stt_wake_model_var.set(cfg.voice.stt.wake_model_size)
        if self.app.stt is not None:
            self.app.stt.config = cfg.voice.stt
            self.app.stt.unload()
        self._log_console(f"✓ Perfil aplicado y guardado: {label}", "ok")

    def _save_hotkeys_settings(self) -> None:
        from jarvis.ui.hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, parse_hotkey

        inv = self.hk_invoke_var.get().strip().lower() or "ctrl+space"
        can = self.hk_cancel_var.get().strip().lower() or "ctrl+alt+c"
        pau = self.hk_pause_var.get().strip().lower() or "ctrl+alt+p"
        pan = self.hk_panel_var.get().strip().lower() or "ctrl+alt+j"
        combos = [("Invocar", inv), ("Cancelar", can), ("Pausar", pau), ("Panel", pan)]
        seen: dict[tuple[int, int], str] = {}
        for lbl, combo in combos:
            parsed = parse_hotkey(combo)
            if not parsed:
                self._log_console(f"✗ Atajo inválido para '{lbl}': '{combo}'.", "err")
                return
            mods, vk = parsed
            if not (mods & (MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_WIN)):
                self._log_console(f"✗ '{lbl}' ('{combo}') debe incluir un modificador (ctrl/alt/shift/win).", "err")
                return
            if parsed in seen:
                self._log_console(f"✗ Atajo duplicado entre '{seen[parsed]}' y '{lbl}': '{combo}'.", "err")
                return
            seen[parsed] = lbl
        self.app.config.ui.hotkey_invoke = inv
        self.app.config.ui.hotkey_cancel = can
        self.app.config.ui.hotkey_pause = pau
        self.app.config.ui.hotkey_panel = pan
        save_config(self.app.config, self.config_path)
        if self._hotkeys is not None:
            self._hotkeys.reload("", can, pau, pan)
        if getattr(self.app, "hotkeys", None) is not None:
            self.app.hotkeys.reload(inv, can, pau, pan)
        self._log_console(
            f"✓ Atajos globales guardados: Invocar='{inv}' | Cancelar='{can}' | Pausar/Reanudar='{pau}' | Panel='{pan}' (sincronizado con voz 24/7).",
            "ok",
        )

    def _auto_calibrate_hw(self) -> None:
        hw = detect_hardware_profile()
        cfg = self.app.config
        cfg.llm.num_ctx = hw.recommended_num_ctx
        cfg.llm.num_predict = hw.recommended_num_predict
        cfg.llm.keep_alive = hw.recommended_keep_alive
        cfg.llm.think = hw.recommended_think
        cfg.voice.stt.beam_size = hw.recommended_stt_beam
        save_config(cfg, self.config_path)
        self.app.llm.config = cfg.llm
        self.ctx_var.set(str(cfg.llm.num_ctx))
        self.predict_var.set(str(cfg.llm.num_predict))
        self.keep_alive_var.set(str(cfg.llm.keep_alive))
        self.think_var.set(cfg.llm.think)
        self._log_console(
            f"⚡ Auto-calibrado para {hw.label}: num_ctx={hw.recommended_num_ctx}, "
            f"think={hw.recommended_think}, keep_alive={hw.recommended_keep_alive}, "
            f"modelos sugeridos: {', '.join(hw.recommended_models[:3])}",
            "ok",
        )

    def _save_engine_settings(self) -> None:
        ec = self.app.config.engine
        ec.mode = self.engine_mode_var.get().strip() or "local"
        ec.openai_base_url = self.oai_url_var.get().strip()
        ec.openai_model = self.oai_model_var.get().strip()
        ec.openai_api_key_env = self.oai_key_env_var.get().strip() or "JARVIS_OPENAI_API_KEY"
        ec.fallback_to_local = bool(self.oai_fallback_var.get())
        ec.smart_routing = bool(self.smart_route_var.get())
        ec.fast_model = self.fast_model_var.get().strip()
        ec.heavy_model = self.heavy_model_var.get().strip()
        ec.vision_model = self.vision_model_var.get().strip()
        self.app.llm.engine_config = ec
        save_config(self.app.config, self.config_path)
        self._log_console(
            f"✓ Motor guardado: modo={ec.mode} | smart_router={ec.smart_routing} | fallback_local={ec.fallback_to_local}",
            "ok",
        )

    def _audit_selected_skill(self) -> None:
        item = self._get_selected_skill()
        if not item:
            return
        res = self.app.skills.scan_skill(item["id"])
        if not res.ok:
            messagebox.showerror("Error", str(res.output), parent=self.root)
            return
        rep = res.output if isinstance(res.output, dict) else {}
        findings = rep.get("findings") or []
        if not findings:
            msg = f"✓ Skill '{item['name']}' auditada localmente:\n\nRiesgo: BAJO (0 patrones peligrosos ni prompt injection detectados)."
        else:
            lines = [f"• [{f['severity'].upper()}] {f['reason']}" for f in findings]
            msg = f"⚠ Resultado de auditoría local en '{item['name']}' (Riesgo: {rep.get('risk_level','').upper()}):\n\n" + "\n".join(lines)
        self._ask_rounded_confirm("Auditoría de Seguridad Local (Skill)", msg, parent=self.root, yes_text="Entendido", no_text="Cerrar")

    def _open_knowledge_base_dialog(self) -> None:
        """Gestor 100% local de Base de Conocimiento (SQLite FTS5 + Embeddings Ollama opcionales)."""
        win = _DarkModal(self.root, "Base de Conocimiento Local (RAG 100% Privado)", width=820, height=580)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="📚 Base de Conocimiento Local (SQLite FTS5 + Embeddings Locales)", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Indexa tus PDFs, Word (.docx), Markdown, notas y carpetas de código en tu propio PC (data/knowledge.db). Cero nube, archivos .env/.key excluidos.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "🗑 Vaciar índice", lambda: _clear_kb(), bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d").pack(side=tk.LEFT, padx=(0, 8))
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        top_bar = tk.Frame(body, bg=BG_CANVAS)
        top_bar.pack(fill=tk.X, pady=(0, 6))
        self._make_primary_btn(top_bar, "＋ Indexar archivo(s)...", lambda: _pick_files(), padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        self._make_soft_btn(top_bar, "📁 Indexar carpeta...", lambda: _pick_folder(), padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 12))
        q_var = tk.StringVar()
        self._make_entry(top_bar, q_var, font=("Segoe UI", 9)).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6), ipady=3)
        self._make_btn(top_bar, "🔎 Probar búsqueda", lambda: _test_search(), padx=10, pady=4).pack(side=tk.RIGHT)

        rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        rc.pack(fill=tk.BOTH, expand=True)
        wrap, txt = self._make_scrollable_text(rc.body, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=10, pady=8)
        wrap.pack(fill=tk.BOTH, expand=True)

        kb = self.app.knowledge_base

        def _set_txt(content: str) -> None:
            txt.config(state=tk.NORMAL)
            txt.delete("1.0", tk.END)
            txt.insert("1.0", content)
            txt.config(state=tk.DISABLED)

        def _refresh_stats() -> None:
            s = kb.stats()
            lines = [
                f"Documentos indexados: {s['total_documents']}  |  Fragmentos (chunks): {s['total_chunks']}  |  FTS5: {'Activo' if s['fts5_enabled'] else 'Fallback'}",
                f"Modelo de embeddings local detectado: {s['embed_model']}",
                "-" * 74,
            ]
            for d in s["documents"]:
                lines.append(f"• [{d['doc_type'].upper()}] {d['title']} ({d['chunks']} fragmentos) — {d['source']}")
            if not s["documents"]:
                lines.append("(Aún no has indexado documentos. Pulsa '＋ Indexar archivo(s)' o '📁 Indexar carpeta'.)")
            _set_txt("\n".join(lines))
            st_lbl.config(text=f"{s['total_documents']} documento(s) · {s['total_chunks']} fragmentos locales", fg=GREEN)

        def _pick_files() -> None:
            paths = filedialog.askopenfilenames(title="Seleccionar documentos para indexar en local", parent=win)
            if not paths:
                return
            st_lbl.config(text="Indexando archivos en segundo plano...", fg=BLUE_INFO)
            def _w() -> None:
                ok_c, ch_c = 0, 0
                for p in paths:
                    ok, n_c, _ = kb.index_file(p)
                    if ok:
                        ok_c += 1
                        ch_c += n_c
                win.after(0, lambda: (_refresh_stats(), st_lbl.config(text=f"✓ Indexados {ok_c} archivo(s) ({ch_c} fragmentos).", fg=GREEN)))
            threading.Thread(target=_w, daemon=True).start()

        def _pick_folder() -> None:
            folder = filedialog.askdirectory(title="Seleccionar carpeta para indexar en local", parent=win)
            if not folder:
                return
            st_lbl.config(text=f"Indexando carpeta {folder}...", fg=BLUE_INFO)
            def _w() -> None:
                res = kb.index_path(folder, recursive=True)
                win.after(0, lambda: (_refresh_stats(), st_lbl.config(text=f"✓ Carpeta indexada: {res.get('files_indexed',0)} archivos ({res.get('chunks_indexed',0)} fragmentos).", fg=GREEN)))
            threading.Thread(target=_w, daemon=True).start()

        def _test_search() -> None:
            q = q_var.get().strip()
            if not q:
                _refresh_stats()
                return
            hits = kb.search(q, top_k=6)
            lines = [f"Resultados locales para: «{q}» ({len(hits)} fragmentos)", "=" * 74]
            for h in hits:
                lines.append(f"\n{h['citation']}  (score={h['score']}) — {h['source']}\n{h['content'][:450]}")
            if not hits:
                lines.append("\n(Sin coincidencias en los documentos indexados.)")
            _set_txt("\n".join(lines))

        def _clear_kb() -> None:
            if self._ask_rounded_confirm("Vaciar Base de Conocimiento", "¿Eliminar todos los fragmentos indexados en data/knowledge.db? (Tus archivos originales NO se tocan).", parent=win):
                kb.clear_all()
                _refresh_stats()

        _refresh_stats()

    def _open_recipes_dialog(self) -> None:
        """Biblioteca local de Recetas / Agentes preconfigurados (100% editables por el usuario)."""
        win = _DarkModal(self.root, "Recetas y Agentes Locales (1 Clic)", width=820, height=560)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="📋 Biblioteca de Recetas y Flujos Locales (Editables)", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Inspirado en los presets de OpenJarvis y OpenUltron: ejecuta con 1 clic o personaliza cada prompt a tu gusto.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        left_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        left_rc.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left = left_rc.body
        left.configure(width=250)
        left.pack_propagate(False)
        r_list = tk.Listbox(left, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT, selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, font=("Segoe UI", 9))
        r_list.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 6))
        lb = tk.Frame(left, bg=BG_SURFACE)
        lb.pack(fill=tk.X, padx=8, pady=(0, 8))

        right_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        right_rc.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        right = right_rc.body

        n_var = tk.StringVar()
        c_var = tk.StringVar()
        d_var = tk.StringVar()
        for lbl, v in (("NOMBRE", n_var), ("CATEGORÍA", c_var), ("DESCRIPCIÓN BREVE", d_var)):
            tk.Label(right, text=lbl, bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(8, 1))
            self._make_entry(right, v, font=("Segoe UI", 9)).pack(fill=tk.X, padx=12, ipady=2)

        tk.Label(right, text="PROMPT / INSTRUCCIÓN DE LA RECETA", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(8, 1))
        p_txt = tk.Text(right, height=6, bg=BG_INPUT, fg=FG_PRIMARY, insertbackground=ACCENT, relief=tk.FLAT, font=("Segoe UI", 9), padx=8, pady=6, highlightthickness=1, highlightbackground=BORDER, wrap=tk.WORD)
        p_txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))

        bot = tk.Frame(right, bg=BG_SURFACE)
        bot.pack(fill=tk.X, padx=12, pady=(0, 10))

        box: dict[str, Any] = {"recipes": load_recipes(), "idx": 0}

        def _ref(sel_i: Optional[int] = None) -> None:
            r_list.delete(0, tk.END)
            for r in box["recipes"]:
                r_list.insert(tk.END, f"{r.name}")
            if sel_i is not None and 0 <= sel_i < len(box["recipes"]):
                r_list.selection_set(sel_i)

        def _load(idx: Optional[int]) -> None:
            box["idx"] = idx
            p_txt.delete("1.0", tk.END)
            if idx is None or idx >= len(box["recipes"]):
                n_var.set("")
                c_var.set("Personalizada")
                d_var.set("")
                return
            r = box["recipes"][idx]
            n_var.set(r.name)
            c_var.set(r.category)
            d_var.set(r.description)
            p_txt.insert("1.0", r.prompt)

        def _save() -> None:
            nm = n_var.get().strip()
            pr = p_txt.get("1.0", tk.END).strip()
            if not nm or not pr:
                st_lbl.config(text="⚠ Nombre y prompt son obligatorios.", fg=ACCENT)
                return
            rid = re.sub(r"[^a-z0-9]+", "_", nm.lower()).strip("_") or "receta"
            rec = AgentRecipe(id=rid, name=nm, category=c_var.get().strip() or "General", description=d_var.get().strip(), prompt=pr)
            if box["idx"] is not None and 0 <= box["idx"] < len(box["recipes"]):
                box["recipes"][box["idx"]] = rec
                si = box["idx"]
            else:
                box["recipes"].append(rec)
                si = len(box["recipes"]) - 1
            save_recipes(box["recipes"])
            _ref(si)
            st_lbl.config(text=f"✓ Receta '{nm}' guardada.", fg=GREEN)

        def _del() -> None:
            idx = box["idx"]
            if idx is None or idx >= len(box["recipes"]):
                return
            del box["recipes"][idx]
            save_recipes(box["recipes"])
            _ref()
            _load(None)

        def _run_now() -> None:
            pr = p_txt.get("1.0", tk.END).strip()
            if not pr:
                return
            win.destroy()
            self.input_box.delete("1.0", tk.END)
            self.input_box.insert("1.0", pr)
            if not pr.endswith(":"):
                self._send_text_message()
            else:
                self.input_box.focus_set()

        r_list.bind("<<ListboxSelect>>", lambda _e: r_list.curselection() and _load(r_list.curselection()[0]))
        self._make_primary_btn(lb, "＋ Nueva receta", lambda: (r_list.selection_clear(0, tk.END), _load(None))).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(lb, "🗑 Eliminar", _del, bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d").pack(fill=tk.X)
        self._make_soft_btn(bot, "💾 Guardar cambios", _save, padx=10, pady=4).pack(side=tk.LEFT)
        self._make_primary_btn(bot, "▶ Ejecutar en el chat", _run_now, padx=14, pady=4).pack(side=tk.RIGHT)
        _ref(0 if box["recipes"] else None)
        _load(0 if box["recipes"] else None)

    def _open_benchmark_dialog(self) -> None:
        """Benchmark local de modelos (tok/s, TTFT, Wh, Tool Calling) y Minero de Rutinas desde trazas locales."""
        win = _DarkModal(self.root, "Benchmark Local (Inteligencia por Watt) y Minero de Rutinas", width=800, height=540)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="⚡ Benchmark Local de Modelos & Minero de Patrones", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Mide velocidad real (TTFT, tok/s, tok/Wh y precisión Tools) en tu propio PC y descubre comandos repetidos para crear Rutinas.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="Listo.", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        bar = tk.Frame(body, bg=BG_CANVAS)
        bar.pack(fill=tk.X, pady=(0, 6))
        self._make_primary_btn(bar, "▶ Evaluar modelo activo", lambda: _bench([self.app.config.llm.model]), padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        self._make_soft_btn(bar, "▶ Evaluar TODOS los instalados", lambda: _bench([m["name"] for m in self._installed_models if m.get("name")]), padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(bar, "⛏ Minar patrones → Sugerir Rutinas", lambda: _mine(), padx=10, pady=4).pack(side=tk.RIGHT)

        rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        rc.pack(fill=tk.BOTH, expand=True)
        wrap, txt = self._make_scrollable_text(rc.body, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=10, pady=8)
        wrap.pack(fill=tk.BOTH, expand=True)

        def _show(content: str) -> None:
            txt.config(state=tk.NORMAL)
            txt.delete("1.0", tk.END)
            txt.insert("1.0", content)
            txt.config(state=tk.DISABLED)

        def _bench(models: list[str]) -> None:
            if not models:
                _show("No hay modelos instalados en Ollama para evaluar.")
                return
            st_lbl.config(text=f"Evaluando {len(models)} modelo(s) localmente...", fg=BLUE_INFO)
            def _w() -> None:
                res = run_local_benchmark(
                    self.app.config.llm.base_url,
                    models,
                    progress_cb=lambda m: win.winfo_exists() and win.after(0, lambda: st_lbl.config(text=m)),
                )
                lines = [
                    f"{'MODELO':<24} {'TTFT (ms)':>10} {'TOK/S':>8} {'ENERGÍA (Wh)':>13} {'TOK/Wh':>9} {'TOOLS':>7}",
                    "=" * 78,
                ]
                for r in res:
                    if not r.get("ok"):
                        lines.append(f"{r['model']:<24} ERROR: {r.get('error')}")
                    else:
                        lines.append(
                            f"{r['model']:<24} {r['ttft_ms']:>10.1f} {r['tokens_per_sec']:>8.1f} "
                            f"{r['energy_wh']:>13.5f} {r['tokens_per_wh']:>9.1f} {'✓ OK' if r['tool_calling_ok'] else '✗ NO':>7}"
                        )
                if win.winfo_exists():
                    win.after(0, lambda: (_show("\n".join(lines)), st_lbl.config(text="✓ Benchmark local completado.", fg=GREEN)))
            threading.Thread(target=_w, daemon=True).start()

        def _mine() -> None:
            suggs = mine_routine_suggestions(min_occurrences=2)
            if not suggs:
                _show("Aún no hay suficientes comandos repetidos en tu historial local (data/command_history.jsonl) para sugerir rutinas automáticas.")
                return
            lines = ["PATRONES REPETIDOS DETECTADOS EN TU HISTORIAL LOCAL:", "=" * 72]
            for s in suggs:
                lines.append(f"• «{s['phrase']}» ({s['count']} veces via {s['tool']})  -->  Acción sugerida: {s['suggested_action']}")
            lines.append("\nPuedes convertirlos en Rutinas instantáneas (<0.5s) desde '⚡ Gestionar Rutinas por Voz'.")
            _show("\n".join(lines))
            st_lbl.config(text=f"{len(suggs)} sugerencia(s) encontradas localmente.", fg=GREEN)

        _show("Selecciona '▶ Evaluar modelo activo' o '⛏ Minar patrones' arriba.\nTodo se ejecuta 100% en tu PC sin enviar datos afuera.")

    def _open_privacy_sovereignty_dialog(self) -> None:
        """Centro de Soberanía del Usuario: Permisos por dominio, Privacidad 0% Telemetría y Conectores Locales."""
        win = _DarkModal(self.root, "Centro de Privacidad, Permisos y Conectores Locales", width=780, height=620)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="🔒 Soberanía Total del Usuario — 0% Telemetría Externa", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Tú decides exactamente qué puede hacer el asistente en tu PC. Ningún dato ni métrica se envía jamás a PostHog ni servidores nuestros.",
            bg=BG_SURFACE,
            fg=GREEN,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(
            foot,
            "🗑 Borrar trazas e historial local",
            lambda: (clear_traces(), clear_command_history(), self._refresh_telemetry_card(), st_lbl.config(text="✓ Trazas e historial locales eliminados.", fg=GREEN)),
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
        ).pack(side=tk.LEFT, padx=(0, 8))
        self._make_primary_btn(foot, "💾 Guardar todo", lambda: _save_all(), padx=14, pady=4).pack(side=tk.RIGHT, padx=(6, 0))
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        caps = self.app.config.capabilities
        ui_cfg = self.app.config.ui
        conn_cfg = self.app.config.connectors

        left_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=8, expand_height=True)
        left_rc.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        lf = left_rc.body
        tk.Label(lf, text="PERMISOS DE HERRAMIENTAS (ON / OFF)", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", pady=(0, 6))

        v_ps = tk.BooleanVar(value=caps.allow_powershell)
        v_fw = tk.BooleanVar(value=caps.allow_file_write)
        v_dp = tk.BooleanVar(value=caps.allow_desktop_pilot)
        v_br = tk.BooleanVar(value=caps.allow_browser)
        v_wb = tk.BooleanVar(value=caps.allow_web_access)
        v_wa = tk.BooleanVar(value=caps.allow_whatsapp)
        v_wc = tk.BooleanVar(value=caps.allow_webcam)
        v_cn = tk.BooleanVar(value=caps.allow_connectors)
        v_sf = tk.BooleanVar(value=caps.protect_sensitive_files)
        v_ph = tk.BooleanVar(value=ui_cfg.pilot_hud_enabled)
        v_ss = tk.BooleanVar(value=ui_cfg.remember_session_summaries)
        v_tr = tk.BooleanVar(value=self.app.config.telemetry.enabled)

        for label_t, var_t in (
            ("Permitir PowerShell (con guardia destructiva)", v_ps),
            ("Permitir crear / editar / borrar archivos", v_fw),
            ("Permitir Modo Piloto (clics y teclado en escritorio)", v_dp),
            ("Mostrar cápsula HUD Piloto + parada Esc×2 / ratón", v_ph),
            ("Permitir control de navegador Microsoft Edge", v_br),
            ("Permitir búsqueda web y lectura de URLs públicas", v_wb),
            ("Permitir control de WhatsApp Desktop", v_wa),
            ("Permitir visión privada local por cámara web", v_wc),
            ("Permitir conectores (Clima, RSS, Calendario .ics)", v_cn),
            ("Bloquear lectura/escritura de archivos .env / .key / .pem", v_sf),
            ("Guardar trazas locales de rendimiento (data/traces.jsonl)", v_tr),
            ("Recordar resúmenes cortos de sesiones previas (opt-in)", v_ss),
        ):
            _ModernToggle(lf, label_t, var_t, bg=BG_SURFACE, font=("Segoe UI", 8)).pack(anchor="w", pady=2)

        right_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=8, expand_height=True)
        right_rc.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        rf = right_rc.body
        tk.Label(rf, text="CONECTORES LOCALES Y PUENTE MÓVIL (OPCIONAL)", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", pady=(0, 6))

        city_var = tk.StringVar(value=conn_cfg.home_city)
        ics_var = tk.StringVar(value=conn_cfg.calendar_ics)
        tg_en_var = tk.BooleanVar(value=conn_cfg.telegram_enabled)
        tg_env_var = tk.StringVar(value=conn_cfg.telegram_bot_token_env)
        tg_ids_var = tk.StringVar(value=",".join(conn_cfg.telegram_allowed_chat_ids))

        for lbl_c, var_c in (
            ("Ciudad para Clima / Resumen Matutino (Open-Meteo, 0 keys):", city_var),
            ("Calendario .ics (ruta local o URL iCal privada):", ics_var),
            ("Variable de entorno del Bot Token de Telegram:", tg_env_var),
            ("Chat IDs autorizados en Telegram (separados por coma):", tg_ids_var),
        ):
            tk.Label(rf, text=lbl_c, bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w", pady=(4, 1))
            self._make_entry(rf, var_c, font=("Consolas", 8)).pack(fill=tk.X, ipady=2)

        self._make_btn(
            rf,
            "📁 Elegir archivo .ics local...",
            lambda: (lambda p: ics_var.set(p) if p else None)(filedialog.askopenfilename(filetypes=[("iCalendar", "*.ics"), ("Todos", "*.*")], parent=win)),
        ).pack(fill=tk.X, pady=(6, 10))

        _ModernToggle(rf, "Activar puente Telegram local (polling, 0 puertos abiertos)", tg_en_var, bg=BG_SURFACE, font=("Segoe UI", 8)).pack(anchor="w", pady=4)
        tk.Label(
            rf,
            text="Nota de privacidad: el token de Telegram se lee solo desde tu variable de entorno de Windows; nunca se escribe en config.yaml.",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7),
            justify=tk.LEFT,
            wraplength=310,
        ).pack(anchor="w", pady=(6, 0))

        def _save_all() -> None:
            caps.allow_powershell = bool(v_ps.get())
            caps.allow_file_write = bool(v_fw.get())
            caps.allow_desktop_pilot = bool(v_dp.get())
            caps.allow_browser = bool(v_br.get())
            caps.allow_web_access = bool(v_wb.get())
            caps.allow_whatsapp = bool(v_wa.get())
            caps.allow_webcam = bool(v_wc.get())
            caps.allow_connectors = bool(v_cn.get())
            caps.protect_sensitive_files = bool(v_sf.get())
            ui_cfg.pilot_hud_enabled = bool(v_ph.get())
            ui_cfg.remember_session_summaries = bool(v_ss.get())
            self.app.config.telemetry.enabled = bool(v_tr.get())

            if self._pilot_hud is not None:
                self._pilot_hud.enabled = ui_cfg.pilot_hud_enabled
            if hasattr(self.app, "pilot_monitor") and self.app.pilot_monitor is not None:
                self.app.pilot_monitor.enabled = ui_cfg.pilot_hud_enabled

            conn_cfg.home_city = city_var.get().strip() or "Bogotá"
            conn_cfg.calendar_ics = ics_var.get().strip()
            conn_cfg.telegram_enabled = bool(tg_en_var.get())
            conn_cfg.telegram_bot_token_env = tg_env_var.get().strip() or "JARVIS_TELEGRAM_BOT_TOKEN"
            conn_cfg.telegram_allowed_chat_ids = [x.strip() for x in tg_ids_var.get().split(",") if x.strip()]

            save_config(self.app.config, self.config_path)
            if conn_cfg.telegram_enabled:
                ok_tg, msg_tg = self.app.start_telegram_bridge()
                st_lbl.config(text=f"✓ Guardado | Telegram: {msg_tg}", fg=GREEN if ok_tg else ACCENT)
            else:
                self.app.stop_telegram_bridge()
                st_lbl.config(text="✓ Permisos, privacidad y conectores guardados localmente.", fg=GREEN)
            self._log_console("✓ Configuración de privacidad, permisos y conectores actualizada.", "ok")

    def _on_toggle_show_thinking(self) -> None:
        val = bool(self.show_think_var.get())
        self._show_thinking = val
        self.app.config.ui.chat_show_thinking = val
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

    def _schedule_save_speaker_id_settings(self) -> None:
        if self._speaker_save_job is not None:
            try:
                self.root.after_cancel(self._speaker_save_job)
            except Exception:
                pass
        self._speaker_save_job = self.root.after(220, self._save_speaker_id_settings)

    def _save_speaker_id_settings(self) -> None:
        self._speaker_save_job = None
        sp = self.app.config.voice.speaker_id
        sp.enabled = bool(self.speaker_id_var.get())
        sp.threshold = round(float(self.speaker_thr_var.get()), 2)
        save_config(self.app.config, self.config_path)
        self._log_console(f"Voice ID {'activado' if sp.enabled else 'desactivado'} (umbral {sp.threshold:.2f}) — guardado.", "info")

    def _refresh_voice_id_status_lbl(self) -> None:
        if not hasattr(self, "voice_id_status_lbl"):
            return
        vp = get_voiceprint_info()
        wt = get_wake_templates_info()
        eng_txt = "CAM++ Neural ✓" if vp.get("campplus_installed") else "MFCC (sin CAM++)"
        cal_val = vp.get("calibrated_threshold")
        cal_s = f" · cal {cal_val:.2f}" if isinstance(cal_val, (int, float)) and vp.get("enrolled") else ""
        vp_txt = f"Huella: {vp['samples']} muestra(s) ({vp['backend'].upper()}{cal_s})" if vp.get("enrolled") else "Huella: sin registrar"
        trained_counts = wt.get("trained_counts")
        trained = wt.get("trained_words") or []
        if isinstance(trained_counts, dict) and trained_counts:
            wt_items = ", ".join(f"'{k}'({v})" for k, v in list(trained_counts.items())[:3])
            if len(trained_counts) > 3:
                wt_items += f" +{len(trained_counts) - 3}"
            wt_txt = f"Wake DTW: {wt_items}"
        elif isinstance(trained, dict) and trained:
            wt_items = ", ".join(f"'{k}'({v})" for k, v in list(trained.items())[:3])
            wt_txt = f"Wake DTW: {wt_items}"
        elif isinstance(trained, list) and trained:
            wt_items = ", ".join(f"'{k}'" for k in trained[:3])
            if len(trained) > 3:
                wt_items += f" +{len(trained) - 3}"
            wt_txt = f"Wake DTW: {wt_items} ({wt.get('count', 0)} tomas)"
        elif wt.get("enrolled"):
            wt_txt = f"Wake DTW: {wt['count']}× '{wt['wake_word']}'"
        else:
            wt_txt = "Wake DTW: sin calibrar"
        self.voice_id_status_lbl.config(
            text=f"{vp_txt} · {wt_txt}\nMotor: {eng_txt}",
            fg=GREEN if (vp.get("enrolled") or wt.get("enrolled")) else FG_MUTED,
        )

    def _open_voice_id_wizard(self) -> None:
        """Asistente guiado para Voice ID (CAM++ Neural ONNX) + guion balanceado + calibración multi-Wake Word."""
        from tkinter import filedialog
        from jarvis.voice.audio import compute_rms

        win = _DarkModal(self.root, "Calibración Guiada de Voz (Voice ID CAM++ & Wake Word)", width=820, height=710)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="🎙 Calibración Guiada — Huella Vocal Neural (CAM++) + Tus Wake Words",
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(10, 2))
        tk.Label(
            hdr,
            text=(
                "Lee las frases del guion balanceado (mínimo 3 recomendadas) y pronuncia tus wake words 4 veces "
                "para crear tu huella vocal neural (512-dim) y plantillas acústicas DTW."
            ),
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            wraplength=770,
            justify=tk.LEFT,
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 10))
        self._make_btn(foot, "Cerrar", win.destroy, padx=12, pady=4).pack(side=tk.RIGHT)

        # Contenedor scrollable para adaptarse sin recortes a pantallas 1366×768 o escalado 150% DPI
        scroll_host = tk.Frame(win, bg=BG_CANVAS)
        scroll_host.pack(fill=tk.BOTH, expand=True, padx=12, pady=(6, 4))
        wiz_canvas = tk.Canvas(scroll_host, bg=BG_CANVAS, highlightthickness=0, bd=0)
        wiz_sb = ttk.Scrollbar(scroll_host, orient=tk.VERTICAL, command=wiz_canvas.yview, style="Dark.Vertical.TScrollbar")
        wiz_canvas.configure(yscrollcommand=wiz_sb.set)
        wiz_sb.pack(side=tk.RIGHT, fill=tk.Y)
        wiz_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        body = tk.Frame(wiz_canvas, bg=BG_CANVAS)
        body_win = wiz_canvas.create_window((0, 0), window=body, anchor="nw")

        def _sync_wiz_scroll(_ev=None) -> None:
            try:
                wiz_canvas.configure(scrollregion=wiz_canvas.bbox("all"))
            except Exception:
                pass

        def _sync_wiz_width(ev) -> None:
            try:
                wiz_canvas.itemconfigure(body_win, width=max(320, ev.width - 8))
            except Exception:
                pass

        body.bind("<Configure>", _sync_wiz_scroll)
        wiz_canvas.bind("<Configure>", _sync_wiz_width)

        def _on_wiz_wheel(ev) -> None:
            try:
                if wiz_canvas.winfo_exists():
                    wiz_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")
            except Exception:
                pass

        wiz_canvas.bind_all("<MouseWheel>", _on_wiz_wheel, add="+")
        win.bind("<Destroy>", lambda _e: wiz_canvas.unbind_all("<MouseWheel>") if _e.widget is win else None)

        # ---- 0. Motor Neural CAM++ ONNX (28 MB, 0 MB VRAM) ----
        m_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2)
        m_rc.pack(fill=tk.X, padx=4, pady=(2, 8))
        m_row = tk.Frame(m_rc.body, bg=BG_SURFACE)
        m_row.pack(fill=tk.X, padx=12, pady=8)
        camp_lbl = tk.Label(
            m_row,
            text=(
                "✓ Motor neural CAM++ ONNX instalado (512-dim, 0.68% EER, 0 MB VRAM)"
                if is_campplus_installed()
                else "⚠ Motor neural CAM++ ONNX no instalado (usando MFCC básico). Descárgalo (28 MB) para máxima precisión:"
            ),
            bg=BG_SURFACE,
            fg=GREEN if is_campplus_installed() else ACCENT_BRIGHT,
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        camp_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        def _dl_campplus() -> None:
            dl_camp_btn.config(state=tk.DISABLED, text="Descargando...")

            def _w() -> None:
                ok_d, msg_d = download_campplus_model(
                    progress_cb=lambda m, p: self._enqueue(
                        "call",
                        lambda txt=m: camp_lbl.config(text=txt, fg=ACCENT_TEXT) if win.winfo_exists() else None,
                    )
                )

                def _fin() -> None:
                    if not win.winfo_exists():
                        return
                    camp_lbl.config(
                        text="✓ Motor neural CAM++ ONNX instalado (512-dim, 0.68% EER, 0 MB VRAM)" if ok_d else msg_d,
                        fg=GREEN if ok_d else RED,
                    )
                    dl_camp_btn.config(
                        state=tk.DISABLED if ok_d else tk.NORMAL,
                        text="Instalado ✓" if ok_d else "Reintentar (28 MB)",
                    )
                    self._refresh_voice_id_status_lbl()

                self._enqueue("call", _fin)

            threading.Thread(target=_w, name="DownloadCAMPP", daemon=True).start()

        dl_camp_btn = self._make_soft_btn(
            m_row,
            "Instalado ✓" if is_campplus_installed() else "⬇ Descargar CAM++ (28 MB)",
            _dl_campplus,
            padx=10,
            pady=3,
        )
        if is_campplus_installed():
            dl_camp_btn.config(state=tk.DISABLED)
        dl_camp_btn.pack(side=tk.RIGHT)

        # Estado de la sesión guiada
        asst_name = (self.app.config.identity.name or "Jarvis").strip()
        scripts = [s.format(name=asst_name) for s in ENROLLMENT_SCRIPT_LINES]
        wake_candidates: list[str] = []
        seen_wk: set[str] = set()
        for cand in [asst_name] + list(getattr(self.app.config.voice.wake_word, "keywords", None) or []):
            c_clean = (cand or "").strip()
            if c_clean and c_clean.lower() not in seen_wk:
                seen_wk.add(c_clean.lower())
                wake_candidates.append(c_clean)
        if not wake_candidates:
            wake_candidates = [asst_name]

        wake_target_var = tk.StringVar(value=wake_candidates[0])
        state_wiz: dict[str, Any] = {
            "script_idx": 0,
            "script_clips": [None] * len(scripts),
            "wake_clips": [],
            "wake_transcripts": [],
            "recording": False,
        }

        def _rms_quality_label(rms: float) -> tuple[str, str]:
            if rms < 160.0:
                return f"RMS={rms:.0f} (Muy bajo ⚠ — acércate)", RED
            if rms > 12000.0:
                return f"RMS={rms:.0f} (Saturado ⚠ — aléjate un poco)", ACCENT_BRIGHT
            if rms < 320.0:
                return f"RMS={rms:.0f} (Suave · aceptable ✓)", ACCENT_TEXT
            return f"RMS={rms:.0f} (Nítido ✓)", GREEN

        # ---- 1. Paso 1: Guion balanceado (5 frases) ----
        s_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER_FOCUS, radius=11, pad=2)
        s_rc.pack(fill=tk.X, padx=4, pady=(0, 8))
        s_body = s_rc.body
        s_top = tk.Frame(s_body, bg=BG_SURFACE)
        s_top.pack(fill=tk.X, padx=12, pady=(8, 4))
        s_step_lbl = tk.Label(
            s_top,
            text=f"PASO 1 · LECTURA DE GUION FONÉTICO (1/{len(scripts)})",
            bg=BG_SURFACE,
            fg=ACCENT_BRIGHT,
            font=("Segoe UI", 8, "bold"),
        )
        s_step_lbl.pack(side=tk.LEFT)
        s_prog_lbl = tk.Label(s_top, text=f"0/{len(scripts)} grabadas", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8))
        s_prog_lbl.pack(side=tk.RIGHT)

        s_quote_lbl = tk.Label(
            s_body,
            text=f"«{scripts[0]}»",
            bg=BG_INPUT,
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            justify=tk.LEFT,
            wraplength=710,
            anchor="w",
            padx=12,
            pady=10,
        )
        s_quote_lbl.pack(fill=tk.X, padx=12, pady=(0, 6))

        s_ctrl = tk.Frame(s_body, bg=BG_SURFACE)
        s_ctrl.pack(fill=tk.X, padx=12, pady=(0, 8))
        s_status = tk.Label(
            s_ctrl,
            text="Pulsa 'Grabar frase' y lee con tu tono habitual (graba 3 a 5 frases a distancia normal de tu PC).",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
        )
        s_status.pack(side=tk.LEFT, fill=tk.X, expand=True)

        def _update_script_ui() -> None:
            if not win.winfo_exists():
                return
            idx = state_wiz["script_idx"]
            done_n = sum(1 for c in state_wiz["script_clips"] if c is not None)
            mark = " ✓" if state_wiz["script_clips"][idx] is not None else ""
            s_step_lbl.config(text=f"PASO 1 · LECTURA DE GUION FONÉTICO ({idx + 1}/{len(scripts)}{mark})")
            s_prog_lbl.config(text=f"{done_n}/{len(scripts)} grabadas", fg=GREEN if done_n >= 3 else FG_MUTED)
            s_quote_lbl.config(text=f"«{scripts[idx]}»")

        def _record_script_clip() -> None:
            if state_wiz["recording"]:
                return
            state_wiz["recording"] = True
            idx = state_wiz["script_idx"]
            rec_s_btn.config(state=tk.DISABLED, text="● Escuchando...")
            s_status.config(text=f"🎤 Leyendo frase {idx + 1}/{len(scripts)}... habla con claridad y pausa al terminar.", fg=BLUE_INFO)

            def _w() -> None:
                was_paused = self.app.state.is_paused
                if not was_paused:
                    self.app.state.pause()
                try:
                    sr = int(self.app.config.voice.sample_rate)
                    audio = record_command(
                        sample_rate=sr,
                        input_device=self.app.config.voice.input_device,
                        rms_threshold=max(100.0, float(self.app.config.voice.wake_word.min_rms_threshold) * 0.45),
                        silence_duration_sec=1.5,
                        max_duration_sec=12.0,
                        initial_wait_sec=6.0,
                        use_silero_vad=True,
                    )
                    dur = audio.size / float(sr) if audio.size else 0.0
                    rms = compute_rms(audio) if audio.size else 0.0

                    def _fin() -> None:
                        state_wiz["recording"] = False
                        if not win.winfo_exists():
                            return
                        rec_s_btn.config(state=tk.NORMAL, text="🎤 Grabar frase")
                        q_txt, q_col = _rms_quality_label(rms)
                        if dur < 1.2 or rms < 110.0:
                            s_status.config(text=f"⚠ Audio muy corto o bajo ({dur:.1f}s, {q_txt}). Repite.", fg=RED)
                            return
                        state_wiz["script_clips"][idx] = audio
                        s_status.config(text=f"✓ Frase {idx + 1} capturada ({dur:.1f}s, {q_txt}).", fg=q_col)
                        if idx + 1 < len(scripts):
                            state_wiz["script_idx"] = idx + 1
                        _update_script_ui()

                    self._enqueue("call", _fin)
                except Exception as exc:
                    self._enqueue(
                        "call",
                        lambda e=exc: (
                            state_wiz.__setitem__("recording", False),
                            rec_s_btn.config(state=tk.NORMAL, text="🎤 Grabar frase") if win.winfo_exists() else None,
                            s_status.config(text=f"Error grabando: {e}", fg=RED) if win.winfo_exists() else None,
                        ),
                    )
                finally:
                    if not was_paused:
                        self.app.state.resume()

            threading.Thread(target=_w, name="WizardScriptRec", daemon=True).start()

        self._make_btn(
            s_ctrl,
            "◀",
            lambda: (state_wiz.__setitem__("script_idx", max(0, state_wiz["script_idx"] - 1)), _update_script_ui()),
            padx=6,
            pady=3,
        ).pack(side=tk.RIGHT, padx=(3, 0))
        self._make_btn(
            s_ctrl,
            "▶",
            lambda: (state_wiz.__setitem__("script_idx", min(len(scripts) - 1, state_wiz["script_idx"] + 1)), _update_script_ui()),
            padx=6,
            pady=3,
        ).pack(side=tk.RIGHT, padx=(3, 0))
        rec_s_btn = self._make_primary_btn(s_ctrl, "🎤 Grabar frase", _record_script_clip, padx=10, pady=3)
        rec_s_btn.pack(side=tk.RIGHT, padx=(6, 0))

        # ---- 2. Paso 2: Calibración Multi-Wake-Word (4 repeticiones por palabra) ----
        w_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2)
        w_rc.pack(fill=tk.X, padx=4, pady=(0, 8))
        w_body = w_rc.body
        w_top = tk.Frame(w_body, bg=BG_SURFACE)
        w_top.pack(fill=tk.X, padx=12, pady=(8, 4))
        tk.Label(w_top, text="PASO 2 · CALIBRACIÓN DE WAKE WORD (DTW MULTI-PALABRA)", bg=BG_SURFACE, fg=ACCENT_BRIGHT, font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT)
        w_cnt_lbl = tk.Label(w_top, text="0/4 repeticiones", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8))
        w_cnt_lbl.pack(side=tk.RIGHT)

        w_sel_row = tk.Frame(w_body, bg=BG_SURFACE)
        w_sel_row.pack(fill=tk.X, padx=12, pady=(0, 4))
        tk.Label(w_sel_row, text="Palabra a calibrar:", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(0, 6))
        wake_combo = ttk.Combobox(w_sel_row, textvariable=wake_target_var, values=wake_candidates, width=22)
        wake_combo.pack(side=tk.LEFT, padx=(0, 10))
        w_trained_lbl = tk.Label(w_sel_row, text="", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        w_trained_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        def _refresh_trained_wake_lbl() -> None:
            if not win.winfo_exists():
                return
            wt_i = get_wake_templates_info()
            tc = wt_i.get("trained_counts")
            tw = wt_i.get("trained_words") or []
            if isinstance(tc, dict) and tc:
                w_trained_lbl.config(
                    text="Entrenadas: " + ", ".join(f"«{k}» ({v})" for k, v in tc.items()),
                    fg=GREEN,
                )
            elif isinstance(tw, list) and tw:
                w_trained_lbl.config(
                    text="Entrenadas: " + ", ".join(f"«{k}»" for k in tw),
                    fg=GREEN,
                )
            else:
                w_trained_lbl.config(text="Sin plantillas DTW guardadas aún", fg=FG_MUTED)

        _refresh_trained_wake_lbl()

        w_status = tk.Label(
            w_body,
            text=(
                f"Pronuncia «{wake_target_var.get()}» 4 veces con tu tono natural. "
                "Puedes repetir este paso para calibrar también tus otras wake words (ej. 'emerge', 'oye ultrón')."
            ),
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            wraplength=710,
            anchor="w",
        )
        w_status.pack(fill=tk.X, padx=12, pady=(0, 6))
        w_ctrl = tk.Frame(w_body, bg=BG_SURFACE)
        w_ctrl.pack(fill=tk.X, padx=12, pady=(0, 8))

        def _on_wake_word_selected(_ev=None) -> None:
            cur_w = wake_target_var.get().strip() or asst_name
            state_wiz["wake_clips"].clear()
            state_wiz["wake_transcripts"].clear()
            w_cnt_lbl.config(text="0/4 repeticiones", fg=FG_MUTED)
            rec_w_btn.config(text=f"🎤 Grabar «{cur_w}»")
            w_status.config(
                text=f"Listo para calibrar «{cur_w}»: pronúnciala 4 veces seguidas (pausa breve entre tomas).",
                fg=FG_SECONDARY,
            )

        wake_combo.bind("<<ComboboxSelected>>", _on_wake_word_selected)

        def _record_wake_clip() -> None:
            if state_wiz["recording"]:
                return
            cur_w = wake_target_var.get().strip() or asst_name
            state_wiz["recording"] = True
            n_cur = len(state_wiz["wake_clips"]) + 1
            rec_w_btn.config(state=tk.DISABLED, text=f"● Di «{cur_w}»...")
            w_status.config(text=f"🎤 Repetición {n_cur}/4: di «{cur_w}» ahora...", fg=BLUE_INFO)

            def _w() -> None:
                was_paused = self.app.state.is_paused
                if not was_paused:
                    self.app.state.pause()
                try:
                    sr = int(self.app.config.voice.sample_rate)
                    audio = record_command(
                        sample_rate=sr,
                        input_device=self.app.config.voice.input_device,
                        rms_threshold=max(100.0, float(self.app.config.voice.wake_word.min_rms_threshold) * 0.45),
                        silence_duration_sec=0.85,
                        max_duration_sec=3.5,
                        initial_wait_sec=5.0,
                        use_silero_vad=True,
                    )
                    dur = audio.size / float(sr) if audio.size else 0.0
                    rms = compute_rms(audio) if audio.size else 0.0
                    heard = ""
                    if dur >= 0.28 and rms >= 110.0 and self.app.stt is not None:
                        try:
                            heard = self.app.stt.transcribe_wake_pcm(audio, sample_rate=sr, hotwords="")
                        except Exception:
                            heard = ""

                    def _fin() -> None:
                        state_wiz["recording"] = False
                        if not win.winfo_exists():
                            return
                        rec_w_btn.config(state=tk.NORMAL, text=f"🎤 Grabar «{cur_w}»")
                        q_txt, _ = _rms_quality_label(rms)
                        if dur < 0.25 or rms < 110.0:
                            w_status.config(text=f"⚠ No se detectó voz clara ({dur:.2f}s, {q_txt}). Intenta de nuevo.", fg=RED)
                            return
                        state_wiz["wake_clips"].append(audio)
                        if heard:
                            state_wiz["wake_transcripts"].append(heard)
                        cnt = len(state_wiz["wake_clips"])
                        w_cnt_lbl.config(text=f"{cnt}/4 repeticiones", fg=GREEN if cnt >= 4 else ACCENT_TEXT)
                        w_status.config(
                            text=f"✓ Toma {cnt}/4 de «{cur_w}» ({dur:.2f}s, {q_txt}) · STT escuchó: «{heard or '(solo acústica)'}».",
                            fg=GREEN,
                        )

                    self._enqueue("call", _fin)
                except Exception as exc:
                    self._enqueue(
                        "call",
                        lambda e=exc: (
                            state_wiz.__setitem__("recording", False),
                            rec_w_btn.config(state=tk.NORMAL, text=f"🎤 Grabar «{cur_w}»") if win.winfo_exists() else None,
                            w_status.config(text=f"Error: {e}", fg=RED) if win.winfo_exists() else None,
                        ),
                    )
                finally:
                    if not was_paused:
                        self.app.state.resume()

            threading.Thread(target=_w, name="WizardWakeRec", daemon=True).start()

        rec_w_btn = self._make_primary_btn(w_ctrl, f"🎤 Grabar «{wake_target_var.get()}»", _record_wake_clip, padx=10, pady=3)
        rec_w_btn.pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            w_ctrl,
            "Reiniciar tomas",
            lambda: (
                state_wiz["wake_clips"].clear(),
                state_wiz["wake_transcripts"].clear(),
                w_cnt_lbl.config(text="0/4 repeticiones", fg=FG_MUTED),
                w_status.config(text="Tomas reiniciadas.", fg=FG_SECONDARY),
            ),
            padx=8,
            pady=3,
        ).pack(side=tk.LEFT)

        # ---- 3. Paso 3: Guardar, Probar en vivo o Importar WAV ----
        t_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2)
        t_rc.pack(fill=tk.X, padx=4, pady=(0, 4))
        t_body = t_rc.body
        tk.Label(t_body, text="PASO 3 · GUARDAR, AUTO-CALIBRAR Y PROBAR EN VIVO", bg=BG_SURFACE, fg=ACCENT_BRIGHT, font=("Segoe UI", 8, "bold")).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        res_lbl = tk.Label(
            t_body,
            text="Cuando tengas frases del Paso 1 y/o repeticiones del Paso 2, pulsa 'Guardar perfil calibrado' y luego 'Probar en vivo'.",
            bg=BG_INPUT,
            fg=FG_SECONDARY,
            font=("Consolas", 8),
            justify=tk.LEFT,
            wraplength=710,
            anchor="w",
            padx=10,
            pady=8,
        )
        res_lbl.pack(fill=tk.X, padx=12, pady=(0, 8))

        t_btns = tk.Frame(t_body, bg=BG_SURFACE)
        t_btns.pack(fill=tk.X, padx=12, pady=(0, 10))

        def _save_calibrated() -> None:
            sc = [c for c in state_wiz["script_clips"] if c is not None]
            wc = list(state_wiz["wake_clips"])
            cur_w = wake_target_var.get().strip() or asst_name
            if not sc and not wc:
                res_lbl.config(text="⚠ Graba primero al menos una frase del Paso 1 o repeticiones del Paso 2.", fg=RED)
                return
            sr = int(self.app.config.voice.sample_rate)
            msgs: list[str] = []
            ok_any = False
            if sc or (wc and not get_voiceprint_info().get("enrolled")):
                vp_res = enroll_guided_voiceprint(sc, wc, sample_rate=sr)
                msgs.append(vp_res.get("message", ""))
                if vp_res.get("ok"):
                    ok_any = True
                    cal_t = float(vp_res.get("calibrated_threshold", 0.44))
                    self.speaker_thr_var.set(cal_t)
                    self.speaker_id_var.set(True)
                    self._save_speaker_id_settings()
            if wc:
                wt_res = enroll_wake_templates(cur_w, wc, whisper_transcripts=state_wiz["wake_transcripts"], sample_rate=sr)
                msgs.append(wt_res.get("message", ""))
                if wt_res.get("ok"):
                    ok_any = True
                    self.app.config.voice.wake_word.use_acoustic_templates = True
                    if hasattr(self, "acoustic_tpl_var"):
                        self.acoustic_tpl_var.set(True)
                    save_config(self.app.config, self.config_path)
            res_lbl.config(text="\n".join(msgs), fg=GREEN if ok_any else ACCENT_BRIGHT)
            self._refresh_voice_id_status_lbl()
            _refresh_trained_wake_lbl()
            self._log_console(" | ".join(msgs), "ok")

        def _live_test() -> None:
            if state_wiz["recording"]:
                return
            cur_w = wake_target_var.get().strip() or asst_name
            state_wiz["recording"] = True
            test_btn.config(state=tk.DISABLED, text="● Escuchando prueba...")
            res_lbl.config(text=f"🎧 Di «{cur_w}» o una orden de prueba ahora (ej. 'abre WhatsApp')...", fg=BLUE_INFO)

            def _w() -> None:
                was_paused = self.app.state.is_paused
                if not was_paused:
                    self.app.state.pause()
                try:
                    sr = int(self.app.config.voice.sample_rate)
                    audio = record_command(
                        sample_rate=sr,
                        input_device=self.app.config.voice.input_device,
                        rms_threshold=max(100.0, float(self.app.config.voice.wake_word.min_rms_threshold) * 0.45),
                        silence_duration_sec=1.1,
                        max_duration_sec=5.5,
                        initial_wait_sec=5.0,
                        use_silero_vad=True,
                    )
                    dur = audio.size / float(sr) if audio.size else 0.0
                    rms = compute_rms(audio) if audio.size else 0.0
                    is_short = dur < 2.2
                    sp_cfg = self.app.config.voice.speaker_id
                    use_cal = bool(getattr(sp_cfg, "auto_threshold", True))
                    b_name, eff_thr = get_effective_voice_threshold_info(
                        threshold=float(sp_cfg.threshold),
                        short_utterance=is_short,
                        use_calibrated=use_cal,
                    )
                    ok_v, sim_v = verify_speaker(
                        audio,
                        sample_rate=sr,
                        threshold=float(sp_cfg.threshold),
                        short_utterance=is_short,
                        use_calibrated=use_cal,
                    )
                    allowed_w = list(getattr(self.app.config.voice.wake_word, "keywords", None) or [cur_w])
                    if cur_w not in allowed_w:
                        allowed_w.append(cur_w)
                    dtw_ok, dtw_dist, _ = match_wake_template(
                        audio, sample_rate=sr, expected_wake=cur_w, allowed_keywords=allowed_w
                    )
                    heard_wake = ""
                    heard_cmd = ""
                    if self.app.stt is not None and audio.size > int(sr * 0.25):
                        try:
                            heard_wake = self.app.stt.transcribe_wake_pcm(audio, sample_rate=sr, hotwords="")
                        except Exception:
                            heard_wake = ""
                        if dur >= 1.5:
                            try:
                                heard_cmd = self.app.stt.transcribe_pcm(audio, sample_rate=sr)
                            except Exception:
                                heard_cmd = ""

                    def _fin() -> None:
                        state_wiz["recording"] = False
                        if not win.winfo_exists():
                            return
                        test_btn.config(state=tk.NORMAL, text="🎧 Probar en vivo")
                        q_txt, _ = _rms_quality_label(rms)
                        lines_out = [
                            f"Audio: {dur:.2f}s · {q_txt}",
                            f"Voice ID [{b_name}]: {'✓ ERES TÚ' if ok_v else '✗ NO COINCIDE'} (sim={sim_v:.3f} vs umbral {eff_thr:.2f})",
                            f"Plantilla Wake DTW: {'✓ COINCIDE' if dtw_ok else '—'} (dist={dtw_dist:.3f})",
                            f"STT Wake ({self.app.stt.wake_model_label if self.app.stt else 'STT'}): «{heard_wake or '(vacío)'}»",
                        ]
                        if heard_cmd:
                            lines_out.append(f"STT Comando ({self.app.config.voice.stt.model_size}): «{heard_cmd}»")
                        res_lbl.config(text="\n".join(lines_out), fg=GREEN if (ok_v or dtw_ok) else ACCENT_BRIGHT)

                    self._enqueue("call", _fin)
                except Exception as exc:
                    self._enqueue(
                        "call",
                        lambda e=exc: (
                            state_wiz.__setitem__("recording", False),
                            test_btn.config(state=tk.NORMAL, text="🎧 Probar en vivo") if win.winfo_exists() else None,
                            res_lbl.config(text=f"Error en prueba: {e}", fg=RED) if win.winfo_exists() else None,
                        ),
                    )
                finally:
                    if not was_paused:
                        self.app.state.resume()

            threading.Thread(target=_w, name="WizardLiveTest", daemon=True).start()

        def _apply_wav_enrollment(wav_path: str | Path, replace: bool = False) -> None:
            ok_i, msg_i = enroll_from_wav(wav_path, replace=replace)
            res_lbl.config(text=msg_i, fg=GREEN if ok_i else RED)
            if ok_i:
                vp_new = get_voiceprint_info()
                cal_t = float(vp_new.get("calibrated_threshold", 0.44))
                self.speaker_thr_var.set(cal_t)
                self.speaker_id_var.set(True)
                self._save_speaker_id_settings()
                self._refresh_voice_id_status_lbl()
                self._log_console(msg_i, "ok")

        def _import_wav() -> None:
            p = filedialog.askopenfilename(
                parent=win,
                title="Seleccionar grabación WAV limpia de tu voz",
                filetypes=[("Audio WAV", "*.wav"), ("Todos", "*.*")],
            )
            if not p:
                return
            _apply_wav_enrollment(p, replace=False)

        self._make_primary_btn(t_btns, "✓ Guardar perfil calibrado", _save_calibrated, padx=10, pady=4).pack(side=tk.LEFT, padx=(0, 6))
        test_btn = self._make_soft_btn(t_btns, "🎧 Probar en vivo", _live_test, padx=10, pady=4)
        test_btn.pack(side=tk.LEFT, padx=(0, 6))
        mi_voz_path = PROJECT_ROOT / "models" / "voices_custom" / "mi_voz.wav"
        if mi_voz_path.exists():
            self._make_soft_btn(
                t_btns,
                "⚡ Usar mi_voz.wav",
                lambda p=mi_voz_path: _apply_wav_enrollment(p, replace=True),
                padx=8,
                pady=4,
            ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(t_btns, "📂 Importar WAV...", _import_wav, padx=8, pady=4).pack(side=tk.LEFT)
        self._make_btn(
            t_btns,
            "🗑 Borrar todo",
            lambda: (
                self._clear_voice_id(),
                _refresh_trained_wake_lbl(),
                res_lbl.config(text="Huella vocal y plantillas Wake Word borradas.", fg=FG_MUTED),
            ),
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=8,
            pady=4,
        ).pack(side=tk.RIGHT)

    def _enroll_voice_id_async(self) -> None:
        self._open_voice_id_wizard()

    def _clear_voice_id(self) -> None:
        clear_owner_voiceprint()
        clear_wake_templates()
        self.speaker_id_var.set(False)
        self._save_speaker_id_settings()
        self._refresh_voice_id_status_lbl()

    def _refresh_telemetry_card(self) -> None:
        if not hasattr(self, "telemetry_summary_lbl"):
            return
        t = get_telemetry_summary()
        txt = (
            f"Turnos: {t.get('turns', 0)} ({t.get('ok_rate_pct', 100)}% OK · {t.get('fast_path_pct', 0)}% vía rápida)\n"
            f"Latencia media: {t.get('avg_latency_ms', 0)} ms | Vel.: {t.get('avg_tokens_per_sec', 0)} tok/s\n"
            f"Tokens: {t.get('total_prompt_tokens', 0)} in / {t.get('total_completion_tokens', 0)} out\n"
            f"Energía: {t.get('total_energy_wh', 0):.4f} Wh ({t.get('power_source', 'est')})\n"
            f"Ahorro est. vs Cloud: ${t.get('total_saved_usd', 0):.4f} USD"
        )
        self.telemetry_summary_lbl.config(text=txt)

    def _toggle_api_server_ui(self) -> None:
        cfg = self.app.config.api_server
        try:
            cfg.port = max(1024, min(65535, int(self.api_port_var.get().strip())))
        except ValueError:
            cfg.port = 8765
            self.api_port_var.set("8765")
        want_on = bool(self.api_toggle_var.get())
        cfg.host = "127.0.0.1"
        cfg.enabled = want_on
        save_config(self.app.config, self.config_path)
        if want_on:
            ok, msg = self.app.start_api_server()
            self.api_status_lbl.config(text=f"ON :{cfg.port}" if ok else "Error", fg=GREEN if ok else RED)
            self._log_console(f"Servidor API local: {msg}", "ok" if ok else "err")
        else:
            self.app.stop_api_server()
            self.api_status_lbl.config(text="Inactivo", fg=FG_MUTED)
            self._log_console("Servidor API local detenido.", "info")

    def _open_doctor_dialog(self) -> None:
        """Modal interactivo de diagnóstico completo ('Doctor') para portátil CPU y escritorio RTX."""
        win = _DarkModal(self.root, "Diagnóstico del Sistema (Doctor)", width=760, height=560)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="🩺 Diagnóstico Integral del Sistema (Doctor)", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Verifica hardware (CPU vs RTX GPU), Ollama, voces, STT, puerto API local y postura de seguridad.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="Analizando...", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "↻ Re-analizar", lambda: _run(), padx=10).pack(side=tk.RIGHT, padx=(6, 0))
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)
        rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        rc.pack(fill=tk.BOTH, expand=True)
        wrap, txt = self._make_scrollable_text(rc.body, bg=BG_INPUT, fg=FG_PRIMARY, font=("Consolas", 9), padx=10, pady=8)
        wrap.pack(fill=tk.BOTH, expand=True)

        def _run() -> None:
            st_lbl.config(text="Ejecutando diagnóstico...")
            def _w() -> None:
                rep = run_doctor(self.app.config)
                out = rep.format_text()
                def _show() -> None:
                    if not win.winfo_exists():
                        return
                    txt.config(state=tk.NORMAL)
                    txt.delete("1.0", tk.END)
                    txt.insert("1.0", out)
                    txt.config(state=tk.DISABLED)
                    st_lbl.config(
                        text=f"{rep.ok_count} OK · {rep.warn_count} advertencias · {rep.fail_count} fallos",
                        fg=GREEN if rep.fail_count == 0 else RED,
                    )
                try:
                    if win.winfo_exists():
                        win.after(0, _show)
                except (tk.TclError, RuntimeError):
                    pass
            threading.Thread(target=_w, daemon=True).start()

        _run()

    def _open_scheduler_dialog(self) -> None:
        """Gestor de tareas programadas (Cron) en segundo plano (`data/schedules.json`)."""
        win = _DarkModal(self.root, "Programador de Tareas (Cron 24/7)", width=800, height=540)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(hdr, text="⏰ Programador de Automatizaciones 24/7", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(10, 2)
        )
        tk.Label(
            hdr,
            text="Disparadores: 'daily:08:30' (hora diaria) o 'interval:60m' (cada N minutos). Acciones: 'routine:id', 'prompt:texto', 'release_vram', 'health_check'.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        close_btn = self._make_btn(foot, "Cerrar", win.destroy)
        close_btn.pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        left_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        left_rc.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left = left_rc.body
        left.configure(width=250)
        left.pack_propagate(False)
        s_list = tk.Listbox(left, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT, selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, font=("Segoe UI", 9))
        s_list.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 6))
        lb = tk.Frame(left, bg=BG_SURFACE)
        lb.pack(fill=tk.X, padx=8, pady=(0, 8))

        right_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        right_rc.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        right = right_rc.body

        n_var = tk.StringVar()
        t_var = tk.StringVar()
        a_var = tk.StringVar()
        d_var = tk.StringVar()
        en_var = tk.BooleanVar(value=True)
        for lbl, v in (
            ("NOMBRE", n_var),
            ("DISPARADOR (daily:HH:MM o interval:Nm)", t_var),
            ("ACCIÓN (routine:id | prompt:... | release_vram | health_check)", a_var),
            ("DÍAS (mon,tue,wed,thu,fri,sat,sun)", d_var),
        ):
            tk.Label(right, text=lbl, bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(8, 1))
            self._make_entry(right, v, font=("Consolas", 9)).pack(fill=tk.X, padx=12, ipady=3)
        bot = tk.Frame(right, bg=BG_SURFACE)
        bot.pack(fill=tk.X, padx=12, pady=12)
        _ModernToggle(bot, "Tarea activa", en_var, bg=BG_SURFACE).pack(side=tk.LEFT)

        box: dict[str, Any] = {"tasks": load_schedules(), "idx": None}

        def _ref(sel_i: Optional[int] = None) -> None:
            s_list.delete(0, tk.END)
            for t in box["tasks"]:
                s_list.insert(tk.END, f"{'● ' if t.enabled else '○ '}{t.name} ({t.trigger})")
            if sel_i is not None and 0 <= sel_i < len(box["tasks"]):
                s_list.selection_set(sel_i)

        def _load(idx: Optional[int]) -> None:
            box["idx"] = idx
            if idx is None or idx >= len(box["tasks"]):
                n_var.set("")
                t_var.set("daily:08:30")
                a_var.set("health_check")
                d_var.set("mon,tue,wed,thu,fri,sat,sun")
                en_var.set(True)
                return
            t = box["tasks"][idx]
            n_var.set(t.name)
            t_var.set(t.trigger)
            a_var.set(t.action)
            d_var.set(",".join(t.days))
            en_var.set(t.enabled)

        def _save() -> None:
            name = n_var.get().strip()
            if not name:
                st_lbl.config(text="⚠ Escribe un nombre.", fg=ACCENT)
                return
            tid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "tarea"
            days = [x.strip().lower()[:3] for x in d_var.get().split(",") if x.strip()] or ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
            task = ScheduledTask(id=tid, name=name, trigger=t_var.get().strip() or "daily:09:00", action=a_var.get().strip() or "health_check", days=days, enabled=bool(en_var.get()))
            if box["idx"] is not None and 0 <= box["idx"] < len(box["tasks"]):
                task.last_run_iso = box["tasks"][box["idx"]].last_run_iso
                box["tasks"][box["idx"]] = task
                sel_i = box["idx"]
            else:
                box["tasks"].append(task)
                sel_i = len(box["tasks"]) - 1
            save_schedules(box["tasks"])
            _ref(sel_i)
            st_lbl.config(text=f"✓ Tarea '{name}' guardada.", fg=GREEN)

        def _del() -> None:
            idx = box["idx"]
            if idx is None or idx >= len(box["tasks"]):
                return
            nm = box["tasks"][idx].name
            del box["tasks"][idx]
            save_schedules(box["tasks"])
            _ref()
            _load(None)
            st_lbl.config(text=f"🗑 Tarea '{nm}' eliminada.", fg=GREEN)

        s_list.bind("<<ListboxSelect>>", lambda _e: s_list.curselection() and _load(s_list.curselection()[0]))
        self._make_primary_btn(lb, "＋ Nueva", lambda: (s_list.selection_clear(0, tk.END), _load(None))).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(lb, "🗑 Eliminar", _del, bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d").pack(fill=tk.X)
        self._make_primary_btn(bot, "💾 Guardar tarea", _save, padx=12, pady=4).pack(side=tk.RIGHT)
        _ref(0 if box["tasks"] else None)
        _load(0 if box["tasks"] else None)

    def _open_routines_manager_dialog(self) -> None:
        """Gestor completo de rutinas por voz multi-frase (crear, editar, activar/desactivar, eliminar)."""
        win = _DarkModal(self.root, "Gestor de Rutinas por Voz (Multi-frase)", width=820, height=580)
        hdr_card = _RoundedCard(win, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2)
        hdr_card.pack(side=tk.TOP, fill=tk.X, padx=16, pady=(12, 0))
        hdr = hdr_card.body
        tk.Label(hdr, text="Rutinas Rápidas por Voz (Varias frases → Múltiples acciones)", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2)
        )
        tk.Label(
            hdr,
            text="Cada rutina puede activarse con VARIAS frases (una por línea) y ejecutar acciones al instante (<0.5 s) sin esperar al modelo.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "Cerrar", win.close_animated).pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=6)

        left_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True)
        left_rc.configure(width=238)
        left_rc.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left_rc.pack_propagate(False)
        left = left_rc.body
        tk.Label(left, text="MIS RUTINAS", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=10, pady=(8, 3))
        r_list = tk.Listbox(left, bg=BG_INPUT, fg=FG_PRIMARY, selectbackground=ACCENT_SOFT, selectforeground=ACCENT_TEXT, relief=tk.FLAT, bd=0, font=("Segoe UI", 9))
        r_list.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))
        l_acts = tk.Frame(left, bg=BG_SURFACE)
        l_acts.pack(fill=tk.X, padx=8, pady=(0, 8))

        right_rc = _RoundedCard(body, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2, expand_height=True)
        right_rc.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        right = right_rc.body

        tk.Label(right, text="NOMBRE DE LA RUTINA", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(8, 1))
        name_var = tk.StringVar()
        self._make_entry(right, name_var, font=("Segoe UI", 9)).pack(fill=tk.X, padx=12, ipady=2, pady=(0, 5))

        tk.Label(right, text="FRASES DE ACTIVACIÓN (UNA POR LÍNEA — PUEDES PONER TODAS LAS QUE QUIERAS)", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(0, 1))
        phrases_txt = tk.Text(right, height=4, bg=BG_INPUT, fg=FG_PRIMARY, insertbackground=ACCENT, relief=tk.FLAT, font=("Segoe UI", 9), padx=8, pady=4, highlightthickness=1, highlightbackground=BORDER)
        phrases_txt.pack(fill=tk.X, padx=12, pady=(0, 5))

        tk.Label(
            right,
            text="ACCIONES (release_vram | open_app:X | open_url:... | wait:1.5 | hotkey:ctrl+t | type:texto | powershell:...)",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(0, 1))
        macro_bar = tk.Frame(right, bg=BG_SURFACE)
        macro_bar.pack(fill=tk.X, padx=12, pady=(0, 3))
        actions_txt = tk.Text(right, height=5, bg=BG_INPUT, fg=FG_PRIMARY, insertbackground=ACCENT, relief=tk.FLAT, font=("Consolas", 8), padx=8, pady=4, highlightthickness=1, highlightbackground=BORDER)
        actions_txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 5))

        def _append_macro_step(line: str) -> None:
            cur = actions_txt.get("1.0", tk.END).strip()
            if cur:
                actions_txt.insert(tk.END, "\n" + line)
            else:
                actions_txt.insert("1.0", line)

        for lbl_m, step_m in (
            ("＋ App", "open_app:SolidWorks"),
            ("＋ URL", "open_url:https://open.spotify.com/"),
            ("＋ Espera", "wait:1.5"),
            ("＋ Atajo", "hotkey:ctrl+alt+t"),
            ("＋ Texto", "type:Hola"),
            ("＋ VRAM 0", "release_vram"),
        ):
            self._make_btn(macro_bar, lbl_m, lambda s=step_m: _append_macro_step(s), padx=6, pady=2).pack(side=tk.LEFT, padx=(0, 3))
        self._make_soft_btn(macro_bar, "⏰ Programar", self._open_scheduler_dialog, padx=6, pady=2).pack(side=tk.RIGHT)

        tk.Label(right, text="RESPUESTA AL EJECUTAR", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(0, 1))
        reply_var = tk.StringVar()
        self._make_entry(right, reply_var, font=("Segoe UI", 9)).pack(fill=tk.X, padx=12, ipady=2, pady=(0, 6))

        enabled_var = tk.BooleanVar(value=True)
        r_bot = tk.Frame(right, bg=BG_SURFACE)
        r_bot.pack(fill=tk.X, padx=12, pady=(0, 10))
        _ModernToggle(r_bot, "Rutina activa", enabled_var, bg=BG_SURFACE).pack(side=tk.LEFT)

        sbox: dict[str, Any] = {"routines": load_routines(), "idx": None}

        def _refresh_r_list(sel_i: Optional[int] = None) -> None:
            r_list.delete(0, tk.END)
            for rt in sbox["routines"]:
                dot = "● " if rt.enabled else "○ "
                r_list.insert(tk.END, f"{dot}{rt.name} ({len(rt.phrases)} frases)")
            if sel_i is not None and 0 <= sel_i < len(sbox["routines"]):
                r_list.selection_clear(0, tk.END)
                r_list.selection_set(sel_i)

        def _load_editor(idx: Optional[int]) -> None:
            sbox["idx"] = idx
            phrases_txt.delete("1.0", tk.END)
            actions_txt.delete("1.0", tk.END)
            if idx is None or idx >= len(sbox["routines"]):
                name_var.set("")
                reply_var.set("Listo, rutina ejecutada.")
                enabled_var.set(True)
                phrases_txt.insert("1.0", "activa modo estudio\nvoy a estudiar\nempecemos a trabajar")
                actions_txt.insert("1.0", "open_app:SolidWorks\nopen_url:https://open.spotify.com/...")
                return
            rt = sbox["routines"][idx]
            name_var.set(rt.name)
            reply_var.set(rt.reply)
            enabled_var.set(rt.enabled)
            phrases_txt.insert("1.0", "\n".join(rt.phrases))
            act_lines = [f"{a['kind']}:{a['target']}" if a.get("target") else a["kind"] for a in rt.actions]
            actions_txt.insert("1.0", "\n".join(act_lines))

        def _on_sel(_e: Any = None) -> None:
            sel = r_list.curselection()
            if sel:
                _load_editor(sel[0])

        r_list.bind("<<ListboxSelect>>", _on_sel)

        def _save_routine() -> None:
            name = name_var.get().strip()
            if not name:
                st_lbl.config(text="⚠ Escribe un nombre para la rutina.", fg=ACCENT)
                return
            phrases = [ln.strip() for ln in phrases_txt.get("1.0", tk.END).splitlines() if ln.strip()]
            if not phrases:
                st_lbl.config(text="⚠ Agrega al menos una frase de activación.", fg=ACCENT)
                return
            actions: list[dict[str, str]] = []
            for ln in actions_txt.get("1.0", tk.END).splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    actions.append({"kind": k.strip(), "target": v.strip()})
                else:
                    actions.append({"kind": ln.strip(), "target": ""})
            rid = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "rutina"
            rt = VoiceRoutine(id=rid, name=name, phrases=phrases, actions=actions, reply=reply_var.get().strip() or f"{name} listo.", enabled=bool(enabled_var.get()))
            if sbox["idx"] is not None and 0 <= sbox["idx"] < len(sbox["routines"]):
                sbox["routines"][sbox["idx"]] = rt
                sel_i = sbox["idx"]
            else:
                sbox["routines"].append(rt)
                sel_i = len(sbox["routines"]) - 1
            save_routines(sbox["routines"])
            _refresh_r_list(sel_i)
            st_lbl.config(text=f"✓ Rutina '{name}' guardada ({len(phrases)} frases, {len(actions)} acciones).", fg=GREEN)
            self._log_console(f"Rutina guardada: {name} ({len(phrases)} frases)", "ok")

        def _del_routine() -> None:
            idx = sbox["idx"]
            if idx is None or idx >= len(sbox["routines"]):
                return
            rt = sbox["routines"][idx]
            del sbox["routines"][idx]
            save_routines(sbox["routines"])
            _refresh_r_list()
            _load_editor(None)
            st_lbl.config(text=f"🗑 Rutina '{rt.name}' eliminada.", fg=GREEN)

        self._make_primary_btn(l_acts, "＋ Nueva rutina", lambda: (r_list.selection_clear(0, tk.END), _load_editor(None))).pack(fill=tk.X, pady=(0, 3))
        self._make_btn(l_acts, "🗑 Eliminar", _del_routine, bg=RED_SOFT, fg="#fda4af", hover_bg=RED_HOVER, border_color="#5b1f2d").pack(fill=tk.X)
        self._make_primary_btn(r_bot, "💾 Guardar rutina", _save_routine, padx=14, pady=4).pack(side=tk.RIGHT)

        _refresh_r_list(0 if sbox["routines"] else None)
        _load_editor(0 if sbox["routines"] else None)

    def _dictate_once_async(self) -> None:
        if self._is_busy:
            return
        self._enqueue("busy", True)
        self._enqueue("status", (BLUE_INFO, "Escuchando micrófono..."))
        self._log_console("Escuchando micrófono...", "info")

        def worker() -> None:
            try:
                if self.app.stt is None:
                    from jarvis.voice.stt import LocalSTT

                    self.app.stt = LocalSTT(
                        config=self.app.config.voice.stt,
                        language=self.app.config.voice.language,
                        download_root=self.app.config.resolve_path("models/whisper"),
                    )
                    self.app.stt.load()
                audio = record_command(
                    sample_rate=self.app.config.voice.sample_rate,
                    input_device=self.app.config.voice.input_device,
                    rms_threshold=float(self.app.config.voice.wake_word.min_rms_threshold),
                    silence_duration_sec=float(self.app.config.voice.wake_word.silence_duration_sec),
                    max_duration_sec=float(self.app.config.voice.wake_word.max_command_sec),
                    initial_wait_sec=6.0,
                )
                if audio.size == 0:
                    self._enqueue("console", ("warn", "No se detectó voz."))
                    return
                self._enqueue("status", (VIOLET, "Transcribiendo..."))
                text = self.app.stt.transcribe_pcm(audio, sample_rate=self.app.config.voice.sample_rate)
                if text and len(text.strip()) >= 2:
                    self._enqueue("busy", False)
                    self._enqueue("set_input", text.strip())
                    return
                self._enqueue("console", ("warn", "No se pudo transcribir un comando claro."))
            except Exception as exc:
                self._enqueue("console", ("err", f"Error de micrófono/STT: {exc}"))
            finally:
                self._enqueue("busy", False)
                self._enqueue("status", (GREEN, "Listo"))

        threading.Thread(target=worker, name="JarvisChatDictate", daemon=True).start()

    def _ensure_tts(self):
        if self.app.tts is None:
            from jarvis.voice.tts import LocalTTS

            cfg = self.app.config
            self.app.tts = LocalTTS(
                config=cfg.voice.tts,
                model_path=cfg.resolve_path(cfg.voice.tts.voice_model),
                config_path=cfg.resolve_path(cfg.voice.tts.voice_config),
                output_device=cfg.voice.output_device,
                kokoro_model_path=cfg.resolve_path(cfg.voice.tts.kokoro_model),
                kokoro_voices_path=cfg.resolve_path(cfg.voice.tts.kokoro_voices),
            )
        return self.app.tts

    def _stop_tts(self) -> None:
        if self.app.tts is not None:
            self.app.tts.stop()
            self._log_console("Lectura de voz detenida.", "info")

    def _speak_text_worker(self, text: str) -> None:
        try:
            tts = self._ensure_tts()
            tts.config = self.app.config.voice.tts
            tts.output_device = self.app.config.voice.output_device
            tts.speak(text)
            fb_reason = getattr(tts, "last_fallback_reason", None)
            if fb_reason:
                self._enqueue("console", ("warn", fb_reason))
        except Exception as exc:
            self._enqueue("console", ("warn", f"TTS no disponible: {exc}"))

    def _copy_last_reply(self) -> None:
        for msg in reversed(self.app.agent.history):
            if msg.get("role") == "assistant":
                self.root.clipboard_clear()
                self.root.clipboard_append(msg.get("content", ""))
                self._log_console("Última respuesta copiada al portapapeles.", "ok")
                return

    def _export_chat(self) -> None:
        if not self._chat_messages:
            return
        lines = [f"### {m['header']}\n{m['text']}" for m in self._chat_messages if m.get("role") in ("user", "bot")]
        content = "\n\n".join(lines).strip()
        if not content:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("Texto", "*.txt")],
            initialfile=f"{self.assistant_name.lower()}_chat_{datetime.now().strftime('%Y%m%d_%H%M')}.md",
        )
        if path:
            Path(path).write_text(content, encoding="utf-8")
            self._log_console(f"Conversación exportada: {path}", "ok")

    def _clear_chat(self) -> None:
        self.app.agent.reset_memory()
        self._chat_messages.clear()
        self._rerender_all_bubbles()
        self._log_console("Conversación y memoria de corto plazo reiniciadas.", "info")

    def _apply_chat_layout_tags(self, layout: Optional[str] = None) -> None:
        """Re-renderiza todas las burbujas con la alineación elegida por el usuario sin perder el historial."""
        if hasattr(self, "chat_canvas"):
            self._rerender_all_bubbles()

    def _on_chat_layout_changed(self, _event: Any = None) -> None:
        val = self.chat_layout_var.get()
        if "Tú derecha" in val:
            mode = "user_right"
        elif "IA derecha" in val:
            mode = "ai_right"
        else:
            mode = "stacked"
        self.app.config.ui.chat_layout = mode
        self._apply_chat_layout_tags(mode)
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass
        self._log_console(f"Estilo de conversación actualizado: {val}", "ok")

    def _force_win32_redraw(self, widget: Optional[tk.Misc] = None) -> None:
        """Fuerza a Windows DWM/GDI a invalidar, borrar fondo y repintar hijos con argtypes x64 seguros (cero estelas al arrastrar)."""
        try:
            import ctypes
            from ctypes import wintypes

            target = widget or self.root
            if not target.winfo_exists() or not target.winfo_ismapped():
                return
            target.update_idletasks()
            hwnd = int(target.winfo_id())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            if not getattr(user32.RedrawWindow, "_argtypes_set", False):
                user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
                user32.RedrawWindow.restype = wintypes.BOOL
                user32.RedrawWindow._argtypes_set = True  # type: ignore[attr-defined]
            # RDW_INVALIDATE (0x1) | RDW_ERASE (0x4) | RDW_ALLCHILDREN (0x80) | RDW_UPDATENOW (0x100) | RDW_FRAME (0x400)
            user32.RedrawWindow(hwnd, None, None, 0x0585)
        except Exception:
            pass

    def _get_virtual_screen_bounds(self) -> tuple[int, int, int, int]:
        """Devuelve (vx, vy, vw, vh) del escritorio virtual (soporta múltiples monitores en Windows)."""
        sw = max(800, self.root.winfo_screenwidth())
        sh = max(600, self.root.winfo_screenheight())
        if sys.platform == "win32":
            try:
                import ctypes

                u32 = ctypes.windll.user32
                vx = int(u32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
                vy = int(u32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
                vw = int(u32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
                vh = int(u32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
                if vw >= 640 and vh >= 480:
                    return vx, vy, vw, vh
            except Exception:
                pass
        return 0, 0, sw, sh

    def _restore_window_geometry(self) -> None:
        """Restaura tamaño, posición (ej. media pantalla) y estado (maximizada/normal) guardados en config.yaml."""
        ui = self.app.config.ui
        sw = max(800, self.root.winfo_screenwidth())
        sh = max(600, self.root.winfo_screenheight())
        vx, vy, vw, vh = self._get_virtual_screen_bounds()

        saved_w = int(getattr(ui, "window_width", 0) or 0)
        saved_h = int(getattr(ui, "window_height", 0) or 0)
        saved_x = getattr(ui, "window_x", None)
        saved_y = getattr(ui, "window_y", None)
        saved_state = str(getattr(ui, "window_state", "normal") or "normal").strip().lower()

        if saved_w >= 560 and saved_h >= 420:
            init_w = min(saved_w, vw)
            init_h = min(saved_h, vh)
        else:
            init_w = min(1280, max(640, sw - 28))
            init_h = min(810, max(480, sh - 68))

        if saved_x is not None and saved_y is not None:
            try:
                ix = int(saved_x)
                iy = int(saved_y)
                # Garantizar que la barra de título siempre quede dentro de un monitor conectado
                if ix < vx - 40 or ix > (vx + vw - 140) or iy < vy - 10 or iy > (vy + vh - 80):
                    ix = max(vx, (sw - init_w) // 2)
                    iy = max(vy, (sh - init_h) // 2 - 16)
                self.root.geometry(f"{init_w}x{init_h}+{ix}+{iy}")
                self._last_normal_geom = (init_w, init_h, ix, iy)
            except Exception:
                self.root.geometry(f"{init_w}x{init_h}")
        else:
            self.root.geometry(f"{init_w}x{init_h}")

        if saved_state == "zoomed":
            def _apply_zoomed() -> None:
                try:
                    if self.root.winfo_exists():
                        self.root.state("zoomed")
                        self.root.after(110, self._apply_saved_sash_positions)
                except Exception:
                    pass

            self.root.after(30, _apply_zoomed)

    def _apply_saved_sash_positions(self) -> None:
        """Aplica los tamaños guardados del panel lateral y de la consola una vez que la ventana está mapeada."""
        try:
            if not self.root.winfo_exists():
                return
            self._apply_responsive_layout()
            self.root.update_idletasks()
            h_panes = {str(p) for p in self.h_pane.panes()}
            if self._panel_visible and str(self.side_panel_card) in h_panes:
                total_w = self.h_pane.winfo_width()
                if total_w > 460:
                    min_left = min(320, max(220, int(total_w * 0.36)))
                    min_panel = min(270, max(220, int(total_w * 0.25)))
                    target_w = max(min_panel, min(self._saved_panel_w, max(min_panel, total_w - min_left)))
                    self.h_pane.paneconfigure(self.left_area, minsize=min_left)
                    self.h_pane.paneconfigure(self.side_panel_card, minsize=min_panel, width=target_w)
            v_panes = {str(p) for p in self.v_pane.panes()}
            if self._console_visible and str(self.console_frame) in v_panes:
                total_h = self.v_pane.winfo_height()
                if total_h > 260:
                    min_chat = min(185, max(130, int(total_h * 0.34)))
                    min_con = 80
                    target_h = max(min_con, min(self._saved_console_h, max(min_con, total_h - min_chat)))
                    self.v_pane.paneconfigure(self.chat_top_frame, minsize=min_chat)
                    self.v_pane.paneconfigure(self.console_frame, minsize=min_con, height=target_h)
            self.root.update_idletasks()
        except Exception:
            pass
        self._layout_restored = True
        self._apply_responsive_layout()

    def _on_root_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root or not self.root.winfo_exists():
            return
        self._schedule_responsive_layout()
        if not self._layout_restored:
            return
        try:
            st = str(self.root.state()).lower()
            if st == "normal":
                w = self.root.winfo_width()
                h = self.root.winfo_height()
                x = self.root.winfo_x()
                y = self.root.winfo_y()
                if w >= 520 and h >= 380:
                    self._last_normal_geom = (w, h, x, y)
            if st in ("normal", "zoomed"):
                self._schedule_save_window_layout(delay_ms=650)
        except Exception:
            pass

    def _schedule_save_window_layout(self, delay_ms: int = 650) -> None:
        if self._layout_save_job is not None:
            try:
                self.root.after_cancel(self._layout_save_job)
            except Exception:
                pass
            self._layout_save_job = None
        if not self.root.winfo_exists():
            return
        self._layout_save_job = self.root.after(delay_ms, self._save_window_layout_now)

    def _save_window_layout_now(self) -> None:
        """Persiste tamaño/posición/estado de ventana y tamaños de panel y consola en config.yaml."""
        self._layout_save_job = None
        try:
            if not self.root.winfo_exists():
                return
            ui = self.app.config.ui
            st = str(self.root.state()).lower()
            if st in ("normal", "zoomed"):
                ui.window_state = st
            if st == "normal" and self.root.winfo_ismapped():
                w = self.root.winfo_width()
                h = self.root.winfo_height()
                x = self.root.winfo_x()
                y = self.root.winfo_y()
                if w >= 520 and h >= 380:
                    self._last_normal_geom = (w, h, x, y)
            if self._last_normal_geom is not None:
                nw, nh, nx, ny = self._last_normal_geom
                ui.window_width = int(nw)
                ui.window_height = int(nh)
                ui.window_x = int(nx)
                ui.window_y = int(ny)

            if self._panel_visible and not self._panel_animating and self.side_panel_card.winfo_ismapped():
                pw = self.side_panel_card.winfo_width()
                if pw >= 220:
                    self._saved_panel_w = pw
            if self._console_visible and not self._console_animating and self.console_frame.winfo_ismapped():
                ch = self.console_frame.winfo_height()
                if ch >= 75:
                    self._saved_console_h = ch

            ui.panel_width = int(self._saved_panel_w)
            ui.panel_visible = bool(self._panel_visible)
            ui.console_height = int(self._saved_console_h)
            ui.console_visible = bool(self._console_visible)
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

    def _schedule_responsive_layout(self) -> None:
        if self._resp_layout_job is not None:
            try:
                self.root.after_cancel(self._resp_layout_job)
            except Exception:
                pass
            self._resp_layout_job = None
        if self.root.winfo_exists():
            self._resp_layout_job = self.root.after(28, self._apply_responsive_layout)

    def _sync_header_dynamic_labels(self) -> None:
        """Actualiza los textos de botones dinámicos del header respetando el nivel responsivo activo."""
        tier = self._last_hdr_tier or "wide"
        is_silent = bool(getattr(self.app.config.ui, "silent_mode", False))
        info = self._latest_update_info
        has_upd = bool(info and info.ok and info.has_update)
        cnt = max(1, int(info.behind_count)) if has_upd and info is not None else 0

        if tier == "wide":
            self.update_btn.config(text=f"⬆ Actualizar ({cnt})" if has_upd else "⟳ Actualizar")
            self.silent_btn.config(text="🔇 Silencio" if is_silent else "🔔 Audio")
        elif tier == "medium":
            self.update_btn.config(text=f"⬆ ({cnt})" if has_upd else "⟳ Act.")
            self.silent_btn.config(text="🔇" if is_silent else "🔔")
        else:
            self.update_btn.config(text=f"⬆{cnt}" if has_upd else "⟳")
            self.silent_btn.config(text="🔇" if is_silent else "🔔")

    def _apply_responsive_layout(self) -> None:
        """Adapta cabecera, barra del chat, compositor, panel lateral y barra de estado al ancho real."""
        self._resp_layout_job = None
        try:
            if not self.root.winfo_exists():
                return
            win_w = self.root.winfo_width()
            if win_w < 200:
                return

            # 1. Header responsivo (wide >= 1060 | medium 830..1059 | compact < 830)
            hdr_tier = "wide" if win_w >= 1060 else ("medium" if win_w >= 830 else "compact")
            if hdr_tier != self._last_hdr_tier:
                self._last_hdr_tier = hdr_tier
                if hdr_tier == "compact":
                    self._hdr_compact_bar.pack(
                        side=tk.TOP, fill=tk.X, padx=10, pady=(0, 4), before=self._hdr_pills_row
                    )
                    self._hdr_right.pack_forget()
                    self._hdr_right.pack(in_=self._hdr_compact_bar, side=tk.LEFT)
                else:
                    self._hdr_compact_bar.pack_forget()
                    self._hdr_right.pack_forget()
                    self._hdr_right.pack(in_=self._hdr_top_row, side=tk.RIGHT)

                if hdr_tier == "wide":
                    self.rec_btn.config(text="📋 Recetas")
                    self.help_btn.config(text="❓ Ayuda")
                    self.vram_btn.config(text="⏻ VRAM")
                    self.new_chat_btn.config(text="＋ Nuevo")
                    self.console_btn.config(text="▸ Consola")
                    self.restart_btn.config(text="Reiniciar")
                    self.panel_btn.config(text="◧ Panel")
                elif hdr_tier == "medium":
                    self.rec_btn.config(text="📋")
                    self.help_btn.config(text="❓")
                    self.vram_btn.config(text="⏻ VRAM")
                    self.new_chat_btn.config(text="＋")
                    self.console_btn.config(text="▸ Consola")
                    self.restart_btn.config(text="↺")
                    self.panel_btn.config(text="◧ Panel")
                else:
                    self.rec_btn.config(text="📋")
                    self.help_btn.config(text="❓")
                    self.vram_btn.config(text="⏻")
                    self.new_chat_btn.config(text="＋")
                    self.console_btn.config(text="▸ Cons.")
                    self.restart_btn.config(text="↺")
                    self.panel_btn.config(text="◧ Panel")
                self._sync_header_dynamic_labels()

                # Píldoras secundarias y pie de estado en ventanas angostas
                if hasattr(self, "ui_engine_pill"):
                    if win_w < 700:
                        self.ui_engine_pill.pack_forget()
                    elif not self.ui_engine_pill.winfo_manager():
                        self.ui_engine_pill.pack(side=tk.LEFT, padx=4)
                if hasattr(self, "footer_left"):
                    self.footer_left.config(
                        text=(
                            "100% Local • Interfaz: Tkinter (estable) • Ctrl+V pega fotos/archivos • Arrastrar y soltar • Enter envía"
                            if win_w >= 820
                            else "100% Local • Ctrl+V • Arrastrar • Enter envía"
                        )
                    )

            # 2. Barra de herramientas del chat y compositor responsivos al ancho del área de chat
            chat_w = self.chat_top_frame.winfo_width() if hasattr(self, "chat_top_frame") else win_w
            if chat_w >= 200:
                chat_tier = "wide" if chat_w >= 760 else ("medium" if chat_w >= 540 else "compact")
                if chat_tier != self._last_chat_tier:
                    self._last_chat_tier = chat_tier
                    if chat_tier == "wide":
                        self._chat_tools_row2.pack_forget()
                        self._chat_tools_right.pack_forget()
                        self._chat_tools_right.pack(in_=self._chat_tools_row1, side=tk.RIGHT)
                        self._speak_toggle.label.config(text="Leer respuestas en voz alta")
                        self._btn_save_chat.config(text="Guardar chat")
                        self._btn_copy_last.config(text="Copiar último")
                        self._btn_stop_tts.config(text="Detener voz")
                        self.chat_vis_btn.config(
                            text="👁 Ocultar chat" if self._chat_bubbles_visible else "✦ Mostrar chat"
                        )
                        self.send_btn.config(text="Enviar  ↵")
                        self.cancel_btn.config(text="■ Cancelar")
                        self.attach_btn.config(text="📎 Archivo")
                        self.mic_btn.config(text="🎤 Dictar")
                    else:
                        self._chat_tools_row2.pack(side=tk.TOP, fill=tk.X, pady=(3, 0))
                        self._chat_tools_right.pack_forget()
                        self._chat_tools_right.pack(in_=self._chat_tools_row2, side=tk.LEFT)
                        self._speak_toggle.label.config(
                            text="Leer en voz alta" if chat_tier == "medium" else "Voz alta"
                        )
                        self._btn_save_chat.config(text="Guardar")
                        self._btn_copy_last.config(text="Copiar")
                        self._btn_stop_tts.config(text="Detener")
                        self.chat_vis_btn.config(
                            text="👁 Ocultar" if self._chat_bubbles_visible else "✦ Chat"
                        )
                        if chat_tier == "compact":
                            self.send_btn.config(text="Enviar ↵")
                            self.cancel_btn.config(text="■")
                            self.attach_btn.config(text="📎")
                            self.mic_btn.config(text="🎤")
                        else:
                            self.send_btn.config(text="Enviar  ↵")
                            self.cancel_btn.config(text="■ Cancelar")
                            self.attach_btn.config(text="📎 Archivo")
                            self.mic_btn.config(text="🎤 Dictar")

            # 3. Panel lateral derecho responsivo (pestañas, perfiles hardware y wraplength dinámico)
            if self._panel_visible and self.side_panel_card.winfo_ismapped():
                panel_w = self.side_panel_card.winfo_width()
                if panel_w >= 200:
                    panel_tier = "compact" if panel_w < 330 else "full"
                    if panel_tier != self._last_panel_tier:
                        self._last_panel_tier = panel_tier
                        tabs = (
                            ("Mod.", "Voz", "Skills", "Tema", "Sist.")
                            if panel_tier == "compact"
                            else ("Modelo", "Voz", "Skills", "Tema", "Sistema")
                        )
                        for idx_t, lbl_t in enumerate(tabs):
                            try:
                                self.notebook.tab(idx_t, text=lbl_t)
                            except Exception:
                                pass
                        if hasattr(self, "hw_btn_low"):
                            self.hw_btn_low.config(text="🪶 Baja" if panel_tier == "compact" else "🪶 Gama Baja")

                    if abs(panel_w - self._last_panel_wrap_w) >= 14:
                        self._last_panel_wrap_w = panel_w
                        wl = max(170, panel_w - 54)
                        for attr_lbl in (
                            "model_info_lbl",
                            "model_caps_lbl",
                            "skills_compat_lbl",
                            "telemetry_summary_lbl",
                            "voice_id_status_lbl",
                            "_ui_radio_tk",
                            "_ui_radio_native",
                        ):
                            w_lbl = getattr(self, attr_lbl, None)
                            if w_lbl is not None and w_lbl.winfo_exists():
                                try:
                                    w_lbl.configure(wraplength=wl)
                                except Exception:
                                    pass
        except Exception:
            pass

    def _bind_fluid_paned_resize(self, pane: tk.PanedWindow, horizontal: bool = True) -> None:
        """Controlador fluido a ~60+ FPS para PanedWindow: redimensiona en vivo sin artefactos y guarda el tamaño."""
        drag_state: dict[str, Any] = {"active": False, "last_ts": 0.0}

        def _fast_redraw(target: tk.Widget) -> None:
            try:
                import ctypes
                from ctypes import wintypes

                hwnd = int(target.winfo_id())
                if not hwnd:
                    return
                user32 = ctypes.windll.user32
                if not getattr(user32.RedrawWindow, "_argtypes_set", False):
                    user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
                    user32.RedrawWindow.restype = wintypes.BOOL
                    user32.RedrawWindow._argtypes_set = True  # type: ignore[attr-defined]
                user32.RedrawWindow(hwnd, None, None, 0x0185)
            except Exception:
                pass

        def _on_press(e: tk.Event) -> None:
            try:
                hit = pane.identify(e.x, e.y)
                drag_state["active"] = bool(hit and "sash" in str(hit))
            except Exception:
                drag_state["active"] = False

        def _on_motion(e: tk.Event) -> None:
            if not drag_state["active"]:
                return
            now = time.monotonic()
            if (now - drag_state["last_ts"]) < 0.015:
                return
            drag_state["last_ts"] = now
            try:
                if horizontal:
                    total_w = max(540, pane.winfo_width())
                    min_left = min(320, max(220, int(total_w * 0.36)))
                    min_panel = min(270, max(220, int(total_w * 0.25)))
                    nx = max(min_left, min(total_w - min_panel - 7, e.x))
                    new_pw = max(min_panel, total_w - nx - 7)
                    pane.paneconfigure(self.side_panel_card, width=new_pw)
                    pane.sash_place(0, nx, 0)
                else:
                    total_h = max(280, pane.winfo_height())
                    min_chat = min(185, max(130, int(total_h * 0.34)))
                    min_con = 80
                    ny = max(min_chat, min(total_h - min_con - 6, e.y))
                    new_ch = max(min_con, total_h - ny - 6)
                    pane.paneconfigure(self.console_frame, height=new_ch)
                    pane.sash_place(0, 0, ny)
                _fast_redraw(pane)
            except Exception:
                pass

        def _on_release(_e: tk.Event) -> None:
            if drag_state["active"]:
                drag_state["active"] = False

                def _after_drag() -> None:
                    try:
                        if horizontal and self._panel_visible:
                            pw = self.side_panel_card.winfo_width()
                            if pw >= 220:
                                self._saved_panel_w = pw
                        elif (not horizontal) and self._console_visible:
                            ch = self.console_frame.winfo_height()
                            if ch >= 75:
                                self._saved_console_h = ch
                    except Exception:
                        pass
                    self._update_bubble_wraplengths()
                    self._apply_responsive_layout()
                    self._force_win32_redraw(self.body)
                    self._schedule_save_window_layout(delay_ms=250)

                self.root.after(15, _after_drag)

        pane.bind("<ButtonPress-1>", _on_press, add="+")
        pane.bind("<B1-Motion>", _on_motion, add="+")
        pane.bind("<ButtonRelease-1>", _on_release, add="+")

    def _on_notebook_tab_changed(self, _e: Any = None) -> None:
        """Refresca el scrollregion de la pestaña activa de forma asíncrona segura (cero llamadas GDI re-entrantes)."""
        try:
            cur_id = self.notebook.select()
            if not cur_id:
                return
            tab_w = self.root.nametowidget(cur_id)

            def _post_map_refresh() -> None:
                try:
                    if not tab_w.winfo_exists():
                        return
                    for ch in tab_w.winfo_children():
                        for sub in ch.winfo_children():
                            if isinstance(sub, tk.Canvas) and sub.cget("yscrollcommand"):
                                sub.configure(scrollregion=sub.bbox("all"))
                except Exception:
                    pass

            self.root.after_idle(_post_map_refresh)
        except Exception:
            pass

    def _render_mandala_once(self) -> None:
        if self._mandala is None or not hasattr(self, "chat_canvas") or not self.chat_canvas.winfo_exists():
            return
        vw = self.chat_canvas.winfo_width()
        vh = self.chat_canvas.winfo_height()
        top_y = float(self.chat_canvas.canvasy(0))
        rms, bands, src = AUDIO_BUS.sample_now()
        cur_state = "thinking" if self._is_busy else self.app.state.state.value
        self._mandala.agent_state = cur_state
        self._mandala.render_frame(
            viewport_w=vw,
            viewport_h=vh,
            scroll_top_y=top_y,
            audio_rms=rms,
            audio_bands=bands,
            audio_source=src,
        )

    def _tick_mandala(self) -> None:
        self._mandala_job = None
        if not self.root.winfo_exists():
            return
        t0 = time.perf_counter()
        delay_ms = 220
        try:
            # Pausar renderizado a 0.0% CPU cuando la ventana está minimizada/oculta en bandeja o modo 'off'
            st = self.root.state()
            if (
                st not in ("iconic", "withdrawn")
                and self.root.winfo_ismapped()
                and self._mandala is not None
                and self._mandala.mode != "off"
            ):
                vw = self.chat_canvas.winfo_width()
                vh = self.chat_canvas.winfo_height()
                top_y = float(self.chat_canvas.canvasy(0))
                rms, bands, src = AUDIO_BUS.sample_now()
                cur_state = "thinking" if self._is_busy else self.app.state.state.value
                self._mandala.agent_state = cur_state
                self._mandala.render_frame(
                    viewport_w=vw,
                    viewport_h=vh,
                    scroll_top_y=top_y,
                    audio_rms=rms,
                    audio_bands=bands,
                    audio_source=src,
                )
                # Ritmo adaptativo: 30 FPS mínimo en reposo, 60 FPS al hablar/pensar/grabar o con cursor/clic encima
                is_active = (
                    rms > 0.025
                    or cur_state in ("thinking", "executing", "speaking", "recording")
                    or bool(self._mandala._ripples)
                    or self._mandala._ptr_boost > 0.04
                )
                smooth = bool(getattr(self.app.config.ui, "smooth_animations", True))
                target_ms = (16.6 if is_active else 33.3) if smooth else 40.0
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                delay_ms = max(4, int(round(target_ms - elapsed_ms)))
        except Exception:
            delay_ms = 65
        self._mandala_job = self.root.after(delay_ms, self._tick_mandala)

    def _on_mandala_settings_changed(self, _e: Any = None) -> None:
        lbl = self.mandala_mode_var.get()
        mode = MANDALA_LABEL_TO_MODE.get(lbl, "jarvis_ultron")
        prev_mode = str(getattr(self.app.config.ui, "mandala_mode", "jarvis_ultron") or "jarvis_ultron")
        val = max(0.15, min(1.0, float(self.mandala_intensity_var.get())))
        keep_hidden = bool(self.keep_hidden_var.get()) if hasattr(self, "keep_hidden_var") else True
        self.app.config.ui.mandala_mode = mode
        self.app.config.ui.mandala_intensity = round(val, 2)
        self.app.config.ui.keep_chat_hidden_on_send = keep_hidden
        if self._mandala is not None:
            self._mandala.mode = mode
            self._mandala.intensity = val
            if mode == "off":
                self._mandala.clear()
            else:
                self._render_mandala_once()
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

        # Si el usuario cambió el modelo matemático, actualizar también el logo, ícono de ventana, bandeja y acceso directo
        if mode != prev_mode:
            self._load_logo_assets()
            if self._logo_photo is not None and hasattr(self, "header_logo_lbl"):
                self.header_logo_lbl.config(image=self._logo_photo)
            if getattr(self.app, "tray", None) is not None:
                self.app.tray.reload_theme(
                    self.app.config.theme,
                    assistant_name=self.assistant_name,
                    mandala_mode=mode,
                )
            shortcuts_script = PROJECT_ROOT / "scripts" / "setup_shortcuts.py"
            if shortcuts_script.exists():
                from jarvis.core.win_hidden import hidden_subprocess_kwargs

                threading.Thread(
                    target=lambda: subprocess.run(
                        [sys.executable, str(shortcuts_script)],
                        cwd=str(PROJECT_ROOT),
                        capture_output=True,
                        **hidden_subprocess_kwargs(),
                    ),
                    daemon=True,
                ).start()

    def _toggle_chat_bubbles_animated(self, force_visible: Optional[bool] = None) -> None:
        """Oculta o muestra el chat con animación suave de paneo vertical + difuminado alpha (0..1)."""
        target_vis = (not self._chat_bubbles_visible) if force_visible is None else bool(force_visible)
        self._chat_bubbles_visible = target_vis
        self.app.config.ui.chat_bubbles_visible = target_vis
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

        if hasattr(self, "chat_vis_btn"):
            short_vis = self._last_chat_tier in ("medium", "compact")
            self.chat_vis_btn.config(
                text=("👁 Ocultar" if short_vis else "👁 Ocultar chat")
                if target_vis
                else ("✦ Chat" if short_vis else "✦ Mostrar chat")
            )
        if self._mandala is not None:
            self._mandala.set_showcase(not target_vis)

        if self._chat_fade_job is not None:
            try:
                self.root.after_cancel(self._chat_fade_job)
            except Exception:
                pass
            self._chat_fade_job = None

        start_a = self._chat_alpha
        end_a = 1.0 if target_vis else 0.0
        start_y = self._chat_pan_y
        end_y = 0.0 if target_vis else 28.0
        t0 = time.monotonic()
        dur = 0.22

        def _step_fade() -> None:
            self._chat_fade_job = None
            if not self.root.winfo_exists():
                return
            t = min(1.0, (time.monotonic() - t0) / dur)
            ease = 4 * t * t * t if t < 0.5 else 1.0 - ((-2 * t + 2) ** 3) / 2.0
            self._chat_alpha = start_a + (end_a - start_a) * ease
            self._chat_pan_y = start_y + (end_y - start_y) * ease
            self._layout_canvas_bubbles()
            if t < 1.0:
                self._chat_fade_job = self.root.after(14, _step_fade)
            else:
                self._render_mandala_once()

        _step_fade()

    def _capture_widget_snapshot(self, widget: tk.Widget) -> Optional[Any]:
        """Captura en ~2ms los píxeles reales de un panel para animar su paneo completo + difuminado alpha sin contraer hijos."""
        try:
            if not widget.winfo_exists() or not widget.winfo_ismapped():
                return None
            from PIL import ImageGrab

            widget.update_idletasks()
            w = widget.winfo_width()
            h = widget.winfo_height()
            if w < 24 or h < 24:
                return None
            rx = widget.winfo_rootx()
            ry = widget.winfo_rooty()
            return ImageGrab.grab(bbox=(rx, ry, rx + w, ry + h), all_screens=True).convert("RGB")
        except Exception:
            return None

    def _prime_panel_console_snapshots(self) -> None:
        """Pre-cachea instantáneas iniciales tras mapear la ventana para transiciones de difuminado inmediatas."""
        try:
            if not self.root.winfo_exists() or not self.root.winfo_ismapped():
                return
            if self._panel_visible and self._last_panel_snap is None:
                self._last_panel_snap = self._capture_widget_snapshot(self.side_panel_card)
            if self._console_visible and self._last_console_snap is None:
                self._last_console_snap = self._capture_widget_snapshot(self.console_frame)
        except Exception:
            pass

    @staticmethod
    def _hex_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
        s = (hex_color or "").strip().lstrip("#")
        if len(s) == 6:
            try:
                return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
            except ValueError:
                pass
        return (14, 17, 24)

    def _toggle_panel(self) -> None:
        """Paneo horizontal 100% completo + difuminado alpha del panel lateral (cero contracción de contenido)."""
        if self._panel_animating:
            return
        total_w = self.h_pane.winfo_width()
        if total_w < 460 or not self.root.winfo_ismapped():
            if self._panel_visible:
                self.h_pane.forget(self.side_panel_card)
                self._panel_visible = False
            else:
                self.h_pane.add(self.side_panel_card, stretch="never", minsize=270, width=self._saved_panel_w)
                self._panel_visible = True
            self._schedule_responsive_layout()
            self._schedule_save_window_layout(delay_ms=150)
            return

        from PIL import Image, ImageTk

        self._panel_animating = True
        dur = 0.22
        bg_rgb = self._hex_rgb_tuple(BG_CANVAS)

        if self._panel_visible:
            cur_w = max(260, self.side_panel_card.winfo_width())
            cur_h = max(180, self.side_panel_card.winfo_height())
            self._saved_panel_w = cur_w
            snap = self._capture_widget_snapshot(self.side_panel_card)
            if snap is not None:
                self._last_panel_snap = snap

            # Liberar minsize durante el deslizamiento para permitir recorrido del 100% hasta 0px
            try:
                self.h_pane.paneconfigure(self.side_panel_card, minsize=1)
                self.h_pane.paneconfigure(self.left_area, minsize=120)
            except Exception:
                pass

            # Fijar ancho interno del Notebook para que las tarjetas jamás se encojan mientras el borde hace paneo
            self.notebook.pack_forget()
            self.notebook.place(x=2, y=2, width=max(200, cur_w - 8), height=max(120, cur_h - 8))

            veil: Optional[tk.Label] = None
            bg_solid: Optional[Image.Image] = None
            if snap is not None:
                if snap.size != (cur_w, cur_h):
                    snap = snap.resize((cur_w, cur_h), Image.Resampling.BILINEAR)
                bg_solid = Image.new("RGB", (cur_w, cur_h), bg_rgb)
                veil = tk.Label(self.side_panel_card, bg=BG_CANVAS, bd=0, highlightthickness=0)
                veil.place(x=0, y=0, width=cur_w, height=cur_h)
                veil.lift()

            t0 = time.monotonic()

            def _slide_out() -> None:
                if not self.root.winfo_exists():
                    self._panel_animating = False
                    return
                t = min(1.0, (time.monotonic() - t0) / dur)
                ease = 4 * t * t * t if t < 0.5 else 1.0 - ((-2 * t + 2) ** 3) / 2.0
                vis_w = max(1, round(cur_w * (1.0 - ease)))
                nx = max(120, total_w - vis_w)
                try:
                    if veil is not None and snap is not None and bg_solid is not None and veil.winfo_exists():
                        alpha = max(0.0, (1.0 - ease) ** 1.18)
                        blended = Image.blend(bg_solid, snap, alpha)
                        self._panel_veil_photo = ImageTk.PhotoImage(blended)
                        veil.configure(image=self._panel_veil_photo)
                    self.h_pane.sash_place(0, nx, 0)
                except Exception:
                    pass

                if t < 1.0:
                    self.root.after(10, _slide_out)
                else:
                    if veil is not None and veil.winfo_exists():
                        veil.destroy()
                    self._panel_veil_photo = None
                    self.notebook.place_forget()
                    self.notebook.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
                    self.h_pane.forget(self.side_panel_card)
                    try:
                        min_left = min(320, max(220, int(total_w * 0.36)))
                        self.h_pane.paneconfigure(self.left_area, minsize=min_left)
                    except Exception:
                        pass
                    self._panel_visible = False
                    self._panel_animating = False
                    self._update_bubble_wraplengths()
                    self._apply_responsive_layout()
                    self._render_mandala_once()
                    self._force_win32_redraw(self.body)
                    self._schedule_save_window_layout(delay_ms=150)

            _slide_out()
        else:
            min_left = min(320, max(220, int(total_w * 0.36)))
            min_panel = min(270, max(220, int(total_w * 0.25)))
            target_w = max(min_panel, min(getattr(self, "_saved_panel_w", 404), max(min_panel, total_w - min_left)))
            cur_h = max(180, self.h_pane.winfo_height())
            try:
                self.h_pane.paneconfigure(self.left_area, minsize=120)
            except Exception:
                pass
            self.h_pane.add(self.side_panel_card, stretch="never", minsize=1, width=2)
            self._panel_visible = True

            # Mantener Notebook a su ancho completo mientras entra deslizándose desde el borde derecho
            self.notebook.pack_forget()
            self.notebook.place(x=2, y=2, width=max(200, target_w - 8), height=max(120, cur_h - 8))

            snap = self._last_panel_snap
            veil = None
            bg_solid = None
            if snap is not None:
                if snap.size != (target_w, cur_h):
                    snap = snap.resize((target_w, cur_h), Image.Resampling.BILINEAR)
                bg_solid = Image.new("RGB", (target_w, cur_h), bg_rgb)
                veil = tk.Label(self.side_panel_card, bg=BG_CANVAS, bd=0, highlightthickness=0)
                veil.place(x=0, y=0, width=target_w, height=cur_h)
                veil.lift()

            t0 = time.monotonic()

            def _slide_in() -> None:
                if not self.root.winfo_exists():
                    self._panel_animating = False
                    return
                t = min(1.0, (time.monotonic() - t0) / dur)
                ease = 1.0 - (1.0 - t) ** 3
                vis_w = max(2, round(target_w * ease))
                nx = max(120, total_w - vis_w)
                try:
                    if veil is not None and snap is not None and bg_solid is not None and veil.winfo_exists():
                        alpha = min(1.0, ease ** 0.90)
                        blended = Image.blend(bg_solid, snap, alpha)
                        self._panel_veil_photo = ImageTk.PhotoImage(blended)
                        veil.configure(image=self._panel_veil_photo)
                    self.h_pane.sash_place(0, nx, 0)
                except Exception:
                    pass

                if t < 1.0:
                    self.root.after(10, _slide_in)
                else:
                    if veil is not None and veil.winfo_exists():
                        veil.destroy()
                    self._panel_veil_photo = None
                    self.notebook.place_forget()
                    self.notebook.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
                    try:
                        self.h_pane.paneconfigure(self.side_panel_card, minsize=min_panel)
                        self.h_pane.paneconfigure(self.left_area, minsize=min_left)
                    except Exception:
                        pass
                    self._panel_animating = False
                    self._update_bubble_wraplengths()
                    self._apply_responsive_layout()
                    self._render_mandala_once()
                    self._force_win32_redraw(self.body)
                    self._schedule_save_window_layout(delay_ms=150)
                    self.root.after(60, lambda: setattr(self, "_last_panel_snap", self._capture_widget_snapshot(self.side_panel_card)))

            _slide_in()

    def _toggle_console(self) -> None:
        """Paneo vertical 100% completo + difuminado alpha de la consola inferior (cero contracción vertical)."""
        if self._console_animating:
            return
        total_h = self.v_pane.winfo_height()
        if total_h < 250 or not self.root.winfo_ismapped():
            if self._console_visible:
                self.v_pane.forget(self.console_frame)
                self._console_visible = False
            else:
                self.v_pane.add(self.console_frame, stretch="never", minsize=85, height=self._saved_console_h)
                self._console_visible = True
            self._schedule_save_window_layout(delay_ms=150)
            return

        from PIL import Image, ImageTk

        self._console_animating = True
        dur = 0.21
        bg_rgb = self._hex_rgb_tuple(BG_CANVAS)

        if self._console_visible:
            cur_w = max(240, self.console_frame.winfo_width())
            cur_h = max(95, self.console_frame.winfo_height())
            self._saved_console_h = cur_h
            snap = self._capture_widget_snapshot(self.console_frame)
            if snap is not None:
                self._last_console_snap = snap

            try:
                self.v_pane.paneconfigure(self.console_frame, minsize=1)
                self.v_pane.paneconfigure(self.chat_top_frame, minsize=80)
            except Exception:
                pass

            self.console_inner.pack_forget()
            self.console_inner.place(x=0, y=0, width=max(180, cur_w - 6), height=max(60, cur_h - 6))

            veil: Optional[tk.Label] = None
            bg_solid: Optional[Image.Image] = None
            if snap is not None:
                if snap.size != (cur_w, cur_h):
                    snap = snap.resize((cur_w, cur_h), Image.Resampling.BILINEAR)
                bg_solid = Image.new("RGB", (cur_w, cur_h), bg_rgb)
                veil = tk.Label(self.console_frame, bg=BG_CANVAS, bd=0, highlightthickness=0)
                veil.place(x=0, y=0, width=cur_w, height=cur_h)
                veil.lift()

            t0 = time.monotonic()

            def _collapse() -> None:
                if not self.root.winfo_exists():
                    self._console_animating = False
                    return
                t = min(1.0, (time.monotonic() - t0) / dur)
                ease = 4 * t * t * t if t < 0.5 else 1.0 - ((-2 * t + 2) ** 3) / 2.0
                vis_h = max(1, round(cur_h * (1.0 - ease)))
                ny = max(80, total_h - vis_h)
                try:
                    if veil is not None and snap is not None and bg_solid is not None and veil.winfo_exists():
                        alpha = max(0.0, (1.0 - ease) ** 1.18)
                        blended = Image.blend(bg_solid, snap, alpha)
                        self._console_veil_photo = ImageTk.PhotoImage(blended)
                        veil.configure(image=self._console_veil_photo)
                    self.v_pane.sash_place(0, 0, ny)
                except Exception:
                    pass

                if t < 1.0:
                    self.root.after(10, _collapse)
                else:
                    if veil is not None and veil.winfo_exists():
                        veil.destroy()
                    self._console_veil_photo = None
                    self.console_inner.place_forget()
                    self.console_inner.pack(fill=tk.BOTH, expand=True)
                    self.v_pane.forget(self.console_frame)
                    try:
                        self.v_pane.paneconfigure(self.chat_top_frame, minsize=185)
                    except Exception:
                        pass
                    self._console_visible = False
                    self._console_animating = False
                    self._render_mandala_once()
                    self._force_win32_redraw(self.left_area)
                    self._schedule_save_window_layout(delay_ms=150)

            _collapse()
        else:
            min_chat = min(185, max(130, int(total_h * 0.34)))
            target_h = max(80, min(getattr(self, "_saved_console_h", 138), max(80, total_h - min_chat)))
            cur_w = max(240, self.v_pane.winfo_width())
            try:
                self.v_pane.paneconfigure(self.chat_top_frame, minsize=80)
            except Exception:
                pass
            self.v_pane.add(self.console_frame, stretch="never", minsize=1, height=2)
            self._console_visible = True

            self.console_inner.pack_forget()
            self.console_inner.place(x=0, y=0, width=max(180, cur_w - 6), height=max(60, target_h - 6))

            snap = self._last_console_snap
            veil = None
            bg_solid = None
            if snap is not None:
                if snap.size != (cur_w, target_h):
                    snap = snap.resize((cur_w, target_h), Image.Resampling.BILINEAR)
                bg_solid = Image.new("RGB", (cur_w, target_h), bg_rgb)
                veil = tk.Label(self.console_frame, bg=BG_CANVAS, bd=0, highlightthickness=0)
                veil.place(x=0, y=0, width=cur_w, height=target_h)
                veil.lift()

            t0 = time.monotonic()

            def _expand() -> None:
                if not self.root.winfo_exists():
                    self._console_animating = False
                    return
                t = min(1.0, (time.monotonic() - t0) / dur)
                ease = 1.0 - (1.0 - t) ** 3
                vis_h = max(2, round(target_h * ease))
                ny = max(80, total_h - vis_h)
                try:
                    if veil is not None and snap is not None and bg_solid is not None and veil.winfo_exists():
                        alpha = min(1.0, ease ** 0.90)
                        blended = Image.blend(bg_solid, snap, alpha)
                        self._console_veil_photo = ImageTk.PhotoImage(blended)
                        veil.configure(image=self._console_veil_photo)
                    self.v_pane.sash_place(0, 0, ny)
                except Exception:
                    pass

                if t < 1.0:
                    self.root.after(10, _expand)
                else:
                    if veil is not None and veil.winfo_exists():
                        veil.destroy()
                    self._console_veil_photo = None
                    self.console_inner.place_forget()
                    self.console_inner.pack(fill=tk.BOTH, expand=True)
                    try:
                        self.v_pane.paneconfigure(self.console_frame, minsize=80)
                        self.v_pane.paneconfigure(self.chat_top_frame, minsize=min_chat)
                    except Exception:
                        pass
                    self._console_animating = False
                    self._render_mandala_once()
                    self._force_win32_redraw(self.left_area)
                    self._schedule_save_window_layout(delay_ms=150)
                    self.root.after(60, lambda: setattr(self, "_last_console_snap", self._capture_widget_snapshot(self.console_frame)))

            _expand()

    def _open_help_qa_dialog(self) -> None:
        """Centro interactivo de Ayuda y Preguntas Frecuentes (Q&A) con buscador y accesos directos."""
        win = _DarkModal(self.root, "Centro de Ayuda y Preguntas Frecuentes (Q&A)", width=840, height=620)
        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            hdr,
            text="❓ Centro de Ayuda y Preguntas Frecuentes (Q&A)",
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(10, 2))
        tk.Label(
            hdr,
            text="Respuestas claras y cotidianas sobre modelos, motores, voces, Mandala/Caleidoscopio, Modo Piloto, RAG, rutinas y privacidad.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=16, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        count_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        count_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "Cerrar", win.close_animated).pack(side=tk.RIGHT)

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        filter_row = tk.Frame(body, bg=BG_CANVAS)
        filter_row.pack(fill=tk.X, pady=(0, 8))
        cat_var = tk.StringVar(value="Todas")
        q_var = tk.StringVar(value="")

        cat_grp = tk.Frame(filter_row, bg=BG_CANVAS)
        cat_grp.pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(cat_grp, text="CATEGORÍA", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        cat_cb = ttk.Combobox(cat_grp, textvariable=cat_var, values=list(QA_CATEGORIES), state="readonly", width=24)
        cat_cb.pack()

        s_grp = tk.Frame(filter_row, bg=BG_CANVAS)
        s_grp.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(s_grp, text="BUSCAR DUDA O PALABRA CLAVE (EJ. 'VRAM', 'CLONAR', 'HYBRID', 'PILOTO', 'MANDALA')", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
        s_ent = self._make_entry(s_grp, q_var, font=("Segoe UI", 9))
        s_ent.pack(fill=tk.X, ipady=3)

        rc = _RoundedCard(body, bg=BG_INPUT, parent_bg=BG_CANVAS, border_color=BORDER, radius=11, pad=2, expand_height=True)
        rc.pack(fill=tk.BOTH, expand=True)
        qa_canvas = tk.Canvas(rc.body, bg=BG_INPUT, highlightthickness=0, bd=0)
        qa_sb = ttk.Scrollbar(rc.body, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=qa_canvas.yview)
        qa_inner = tk.Frame(qa_canvas, bg=BG_INPUT)
        qa_win_id = qa_canvas.create_window((0, 0), window=qa_inner, anchor="nw")
        qa_canvas.configure(yscrollcommand=qa_sb.set)
        qa_sb.pack(side=tk.RIGHT, fill=tk.Y)
        qa_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        qa_inner.bind("<Configure>", lambda _e: qa_canvas.configure(scrollregion=qa_canvas.bbox("all")))
        qa_canvas.bind("<Configure>", lambda e: qa_canvas.itemconfig(qa_win_id, width=max(200, e.width)))
        self._bind_touch_pan(qa_canvas)

        def _jump_to_action(key: Optional[str]) -> None:
            if not key:
                return
            win.close_animated()
            if not self._panel_visible and key.startswith("tab_"):
                self._toggle_panel()
            actions_map: dict[str, Callable[[], None]] = {
                "tab_model": lambda: self.notebook.select(self.tab_model),
                "tab_voice": lambda: self.notebook.select(self.tab_voice),
                "tab_skills": lambda: self.notebook.select(self.tab_skills),
                "tab_theme": lambda: self.notebook.select(self.tab_theme),
                "tab_sys": lambda: self.notebook.select(self.tab_sys),
                "open_models": self._open_model_manager_dialog,
                "open_vram": self._open_vram_dialog,
                "open_voices": self._open_voice_manager_dialog,
                "open_clone": self._open_voice_clone_dialog,
                "open_gems": self._open_gems_manager_dialog,
                "open_skills_guide": self._open_skills_mcp_guide_dialog,
                "open_mcp": lambda: self._open_skills_mcp_guide_dialog(initial_tab="mcp"),
                "open_recipes": self._open_recipes_dialog,
                "open_scheduler": self._open_scheduler_dialog,
                "open_benchmark": self._open_benchmark_dialog,
                "open_history": self._open_command_history_dialog,
                "open_updater": self._open_updater_dialog,
                "open_privacy": self._open_privacy_sovereignty_dialog,
                "open_kb": self._open_knowledge_base_dialog,
                "open_routines": self._open_routines_manager_dialog,
                "open_memory": self._open_memory_manager_dialog,
                "open_doctor": self._open_doctor_dialog,
            }
            fn = actions_map.get(key)
            if fn is not None:
                self.root.after(160, fn)

        def _render_qa(*_: Any) -> None:
            for w in qa_inner.winfo_children():
                w.destroy()
            cat = cat_var.get()
            q = q_var.get().strip().lower()
            shown = [
                it for it in QA_CATALOG
                if (cat == "Todas" or it.category == cat)
                and (not q or q in it.question.lower() or q in it.answer.lower() or q in it.category.lower())
            ]
            count_lbl.config(text=f"Mostrando {len(shown)} de {len(QA_CATALOG)} preguntas frecuentes")

            for it in shown:
                card_rc = _RoundedCard(qa_inner, bg=BG_SURFACE, parent_bg=BG_INPUT, border_color=BORDER, radius=11, pad=4)
                card_rc.pack(fill=tk.X, padx=10, pady=(7, 0))
                cb = card_rc.body

                top_f = tk.Frame(cb, bg=BG_SURFACE)
                top_f.pack(fill=tk.X, padx=10, pady=(6, 2))
                self._make_pill(top_f, it.category, bg=ACCENT_SOFT, fg=ACCENT_TEXT).pack(side=tk.LEFT)
                if it.action_key and it.action_label:
                    self._make_soft_btn(top_f, it.action_label, lambda k=it.action_key: _jump_to_action(k), padx=8, pady=2).pack(side=tk.RIGHT)

                tk.Label(
                    cb,
                    text=it.question,
                    bg=BG_SURFACE,
                    fg="#ffffff",
                    font=("Segoe UI", 10, "bold"),
                    justify=tk.LEFT,
                    wraplength=700,
                    anchor="w",
                ).pack(fill=tk.X, padx=10, pady=(2, 3))
                tk.Label(
                    cb,
                    text=it.answer,
                    bg=BG_SURFACE,
                    fg=FG_SECONDARY,
                    font=("Segoe UI", 9),
                    justify=tk.LEFT,
                    wraplength=700,
                    anchor="w",
                ).pack(fill=tk.X, padx=10, pady=(0, 8))

            tk.Frame(qa_inner, bg=BG_INPUT, height=10).pack()
            qa_canvas.yview_moveto(0)

        cat_cb.bind("<<ComboboxSelected>>", _render_qa)
        q_var.trace_add("write", _render_qa)
        _render_qa()

    def _on_toggle_speak(self) -> None:
        self.app.config.ui.chat_speak_replies = bool(self.speak_var.get())
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Configuración de Identidad / Modelo / Voz / Skills / Sistema
    # ------------------------------------------------------------------

    def _refresh_voice_key_options(self) -> None:
        eng = (self.tts_engine_var.get() or "rvc").strip().lower()
        t = self.app.config.voice.tts
        if eng == "rvc":
            self.voice_sel_lbl.config(text="Modelo RVC v2 (Actores de doblaje reales 40/48 kHz · 100% local)")
            installed_rvc = list_installed_rvc_voices()
            if not installed_rvc:
                installed_rvc = [f"{k} — {p.display_name}" for k, p in CHARACTER_PRESETS.items()]
            self.voice_key_combo["values"] = installed_rvc
            cur = (getattr(t, "rvc_voice", "") or t.kokoro_voice or "char_jarvis").split(" — ", 1)[0].strip()
            match_disp = next((item for item in installed_rvc if item.split(" — ", 1)[0].strip() == cur), installed_rvc[0])
            self.voice_key_var.set(match_disp)
        elif eng == "kokoro":
            self.voice_sel_lbl.config(text="Voz Kokoro (6 personajes + clones ONNX + español)")
            raw_keys = list_all_kokoro_voice_options()
            formatted = [
                f"{k} — {CHARACTER_PRESETS[k].display_name}" if k in CHARACTER_PRESETS else k
                for k in raw_keys
            ]
            self.voice_key_combo["values"] = formatted
            cur = (t.kokoro_voice or "char_jarvis").split(" — ", 1)[0].strip()
            disp = f"{cur} — {CHARACTER_PRESETS[cur].display_name}" if cur in CHARACTER_PRESETS else cur
            self.voice_key_var.set(disp)
        elif eng == "piper":
            self.voice_sel_lbl.config(text="Voz Piper (.onnx local)")
            installed = list_installed_piper_voices() or [t.voice_model]
            self.voice_key_combo["values"] = installed
            self.voice_key_var.set(t.voice_model)
        elif eng == "sapi":
            self.voice_sel_lbl.config(text="Voz Windows SAPI5")
            vals = list_sapi_voices() or ["(Predeterminada de Windows)"]
            self.voice_key_combo["values"] = vals
            self.voice_key_var.set(t.sapi_voice or vals[0])
        elif eng == "edge":
            self.voice_sel_lbl.config(text="Voz Edge Neural (requiere internet)")
            self.voice_key_combo["values"] = EDGE_SPANISH_VOICES
            self.voice_key_var.set(t.edge_voice)
        elif eng == "elevenlabs":
            self.voice_sel_lbl.config(text=f"ElevenLabs Voice ID (usa {t.elevenlabs_api_key_env})")
            self.voice_key_combo["values"] = [
                "JBFqnCBsd6RMkjVDRZzb",
                "pNInz6obpgDQGcFmaJgB",
                "EXAVITQu4vr4xnSDxMaL",
                "21m00Tcm4TlvDq8ikWAM",
                "ErXwobaYiN019PkySvjV",
            ]
            self.voice_key_var.set(t.elevenlabs_voice_id or "JBFqnCBsd6RMkjVDRZzb")
        elif eng == "openai_tts":
            self.voice_sel_lbl.config(text=f"Voz OpenAI / Fish / Kokoro-FastAPI ({t.openai_tts_base_url})")
            self.voice_key_combo["values"] = ["onyx", "alloy", "nova", "shimmer", "echo", "fable", "coral", "sage"]
            self.voice_key_var.set(t.openai_tts_voice or "onyx")
        elif eng == "clone":
            self.voice_sel_lbl.config(text="Voz clonada XTTS-v2 (.wav en models/voices_custom/)")
            cloned = list_cloned_voices() or ["(Sin muestras — pulsa Clonar / Importar)"]
            self.voice_key_combo["values"] = cloned
            self.voice_key_var.set(t.clone_ref_wav if t.clone_ref_wav in cloned else cloned[0])

    def _on_tts_engine_changed(self, _event: Any = None) -> None:
        self._refresh_voice_key_options()

    def _populate_controls_from_config(self) -> None:
        cfg = self.app.config
        self.name_var.set(self.assistant_name)
        self.wake_words_var.set(", ".join(cfg.voice.wake_word.keywords))

        self.model_var.set(cfg.llm.model)
        self.temp_var.set(cfg.llm.temperature)
        self.ctx_var.set(str(cfg.llm.num_ctx))
        self.predict_var.set(str(cfg.llm.num_predict))
        self.steps_var.set(str(cfg.llm.max_agent_steps))
        self.keep_alive_var.set(str(cfg.llm.keep_alive))
        self.base_url_var.set(cfg.llm.base_url)
        self.think_var.set(cfg.llm.think)
        self.warmup_var.set(cfg.llm.warmup_on_start)

        self.tts_engine_var.set(cfg.voice.tts.engine)
        self._refresh_voice_key_options()
        self.kokoro_speed_var.set(cfg.voice.tts.kokoro_speed)
        self.tts_vol_var.set(cfg.voice.tts.volume)
        self._refresh_audio_devices()
        self._refresh_gems()
        self._filter_skills_list()

    def _apply_identity_settings(self) -> None:
        new_name = self.name_var.get().strip() or "Jarvis"
        raw_kw = self.wake_words_var.get()
        # Preservar el orden y eliminar duplicados exactos (soportando cualquier wake word que el usuario escriba)
        kws = list(dict.fromkeys(k.strip().lower() for k in raw_kw.split(",") if k.strip()))
        if not kws:
            kws = [new_name.lower(), f"hey {new_name.lower()}", f"oye {new_name.lower()}"]
        self.app.config.identity.name = new_name
        self.app.config.voice.wake_word.keywords = kws
        # Sincronizar al instante en memoria con WakeWordDetector y STT (sin esperar el poll de disco)
        if getattr(self.app, "wake", None) is not None:
            self.app.wake.assistant_name = new_name
            self.app.wake.cfg.keywords = list(kws)
            self.app.wake.voice_config = self.app.config.voice
        if getattr(self.app, "stt", None) is not None:
            self.app.stt.assistant_name = new_name
        save_config(self.app.config, self.config_path)
        if getattr(self.app, "tray", None) is not None:
            self.app.tray.reload_theme(self.app.config.theme, assistant_name=new_name)
        self._apply_window_identity()
        self.header_title_lbl.config(text=f"Asistente de IA Local · {new_name}")
        self.wake_words_var.set(", ".join(kws))
        self._log_console(
            f"Identidad actualizada: ahora me llamo '{new_name}' ({len(kws)} wake words: {', '.join(kws)}). "
            "Mi prompt, título, bandeja y detección de voz ya usan exactamente estas wake words.",
            "ok",
        )

    # ------------------------------------------------------------------
    # Tema y paleta de colores
    # ------------------------------------------------------------------

    def _on_theme_preset_selected(self, _event: Any = None) -> None:
        preset_name = self.theme_preset_var.get()
        preset = THEME_PRESETS.get(preset_name)
        if not preset:
            return
        for attr, val in preset.items():
            if attr in self._theme_vars:
                self._theme_vars[attr].set(val)

    def _sync_theme_swatch(self, attr: str) -> None:
        swatch = self._theme_swatches.get(attr)
        var = self._theme_vars.get(attr)
        if not swatch or not var:
            return
        val = var.get().strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", val):
            try:
                swatch.config(bg=val, highlightbackground=BORDER)
            except Exception:
                pass
        else:
            try:
                swatch.config(highlightbackground=RED)
            except Exception:
                pass

    def _pick_theme_color(self, attr: str) -> None:
        var = self._theme_vars.get(attr)
        if not var:
            return
        initial = var.get().strip() if re.fullmatch(r"#[0-9a-fA-F]{6}", var.get().strip()) else "#f59e0b"
        chosen = colorchooser.askcolor(color=initial, title=f"Elegir color ({attr})", parent=self.root)
        if chosen and chosen[1]:
            var.set(chosen[1].lower())
            self.theme_preset_var.set("Personalizado")

    def _apply_theme_settings(self) -> None:
        t = self.app.config.theme
        t.preset = self.theme_preset_var.get() or "Personalizado"
        for attr, var in self._theme_vars.items():
            val = var.get().strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", val):
                setattr(t, attr, val.lower())
        save_config(self.app.config, self.config_path)
        _apply_theme_palette(t)
        self._load_logo_assets()
        if self._logo_photo is not None and hasattr(self, "header_logo_lbl"):
            self.header_logo_lbl.config(image=self._logo_photo)
        # Actualizar también el acceso directo del Escritorio con el logo del nuevo tema en segundo plano
        shortcuts_script = PROJECT_ROOT / "scripts" / "setup_shortcuts.py"
        if shortcuts_script.exists():
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            threading.Thread(
                target=lambda: subprocess.run(
                    [sys.executable, str(shortcuts_script)],
                    cwd=str(PROJECT_ROOT),
                    capture_output=True,
                    **hidden_subprocess_kwargs(),
                ),
                daemon=True,
            ).start()
        if getattr(self.app, "tray", None) is not None:
            cur_mode = str(getattr(self.app.config.ui, "mandala_mode", "jarvis_ultron") or "jarvis_ultron")
            self.app.tray.reload_theme(t, assistant_name=self.assistant_name, mandala_mode=cur_mode)
        if self._orb is not None:
            self._orb.set_theme(t)
        if self._mandala is not None:
            self._mandala.set_theme(BG_SIDEBAR, ACCENT)
            self._render_mandala_once()
        self._layout_canvas_bubbles()
        self._log_console(f"Tema '{t.preset}' guardado en config.yaml (acento={t.accent}).", "ok")
        if self._ask_rounded_confirm(
            "Aplicar nuevo tema",
            f"Paleta '{t.preset}' guardada.\n¿Deseas reiniciar la ventana ahora para ver los nuevos colores aplicados en toda la interfaz?",
            parent=self.root,
            yes_text="Reiniciar ahora",
            no_text="Más tarde",
        ):
            self._restart_jarvis()

    def _reset_theme_default(self) -> None:
        self.theme_preset_var.set("Ámbar Mandala")
        self._on_theme_preset_selected()
        self._apply_theme_settings()

    def _apply_model_settings(self) -> None:
        try:
            cfg = self.app.config.llm
            old_model = cfg.model
            new_model = self.model_var.get().strip() or cfg.model

            installed_names = {m.get("name", "") for m in self._installed_models}
            if installed_names and not any(n == new_model or n.startswith(f"{new_model}:") for n in installed_names):
                self._open_model_manager_dialog(prefill_model=new_model)
                return

            cfg.model = new_model
            cfg.temperature = float(self.temp_var.get())
            cfg.num_ctx = max(1024, int(self.ctx_var.get()))
            cfg.num_predict = max(64, int(self.predict_var.get()))
            cfg.max_agent_steps = max(1, int(self.steps_var.get()))
            ka = self.keep_alive_var.get().strip()
            cfg.keep_alive = int(ka) if ka.isdigit() else (ka or "90s")
            cfg.base_url = self.base_url_var.get().strip() or cfg.base_url
            cfg.think = bool(self.think_var.get())
            cfg.warmup_on_start = bool(self.warmup_var.get())

            self.app.llm.reload_client()
            save_config(self.app.config, self.config_path)

            self._apply_window_identity()
            self.model_pill.config(text=f"⬡ {cfg.model}")
            self._log_console(
                f"Configuración de modelo guardada: {cfg.model} (temp={cfg.temperature:.2f}, ctx={cfg.num_ctx}, think={cfg.think})",
                "ok",
            )
            self._refresh_capabilities_async(cfg.model)
            if new_model != old_model and self._running_models:
                if self._ask_rounded_confirm(
                    "Liberar modelo anterior",
                    f"Cambiaste de '{old_model}' a '{new_model}'.\n¿Descargar '{old_model}' de la VRAM ahora?",
                    parent=self.root,
                    yes_text="Sí, liberar VRAM",
                    no_text="No",
                ):
                    threading.Thread(
                        target=lambda: (self.app.llm.unload_vram(old_model), self._refresh_status_async()), daemon=True
                    ).start()
                    return
            self._refresh_all_async()
        except Exception as exc:
            messagebox.showerror("Error en configuración", str(exc), parent=self.root)

    def _save_voice_toggles_quick(self) -> None:
        self.app.config.voice.tts.character_fx = bool(self.char_fx_var.get())
        self.app.config.voice.tts.auto_level_loudness = bool(self.auto_level_var.get())
        self.app.config.voice.wake_word.continuous_followup = bool(self.cont_follow_var.get())
        self.app.config.voice.wake_word.use_silero_vad = bool(self.silero_vad_var.get())
        self.app.config.voice.wake_word.barge_in_enabled = bool(self.barge_in_var.get())
        if hasattr(self, "acoustic_tpl_var"):
            self.app.config.voice.wake_word.use_acoustic_templates = bool(self.acoustic_tpl_var.get())
        if self.app.tts is not None:
            self.app.tts.config = self.app.config.voice.tts
        save_config(self.app.config, self.config_path)
        self._log_console(
            f"✓ Ajustes de voz guardados: fx={self.app.config.voice.tts.character_fx} | "
            f"leveler={self.app.config.voice.tts.auto_level_loudness} | "
            f"silero_vad={self.app.config.voice.wake_word.use_silero_vad} | "
            f"barge_in={self.app.config.voice.wake_word.barge_in_enabled} | "
            f"continua={self.app.config.voice.wake_word.continuous_followup}",
            "ok",
        )

    def _apply_character_voice_preset(self) -> None:
        lbl = self.char_preset_var.get()
        ckey = self._char_label_to_key.get(lbl, "char_jarvis")
        preset = CHARACTER_PRESETS[ckey]
        v = self.app.config.voice
        use_rvc = is_character_rvc_ready(preset.key)
        target_eng = "rvc" if use_rvc else "kokoro"
        v.tts.engine = target_eng
        v.tts.rvc_voice = preset.key
        v.tts.kokoro_voice = preset.key
        v.tts.kokoro_speed = preset.default_speed
        v.tts.edge_voice = preset.edge_voice
        self.tts_engine_var.set(target_eng)
        self.kokoro_speed_var.set(preset.default_speed)
        self._refresh_voice_key_options()

        if self.char_sync_id_var.get():
            # Conservar las wake words personalizadas del usuario (ej. 'emerge', 'enciende', 'actívate')
            # reemplazando solo las wake words propias del personaje anterior por las del nuevo personaje.
            all_preset_kws = {
                w.strip().lower()
                for pr in CHARACTER_PRESETS.values()
                for w in (pr.wake_words or ())
            }
            cur_kws = [k.strip().lower() for k in self.wake_words_var.get().split(",") if k.strip()]
            custom_extra = [k for k in cur_kws if k not in all_preset_kws]
            merged_kws = list(dict.fromkeys([w.strip().lower() for w in preset.wake_words] + custom_extra))
            self.name_var.set(preset.character_name)
            self.wake_words_var.set(", ".join(merged_kws))
            self._apply_identity_settings()

        if self.app.tts is not None:
            self.app.tts.config = v.tts
            self.app.tts.reset_engine()
        save_config(self.app.config, self.config_path)
        mode_tag = "RVC v2 Actor Real 40/48 kHz · 100% local" if use_rvc else "Kokoro ONNX 24 kHz"
        self._log_console(f"★ Voz de personaje activada: {preset.display_name} ({mode_tag}).", "ok" if use_rvc else "warn")
        if not use_rvc:
            try:
                from jarvis.voice.rvc_engine import explain_rvc_missing

                faltan = explain_rvc_missing(preset.key)
                if faltan:
                    self._log_console(
                        "⚠ RVC v2 no está listo en este equipo; falta: "
                        + ", ".join(faltan)
                        + ". Instálalo en '+ Instalar voces en 1 clic…'.",
                        "warn",
                    )
            except Exception:
                pass

    def _test_selected_character_async(self) -> None:
        self._apply_character_voice_preset()
        lbl = self.char_preset_var.get()
        ckey = self._char_label_to_key.get(lbl, "char_jarvis")
        preset = CHARACTER_PRESETS[ckey]
        self._log_console(f"▶ Probando personaje: {preset.display_name}...", "info")
        threading.Thread(
            target=lambda: self._speak_text_worker(preset.sample_quote),
            daemon=True,
        ).start()

    def _toggle_adhd_focus_ui(self) -> None:
        on = bool(self.adhd_var.get())
        self.app.config.ui.adhd_focus_mode = on
        save_config(self.app.config, self.config_path)
        self._log_console(
            f"✓ Modo Enfoque / TDAH (Un paso a la vez): {'ACTIVADO' if on else 'desactivado'}.",
            "ok",
        )

    def _open_phone_link_dialog(self) -> None:
        """Vinculación criptográfica de teléfono + HUD Móvil local en Wi-Fi / Tailscale (estilo OpenUltron phone_link)."""
        win = _DarkModal(self.root, f"Vincular Mi Teléfono — HUD Móvil Local ({self.assistant_name})", width=680, height=470)
        hdr_rc = _RoundedCard(win, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=2)
        hdr_rc.pack(side=tk.TOP, fill=tk.X, padx=16, pady=(12, 0))
        hdr = hdr_rc.body
        tk.Label(hdr, text="📱 Vincular Teléfono — HUD Móvil Web 100% Privado", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=14, pady=(8, 2)
        )
        tk.Label(
            hdr,
            text="Controla tu asistente por voz o chat desde tu móvil en la misma red Wi-Fi o Tailscale. Cero nube: exige clave criptográfica de 256 bits.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(0, 8))

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(4, 12))
        st_lbl = tk.Label(foot, text="", bg=BG_CANVAS, fg=FG_SECONDARY, font=("Segoe UI", 8), anchor="w")
        st_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(foot, "Cerrar", win.close_animated).pack(side=tk.RIGHT)

        body_rc = _RoundedCard(win, bg=BG_SURFACE, parent_bg=BG_CANVAS, border_color=BORDER, radius=12, pad=4, expand_height=True)
        body_rc.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)
        body = body_rc.body

        pl_var = tk.BooleanVar(value=bool(getattr(self.app.config.api_server, "phone_link_enabled", False)))
        url_wrap, url_box = self._make_scrollable_text(body, bg=BG_INPUT, fg=ACCENT_TEXT, font=("Consolas", 9), padx=10, pady=8, height=8)

        def _refresh_links() -> str:
            port = int(self.app.config.api_server.port or 8765)
            key = get_phone_pairing_key(port=port)
            ips = detect_lan_ips()
            lines = []
            if not pl_var.get() or not key:
                lines.append("Estado: Vinculación móvil DESACTIVADA (servidor restringido a 127.0.0.1 loopback).")
                lines.append("\nPulsa '🔑 Generar clave y activar HUD Móvil' para obtener tu enlace privado.")
            else:
                lines.append(f"Estado: ACTIVO en puerto {port} (protegido con data/phone_pair.key)\n")
                lines.append("Abre cualquiera de estos enlaces en el navegador de tu teléfono (misma Wi-Fi / Tailscale):")
                for ip in (ips or ["<IP_LOCAL_DE_TU_PC>"]):
                    lines.append(f"  http://{ip}:{port}/hud?key={key}")
                lines.append(f"\nPrueba local en este PC:\n  http://127.0.0.1:{port}/hud?key={key}")
            txt = "\n".join(lines)
            url_box.config(state=tk.NORMAL)
            url_box.delete("1.0", tk.END)
            url_box.insert("1.0", txt)
            url_box.config(state=tk.DISABLED)
            return txt

        def _pair_now() -> None:
            try:
                self.app.config.api_server.port = max(1024, min(65535, int(self.api_port_var.get().strip())))
            except ValueError:
                pass
            key = create_or_rotate_phone_key(port=self.app.config.api_server.port)
            pl_var.set(True)
            cfg = self.app.config.api_server
            cfg.enabled = True
            cfg.phone_link_enabled = True
            self.api_toggle_var.set(True)
            save_config(self.app.config, self.config_path)
            self.app.stop_api_server()
            ok, msg = self.app.start_api_server()
            self.api_status_lbl.config(text=f"ON+Móvil :{cfg.port}" if ok else "Error", fg=GREEN if ok else RED)
            _refresh_links()
            ips = detect_lan_ips()
            if ips:
                first_url = f"http://{ips[0]}:{cfg.port}/hud?key={key}"
                self.root.clipboard_clear()
                self.root.clipboard_append(first_url)
                st_lbl.config(text="✓ Clave creada y enlace copiado al portapapeles.", fg=GREEN)
            else:
                st_lbl.config(text=f"✓ HUD Móvil activo ({msg}).", fg=GREEN)

        def _unpair_all() -> None:
            unpair_all_phones(port=self.app.config.api_server.port)
            pl_var.set(False)
            cfg = self.app.config.api_server
            cfg.phone_link_enabled = False
            cfg.host = "127.0.0.1"
            save_config(self.app.config, self.config_path)
            self.app.stop_api_server()
            if cfg.enabled:
                ok, _ = self.app.start_api_server()
                self.api_status_lbl.config(text=f"ON :{cfg.port}" if ok else "Inactivo", fg=GREEN if ok else FG_MUTED)
            _refresh_links()
            st_lbl.config(text="🔒 Todos los teléfonos desvinculados (clave revocada).", fg=ACCENT_TEXT)

        top_btns = tk.Frame(body, bg=BG_SURFACE)
        top_btns.pack(fill=tk.X, padx=10, pady=(10, 8))
        self._make_primary_btn(top_btns, "🔑 Generar clave y activar HUD Móvil", _pair_now, padx=10, pady=5).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(
            top_btns,
            "🔒 Desvincular todos los teléfonos",
            _unpair_all,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            padx=10,
            pady=5,
        ).pack(side=tk.RIGHT)
        url_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        _refresh_links()

    def _apply_voice_settings(self) -> None:
        try:
            v = self.app.config.voice
            eng = (self.tts_engine_var.get() or "kokoro").strip().lower()
            v.tts.engine = eng
            key = self.voice_key_var.get().strip()
            if eng == "rvc":
                clean_k = key.split(" — ", 1)[0].strip() if " — " in key else (key or "char_jarvis")
                v.tts.rvc_voice = clean_k
                if clean_k in CHARACTER_PRESETS:
                    v.tts.kokoro_voice = clean_k
            elif eng == "kokoro":
                clean_k = key.split(" — ", 1)[0].strip() if " — " in key else (key or "char_jarvis")
                v.tts.kokoro_voice = clean_k
                if not self.app.config.resolve_path(v.tts.kokoro_model).exists():
                    self._open_voice_manager_dialog()
                    return
            elif eng == "piper":
                if key:
                    v.tts.voice_model = key
                    v.tts.voice_config = f"{key}.json"
                if not self.app.config.resolve_path(v.tts.voice_model).exists():
                    self._open_voice_manager_dialog()
                    return
            elif eng == "sapi":
                v.tts.sapi_voice = "" if key.startswith("(") else key
            elif eng == "edge":
                v.tts.edge_voice = key or "es-MX-JorgeNeural"
            elif eng == "elevenlabs":
                v.tts.elevenlabs_voice_id = key or "JBFqnCBsd6RMkjVDRZzb"
                el_env = getattr(v.tts, "elevenlabs_api_key_env", "JARVIS_ELEVENLABS_API_KEY") or "JARVIS_ELEVENLABS_API_KEY"
                if not os.environ.get(el_env, "").strip():
                    self._log_console(
                        f"⚠ ElevenLabs requiere la variable de entorno '{el_env}' (vacía). "
                        f"Mientras tanto usará tu voz local de respaldo. En PowerShell: setx {el_env} \"TU_CLAVE\"",
                        "warn",
                    )
            elif eng == "openai_tts":
                v.tts.openai_tts_voice = key or "onyx"
                from jarvis.core.engine import is_local_url

                oa_url = (getattr(v.tts, "openai_tts_base_url", "") or "https://api.openai.com/v1").strip()
                oa_env = getattr(v.tts, "openai_tts_api_key_env", "JARVIS_OPENAI_API_KEY") or "JARVIS_OPENAI_API_KEY"
                if not is_local_url(oa_url) and not os.environ.get(oa_env, "").strip():
                    self._log_console(
                        f"⚠ openai_tts ({oa_url}) requiere la variable '{oa_env}' (vacía). "
                        f"Mientras tanto usará tu voz local de respaldo. En PowerShell: setx {oa_env} \"TU_CLAVE\"",
                        "warn",
                    )
            elif eng == "clone":
                if not key or key.startswith("(") or not self.app.config.resolve_path(key).exists():
                    self._open_voice_clone_dialog()
                    return
                v.tts.clone_ref_wav = key

            v.tts.kokoro_speed = float(self.kokoro_speed_var.get())
            v.tts.volume = float(self.tts_vol_var.get())
            v.tts.character_fx = bool(self.char_fx_var.get())
            v.tts.auto_level_loudness = bool(self.auto_level_var.get())
            v.wake_word.continuous_followup = bool(self.cont_follow_var.get())
            v.wake_word.use_silero_vad = bool(self.silero_vad_var.get())
            v.wake_word.barge_in_enabled = bool(self.barge_in_var.get())
            if hasattr(self, "acoustic_tpl_var"):
                v.wake_word.use_acoustic_templates = bool(self.acoustic_tpl_var.get())
            if hasattr(self, "stt_model_var"):
                old_stt_pair = (v.stt.model_size, getattr(v.stt, "wake_model_size", "base"))
                v.stt.model_size = self.stt_model_var.get().strip() or "small"
                v.stt.wake_model_size = self.stt_wake_model_var.get().strip() or "base"
                raw_hw = [w.strip() for w in self.stt_hotwords_var.get().split(",") if w.strip()]
                v.stt.custom_hotwords = raw_hw
                if self.app.stt is not None:
                    self.app.stt.config = v.stt
                    if (v.stt.model_size, v.stt.wake_model_size) != old_stt_pair:
                        self.app.stt.unload()

            mic_sel = self.mic_combo_var.get()
            v.input_device = None if not mic_sel or mic_sel.startswith("Predeterminado") else int(mic_sel.split("]", 1)[0].lstrip("["))
            spk_sel = self.spk_combo_var.get()
            v.output_device = None if not spk_sel or spk_sel.startswith("Predeterminado") else int(spk_sel.split("]", 1)[0].lstrip("["))

            if self.app.tts is not None:
                self.app.tts.config = v.tts
                self.app.tts.output_device = v.output_device
                self.app.tts.reset_engine()

            save_config(self.app.config, self.config_path)
            self._log_console(
                f"Voz guardada: motor={eng}, voz={key.split(' — ', 1)[0]}, vel={v.tts.kokoro_speed:.2f}, vol={v.tts.volume:.2f}",
                "ok",
            )
        except Exception as exc:
            messagebox.showerror("Error en voz", str(exc), parent=self.root)

    def _test_voice_async(self) -> None:
        self._apply_voice_settings()
        self._log_console("Probando voz actual...", "info")
        name = self.assistant_name
        ckey = infer_active_character_key(
            (
                self.app.config.voice.tts.rvc_voice
                if self.app.config.voice.tts.engine == "rvc"
                else (
                    self.app.config.voice.tts.kokoro_voice
                    if self.app.config.voice.tts.engine == "kokoro"
                    else self.app.config.voice.tts.voice_model
                )
            ),
            name,
        )
        sample = CHARACTER_PRESETS[ckey].sample_quote if ckey in CHARACTER_PRESETS else f"Hola, soy {name}. La voz está configurada y lista."
        threading.Thread(
            target=lambda: self._speak_text_worker(sample),
            daemon=True,
        ).start()

    def _refresh_audio_devices(self) -> None:
        try:
            devs = list_audio_devices()
            self._audio_inputs = devs.get("inputs", [])
            self._audio_outputs = devs.get("outputs", [])
            mic_vals = ["Predeterminado del sistema"] + [f"[{d['index']}] {d['name']}" for d in self._audio_inputs]
            spk_vals = ["Predeterminado del sistema"] + [f"[{d['index']}] {d['name']}" for d in self._audio_outputs]
            self.mic_combo["values"] = mic_vals
            self.spk_combo["values"] = spk_vals
            cur_in = self.app.config.voice.input_device
            cur_out = self.app.config.voice.output_device
            self.mic_combo_var.set(
                next((v for v in mic_vals if cur_in is not None and v.startswith(f"[{cur_in}]")), mic_vals[0])
            )
            self.spk_combo_var.set(
                next((v for v in spk_vals if cur_out is not None and v.startswith(f"[{cur_out}]")), spk_vals[0])
            )
        except Exception as exc:
            logger.warning("No se pudieron listar dispositivos de audio: %s", exc)

    def _refresh_models_async(self) -> None:
        def _w() -> None:
            if not self.app.llm.is_server_running():
                self.app.llm.ensure_server_running(wait_seconds=6.0)
            self._enqueue("models", self.app.llm.list_models())

        threading.Thread(target=_w, daemon=True).start()

    def _apply_models_list(self, models: list[dict[str, Any]]) -> None:
        self._installed_models = list(models)
        names = [m["name"] for m in models if m.get("name")]
        if names:
            self.model_combo["values"] = names
            desc = " · ".join(f"{m['name']} ({m['size_gb']} GB)" for m in models[:3])
            self.model_info_lbl.config(text=f"Instalados ({len(names)}): {desc}")
        else:
            self.model_info_lbl.config(text="Sin modelos detectados (¿Ollama iniciado?)")

    def _test_ollama_async(self) -> None:
        def worker() -> None:
            ok = self.app.llm.ensure_server_running(wait_seconds=5.0)
            models = self.app.llm.list_models() if ok else []
            self._enqueue("models", models)
            if ok:
                self._enqueue("console", ("ok", f"Ollama conectado ({len(models)} modelo(s) instalados)."))
            else:
                self._enqueue("console", ("err", f"No pude conectar con Ollama en {self.app.config.llm.base_url}"))

        threading.Thread(target=worker, daemon=True).start()

    def _warmup_async(self) -> None:
        self._log_console(f"Precalentando {self.app.config.llm.model} en VRAM...", "info")
        threading.Thread(
            target=lambda: (
                self._enqueue(
                    "console",
                    ("ok", "Modelo precalentado en VRAM.") if self.app.llm.warmup() else ("err", "No se pudo precalentar."),
                ),
                self._refresh_status_async(),
            ),
            daemon=True,
        ).start()

    def _release_vram_async(self) -> None:
        self._log_console("Cerrando modelo de VRAM (0 MB)...", "warn")

        def worker() -> None:
            count = self.app.llm.unload_all_models()
            self._enqueue(
                "console",
                ("ok", f"VRAM liberada ({count} modelo(s) descargado(s)).") if count else ("info", "No había modelos en VRAM."),
            )
            self._refresh_status_async()

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_status_async(self) -> None:
        def worker() -> None:
            ollama_ok = self.app.llm.is_server_running()
            running = self.app.llm.get_running_models() if ollama_ok else []
            vram_res = self.app._get_vram_status()
            vram_text = "VRAM: N/D"
            gpu_line = "GPU: N/D"
            if vram_res.ok and isinstance(vram_res.output, dict):
                used = vram_res.output.get("vram_used", "")
                total = vram_res.output.get("vram_total", "")
                vram_text = f"VRAM: {used} / {total}"
                gpu_line = f"{vram_res.output.get('gpu', 'GPU')}: {used} / {total}"
            running_str = (
                "\n".join(f"  • {m['name']} ({m['vram_gb']} GB)" for m in running) if running else "  (Ninguno cargado)"
            )
            mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
            dump = (
                f"Asistente: {self.assistant_name}\n"
                f"Ollama: {'ACTIVO' if ollama_ok else 'INACTIVO'}\n"
                f"{gpu_line}\n"
                f"En VRAM:\n{running_str}\n"
                f"Herramientas: {len(self.app.registry.list_names())}\n"
                f"Skills: {self.app.skills.count()} ({len(self.app.skills.active_skills)} activas)\n"
                f"Servidores MCP: {mcp_count}\n"
                f"Historial: {len(self.app.agent.history) // 2} turnos"
            )
            self._enqueue("status_pills", (ollama_ok, vram_text, dump, running))

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_all_async(self) -> None:
        self._refresh_models_async()
        self._refresh_capabilities_async()
        self._refresh_status_async()
        self._refresh_audio_devices()
        self._refresh_gems()
        self.app.skills.refresh()
        self.skills_count_lbl.config(text=f"Skills ({self.app.skills.count()}):")
        self.footer_right.config(
            text=f"Skills: {self.app.skills.count()}  •  Herramientas: {len(self.app.registry.list_names())}"
        )
        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self.mcp_summary_lbl.config(text=f"{mcp_count} servidor(es) MCP • {self.app.skills.count()} skills")
        self._filter_skills_list()

    def _refresh_gems(self) -> None:
        self._gem_items = self.app.memory._list_gem_names()
        values = [f"(Ninguno — {self.assistant_name} general)"] + [f"{g['title']} [{g['id']}]" for g in self._gem_items]
        self.gem_combo["values"] = values
        active = self.app.memory.active_gem_name
        if not active:
            self.gem_var.set(values[0])
        else:
            match = next((v for v in values if v.endswith(f"[{active}]")), values[0])
            self.gem_var.set(match)

    def _on_select_gem(self, _event: Any = None) -> None:
        val = self.gem_var.get()
        if val.startswith("(Ninguno"):
            self.app.memory.deactivate_gem()
            self._log_console("Gem desactivado. Modo general.", "info")
            return
        gem_id = val.rsplit("[", 1)[-1].rstrip("]")
        res = self.app.memory.activate_gem(gem_id)
        self._log_console(str(res.output), "ok")

    def _filter_skills_list(self) -> None:
        q = self.skill_search_var.get().strip().lower()
        self._skill_items = []
        self.skills_listbox.delete(0, tk.END)
        for s in self.app.skills.all_skills():
            if q and q not in s.name.lower() and q not in s.description.lower() and q not in s.source.lower():
                continue
            active = s.skill_id in self.app.skills.active_skills or s.name in self.app.skills.active_skills
            badge = "★" if active else "·"
            self.skills_listbox.insert(tk.END, f" {badge} {s.name}  ({s.source})")
            self._skill_items.append(s.to_dict())

    def _get_selected_skill(self) -> Optional[dict[str, Any]]:
        sel = self.skills_listbox.curselection()
        if not sel:
            return None
        idx = sel[0]
        return self._skill_items[idx] if 0 <= idx < len(self._skill_items) else None

    def _toggle_selected_skill(self) -> None:
        if not self._current_caps.tools:
            self._log_console("Skills no disponibles: el modelo actual no soporta 🛠 Tools.", "warn")
            return
        item = self._get_selected_skill()
        if not item:
            return
        sid = item["id"]
        if sid in self.app.skills.active_skills or item["name"] in self.app.skills.active_skills:
            res = self.app.skills.deactivate_skill(sid)
        else:
            res = self.app.skills.activate_skill(sid)
        save_config(self.app.config, self.config_path)
        self._log_console(str(res.output), "ok")
        self._filter_skills_list()
        self._refresh_status_async()

    def _view_selected_skill(self) -> None:
        item = self._get_selected_skill()
        if not item:
            return
        res = self.app.skills.read_skill(item["id"], max_chars=20000)
        if not res.ok:
            messagebox.showerror("Error", str(res.output), parent=self.root)
            return
        win = _DarkModal(self.root, f"Skill — {item['name']} ({item['source']})", width=760, height=560)
        wrap, txt = self._make_scrollable_text(win, bg=BG_SURFACE, fg=FG_PRIMARY, font=("Consolas", 9), padx=14, pady=12)
        wrap.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        txt.config(state=tk.NORMAL)
        txt.insert("1.0", res.output.get("content", ""))
        txt.config(state=tk.DISABLED)

    def _refresh_skills(self) -> None:
        n = self.app.skills.refresh()
        self.skills_count_lbl.config(text=f"Skills ({n}):")
        self._filter_skills_list()
        self._log_console(f"Skills refrescadas: {n} encontradas.", "ok")

    def _toggle_autostart(self) -> None:
        set_autostart(bool(self.autostart_var.get()))
        self._log_console(
            "Inicio automático con Windows activado." if self.autostart_var.get() else "Inicio automático desactivado.",
            "info",
        )

    def _open_fast_edge(self) -> None:
        bat = PROJECT_ROOT / "start_edge_jarvis.bat"
        if bat.exists():
            subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000)
        else:
            self.app._open_browser_for_login()

    def _open_logs(self) -> None:
        log_path = self.app.config.resolve_path(self.app.config.logging.file)
        if log_path.exists():
            os.startfile(str(log_path))  # type: ignore[attr-defined]
        else:
            os.startfile(str(log_path.parent))  # type: ignore[attr-defined]

    def _on_combobox_wheel_passthrough(self, event: tk.Event) -> str:
        """Bloquea cambios accidentales en Combobox al usar la rueda y reenvía el scroll (soporta touchpad de precisión)."""
        w = event.widget
        p = w.master if w is not None else None
        while p is not None:
            if isinstance(p, tk.Canvas) and not isinstance(p, _RoundedCard) and p.cget("yscrollcommand"):
                try:
                    d = int(getattr(event, "delta", 0) or 0)
                    if d != 0:
                        steps = int(-d / 120) if abs(d) >= 120 else (-1 if d > 0 else 1)
                        p.yview_scroll(steps, "units")
                except Exception:
                    pass
                break
            p = getattr(p, "master", None)
        return "break"

    def _jump_to_system_ui_switcher(self) -> None:
        if not self._panel_visible:
            self._toggle_panel()
        if hasattr(self, "notebook") and hasattr(self, "tab_sys"):
            try:
                self.notebook.select(self.tab_sys)
            except Exception:
                pass

    def _apply_ui_engine_and_restart(self) -> None:
        chosen = (self.ui_engine_var.get() or "tkinter").strip().lower()
        if chosen not in ("tkinter", "native"):
            chosen = "tkinter"
        if chosen == "native":
            exe = PROJECT_ROOT / "bin" / "AsistenteIALocal-UI.exe"
            if not exe.exists():
                self._log_console("Descargando interfaz nativa Rust (native-ui-v1)...", "info")
                try:
                    from jarvis.core.updater import sync_native_ui_binary

                    ok, msg = sync_native_ui_binary(timeout=45.0)
                    if not ok:
                        messagebox.showerror(
                            "Error descargando Rust nativo",
                            f"No se pudo descargar AsistenteIALocal-UI.exe:\n{msg}",
                            parent=self.root,
                        )
                        return
                except Exception as exc:
                    messagebox.showerror("Error descargando Rust nativo", str(exc), parent=self.root)
                    return
        self.app.config.ui.engine = chosen
        save_config(self.app.config, self.config_path)
        self._log_console(f"Motor UI cambiado a '{chosen}'. Reiniciando...", "ok")
        self._restart_jarvis()

    def _restart_jarvis(self) -> None:
        self._log_console(f"Reiniciando Asistente de IA Local ({self.assistant_name})...", "warn")
        try:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            try:
                from run_jarvis import release_instance_mutexes

                release_instance_mutexes()
            except Exception:
                pass
            my_pid = os.getpid()
            py = sys.executable
            script = str(PROJECT_ROOT / "run_jarvis.py")
            cfg_arg = f' --config "{self.config_path}"' if self.config_path else ""
            ps_relaunch = (
                f"Wait-Process -Id {my_pid} -Timeout 35 -ErrorAction SilentlyContinue; "
                f"Start-Sleep -Milliseconds 350; "
                f"Start-Process -FilePath '{py}' -ArgumentList '\"{script}\" --chat{cfg_arg}' -WorkingDirectory '{PROJECT_ROOT}'"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_relaunch],
                cwd=str(PROJECT_ROOT),
                **hidden_subprocess_kwargs(),
            )
        except Exception as exc:
            messagebox.showerror("Error al reiniciar", str(exc), parent=self.root)
            return
        self._force_quitting = True
        self._on_close()

    def show_window(self) -> None:
        """Trae al frente la ventana unificada en <50 ms desde la bandeja o atajo global (hilo seguro)."""

        def _restore() -> None:
            if not self.root.winfo_exists():
                return
            self.root.deiconify()
            if str(getattr(self.app.config.ui, "window_state", "normal")).lower() == "zoomed":
                try:
                    self.root.state("zoomed")
                except Exception:
                    pass
            self.root.lift()
            self.root.focus_force()
            self.root.after(40, self._apply_saved_sash_positions)
            self._render_mandala_once()

        self._enqueue("call", _restore)

    def request_cancel(self) -> None:
        """Propaga cancelación al hilo UI desde atajos/bandeja del mismo proceso (hilo seguro)."""
        self._enqueue("call", self._cancel_operation)

    def force_quit(self) -> None:
        """Cierra definitivamente la instancia unificada (panel + voz 24/7 + bandeja)."""
        self._force_quitting = True
        self._enqueue("call", self._on_close)

    def _on_close(self) -> None:
        # Guardar siempre tamaño/posición/estado de ventana y tamaños de panel y consola antes de ocultar o cerrar
        self._save_window_layout_now()
        # En modo unificado, pulsar 'X' oculta el panel a la bandeja (0.0% CPU gráfico) sin apagar la voz 24/7.
        if self.unified_mode and not self._force_quitting:
            try:
                self.root.withdraw()
                if self._mandala is not None:
                    self._mandala.clear()
                self._log_console("Panel minimizado a la bandeja 24/7 (0% CPU gráfico).", "info")
                return
            except Exception:
                pass
        if self._model_pull_cancel_ev is not None:
            self._model_pull_cancel_ev.set()
        if self._studio_log_handler is not None:
            try:
                logging.getLogger().removeHandler(self._studio_log_handler)
                self._studio_log_handler.close()
            except Exception:
                pass
            self._studio_log_handler = None
        if hasattr(self.app, "voice_transcript_cb"):
            self.app.voice_transcript_cb = None
        for job_attr in (
            "_mandala_job",
            "_stream_flush_job",
            "_chat_wrap_job",
            "_layout_save_job",
            "_resp_layout_job",
        ):
            job = getattr(self, job_attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, job_attr, None)
        if getattr(self, "_pilot_hud", None) is not None and self._pilot_hud is not None:
            self._pilot_hud.destroy()
        if self._orb is not None:
            self._orb.hide()
        if self._hotkeys is not None:
            self._hotkeys.stop()
        if self._dnd_target is not None:
            self._dnd_target.uninstall()
        try:
            self.app.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        try:
            self.root.attributes("-alpha", 0.0)
            _apply_dark_titlebar(self.root)
            t0 = time.monotonic()

            def _fade_in() -> None:
                if not self.root.winfo_exists():
                    return
                t = min(1.0, (time.monotonic() - t0) / 0.22)
                ease = 1.0 - (1.0 - t) ** 3
                self.root.attributes("-alpha", round(ease, 3))
                if t < 1.0:
                    self.root.after(12, _fade_in)
                else:
                    _apply_dark_titlebar(self.root)

            self.root.after(20, _fade_in)
        except Exception:
            pass
        self.root.mainloop()
