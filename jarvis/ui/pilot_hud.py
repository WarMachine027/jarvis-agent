"""Cápsula HUD flotante para Modo Piloto + Parada de emergencia física (Esc×2 o mover el ratón) + Vuelo suave del cursor.

Inspirado en `pilot_pill.py`, `cursor_render.py` y `_Stop` de OpenUltron (Apache 2.0):
- Renderiza con PIL (supersampling 3x) una cápsula translúcida click-through arriba en pantalla
  con retícula giratoria, contador de paso, acción actual, cronómetro y etiqueta `ESC×2`.
- Detecta `Esc` pulsado 2 veces en <1 s o movimiento físico del ratón del usuario (>65 px respecto
  a la última posición dejada por la IA) para cancelar al instante cualquier automatización de escritorio.
"""

from __future__ import annotations

import ctypes
import logging
import math
import threading
import time
import tkinter as tk
from typing import Callable, Optional

import pyautogui
from PIL import Image, ImageDraw, ImageFont, ImageTk

logger = logging.getLogger(__name__)

TRANSPARENT_KEY_HEX = "#010203"
TRANSPARENT_KEY_RGB = (1, 2, 3)
PILL_W, PILL_H = 450, 42
MOUSE_TAKEOVER_PX = 68


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (245, 158, 11)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def _load_font(names: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_pilot_pill_frame(
    *,
    status: str,
    step: int,
    elapsed_sec: float,
    tick: int,
    accent_hex: str = "#f59e0b",
    state_kind: str = "busy",  # "busy" | "done" | "halt"
) -> Image.Image:
    """Dibuja un fotograma de la cápsula Pilot con supersampling 3x para bordes suaves sin dientes."""
    ss = 3
    w, h = PILL_W * ss, PILL_H * ss
    if state_kind == "done":
        acc = (46, 229, 157)
    elif state_kind == "halt":
        acc = (255, 176, 46)
    else:
        acc = _hex_to_rgb(accent_hex)
    working = state_kind == "busy"

    img = Image.new("RGB", (w, h), TRANSPARENT_KEY_RGB)
    grad = Image.new("RGB", (1, h))
    for y in range(h):
        grad.putpixel((0, y), _mix((22, 26, 34), (9, 11, 16), y / max(1, h)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=255)
    img.paste(grad.resize((w, h)), (0, 0), mask)

    d = ImageDraw.Draw(img)
    u = float(ss)
    rim = _mix((42, 46, 56), acc, 0.85 if working else 0.55)
    d.rounded_rectangle(
        (round(u * 0.6), round(u * 0.6), round(w - u * 1.6), round(h - u * 1.6)),
        radius=h // 2,
        outline=rim,
        width=max(2, round(u * 1.2)),
    )

    # Retícula giratoria a la izquierda
    cx, cy, r = 23 * u, h / 2.0, 10.5 * u
    spin = (tick * 12) % 360 if working else 0
    for q in range(4):
        a0 = spin + q * 90 + 15
        d.arc((cx - r, cy - r, cx + r, cy + r), a0, a0 + 60, fill=acc, width=max(2, round(u * 1.6)))
    pulse = 0.5 + 0.5 * math.sin(tick * (0.8 if working else 0.25))
    core = r * (0.22 + 0.10 * pulse)
    d.ellipse((cx - core, cy - core, cx + core, cy + core), fill=acc)

    f_title = _load_font(("segoeuib.ttf", "arialbd.ttf"), round(11 * ss))
    f_mono = _load_font(("CascadiaMono.ttf", "consola.ttf", "segoeui.ttf"), round(11 * ss))
    f_small = _load_font(("CascadiaMono.ttf", "consola.ttf"), round(8.5 * ss))

    x = 42 * u
    d.text((x, cy), "PILOTO", font=f_title, fill=(242, 245, 250), anchor="lm")
    x += d.textlength("PILOTO", font=f_title) + 9 * u
    d.line((x, cy - 8 * u, x, cy + 8 * u), fill=(48, 53, 66), width=max(1, round(u)))
    x += 10 * u

    right = w - 18 * u
    if elapsed_sec > 0:
        t_str = f"{elapsed_sec:4.1f}s"
        d.text((right, cy), t_str, font=f_mono, fill=(145, 154, 170), anchor="rm")
        right -= d.textlength(t_str, font=f_mono) + 9 * u

    if working:
        badge = "ESC×2"
        bw = d.textlength(badge, font=f_small) + 10 * u
        d.rounded_rectangle(
            (right - bw, cy - 7.5 * u, right, cy + 7.5 * u),
            radius=round(4 * u),
            outline=(60, 66, 78),
            width=max(1, round(u)),
        )
        d.text((right - bw / 2, cy), badge, font=f_small, fill=(130, 138, 152), anchor="mm")
        right -= bw + 9 * u

    if step > 0:
        s_str = f"{step:02d}"
        d.text((x, cy), s_str, font=f_mono, fill=acc, anchor="lm")
        x += d.textlength(s_str, font=f_mono) + 8 * u

    txt = (status or "Listo").strip()
    max_w = max(30.0, right - x)
    while txt and len(txt) > 3 and d.textlength(txt, font=f_mono) > max_w:
        txt = txt[:-2] + "…"
    d.text((x, cy), txt, font=f_mono, fill=(210, 216, 226), anchor="lm")

    return img.resize((PILL_W, PILL_H), Image.Resampling.LANCZOS)


def _get_cursor_pos() -> tuple[int, int]:
    pt = (ctypes.c_long * 2)()
    ctypes.windll.user32.GetCursorPos(pt)
    return int(pt[0]), int(pt[1])


class PilotSafetyMonitor:
    """Parada de emergencia física en Windows: Esc×2 en <1s o tomar el ratón detiene el agente."""

    def __init__(self, on_stop: Callable[[str], None]) -> None:
        self.on_stop = on_stop
        self.enabled = True
        self._active_desktop_run = False
        self._active_ev = threading.Event()
        self._ai_cursor: Optional[tuple[int, int]] = None
        self._ignore_esc_until: float = 0.0
        self._ignore_mouse_until: float = 0.0
        self._stop_thread_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_thread_ev.clear()
        self._thread = threading.Thread(target=self._loop, name="JarvisPilotKillSwitch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_thread_ev.set()
        self._active_desktop_run = False
        self._active_ev.set()

    def begin_desktop_step(self) -> None:
        if not self.enabled:
            return
        self._active_desktop_run = True
        self._ai_cursor = _get_cursor_pos()
        self._active_ev.set()

    def end_desktop_run(self) -> None:
        self._active_desktop_run = False
        self._ai_cursor = None
        self._active_ev.clear()

    def mark_own_esc(self) -> None:
        self._ignore_esc_until = time.monotonic() + 0.35

    def mark_ai_cursor(self, x: int, y: int) -> None:
        self._ai_cursor = (int(x), int(y))
        self._ignore_mouse_until = time.monotonic() + 0.30

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        esc_presses: list[float] = []
        was_down = False
        try:
            user32.GetAsyncKeyState(0x1B)
        except Exception:
            return

        while not self._stop_thread_ev.is_set():
            if not self._active_desktop_run or not self.enabled:
                was_down = False
                esc_presses.clear()
                # Bloqueo real (0.0% CPU en reposo) hasta begin_desktop_step() o stop()
                self._active_ev.wait(timeout=1.0)
                continue

            now = time.monotonic()
            # 1. Vigilar Esc×2
            state = user32.GetAsyncKeyState(0x1B)
            held = bool(state & 0x8000)
            if held and not was_down and now > self._ignore_esc_until:
                esc_presses = [t for t in esc_presses if (now - t) < 1.1] + [now]
                if len(esc_presses) >= 2:
                    esc_presses.clear()
                    self._active_desktop_run = False
                    logger.warning("Parada de emergencia Pilot: el usuario pulsó Esc dos veces.")
                    try:
                        self.on_stop("Parada de emergencia (pulsaste Esc×2)")
                    except Exception:
                        pass
                    continue
            was_down = held

            # 2. Vigilar si el usuario tomó físicamente el ratón
            if self._ai_cursor is not None and now > self._ignore_mouse_until:
                cx, cy = _get_cursor_pos()
                dist = abs(cx - self._ai_cursor[0]) + abs(cy - self._ai_cursor[1])
                if dist > MOUSE_TAKEOVER_PX:
                    self._active_desktop_run = False
                    self._ai_cursor = None
                    logger.warning("Parada de emergencia Pilot: el usuario movió el ratón (%d px).", dist)
                    try:
                        self.on_stop("Parada de emergencia (moviste el ratón)")
                    except Exception:
                        pass
                    continue

            time.sleep(0.03)


# Instancia global compartida con desktop.py para vuelo suave y registro de coordenadas propias
_GLOBAL_MONITOR: Optional[PilotSafetyMonitor] = None


def set_global_pilot_monitor(monitor: Optional[PilotSafetyMonitor]) -> None:
    global _GLOBAL_MONITOR
    _GLOBAL_MONITOR = monitor


def get_global_pilot_monitor() -> Optional[PilotSafetyMonitor]:
    return _GLOBAL_MONITOR


def smooth_move_cursor(target_x: int, target_y: int, duration: float = 0.18) -> None:
    """Desplaza el cursor con una curva suave (tipo OpenUltron flight) sin disparar falso positivo de takeover."""
    mon = _GLOBAL_MONITOR
    x0, y0 = _get_cursor_pos()
    tx, ty = int(target_x), int(target_y)
    dist = math.hypot(tx - x0, ty - y0)
    if dist < 6 or duration <= 0.03:
        if mon:
            mon.mark_ai_cursor(tx, ty)
        pyautogui.moveTo(tx, ty)
        if mon:
            mon.mark_ai_cursor(tx, ty)
        return

    steps = max(5, min(16, int(duration / 0.015)))
    lift = min(75.0, dist / 5.0)
    dt = duration / steps
    for i in range(1, steps + 1):
        if mon is not None and mon.enabled and not mon._active_desktop_run:
            # Parada de emergencia activada durante el vuelo suave
            return
        t = i / steps
        e = 0.5 - 0.5 * math.cos(math.pi * t)
        nx = round(x0 + (tx - x0) * e)
        ny = round(y0 + (ty - y0) * e - lift * math.sin(math.pi * e))
        if mon:
            mon.mark_ai_cursor(nx, ny)
        pyautogui.moveTo(nx, ny)
        time.sleep(dt)
    if mon:
        mon.mark_ai_cursor(tx, ty)


class PilotHudOverlay:
    """Ventana click-through superior que muestra la cápsula PILOTO en vivo durante acciones de escritorio."""

    def __init__(self, root: tk.Misc, accent_hex: str = "#f59e0b") -> None:
        self.root = root
        self.accent_hex = accent_hex
        self.enabled = True
        self._win: Optional[tk.Toplevel] = None
        self._lbl: Optional[tk.Label] = None
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._status = ""
        self._step = 0
        self._kind = "busy"
        self._started_at = 0.0
        self._hide_at = 0.0
        self._tick = 0
        self._anim_job: Optional[str] = None

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=TRANSPARENT_KEY_HEX)
        try:
            win.wm_attributes("-transparentcolor", TRANSPARENT_KEY_HEX)
        except Exception:
            pass

        sw = win.winfo_screenwidth()
        x = max(10, (sw - PILL_W) // 2)
        win.geometry(f"{PILL_W}x{PILL_H}+{x}+14")

        lbl = tk.Label(win, bg=TRANSPARENT_KEY_HEX, bd=0, highlightthickness=0)
        lbl.pack(fill=tk.BOTH, expand=True)
        win.update_idletasks()

        # Hacerla click-through en Win32 para que jamás robe foco ni bloquee clics debajo
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = wintypes.LONG
            user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
            user32.SetWindowLongW.restype = wintypes.LONG
            hwnd = user32.GetParent(wintypes.HWND(win.winfo_id())) or wintypes.HWND(win.winfo_id())
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000
            cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                cur | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            )
        except Exception:
            pass

        self._win = win
        self._lbl = lbl

    def show_step(self, step: int, status: str) -> None:
        if not self.enabled:
            return
        self._ensure_window()
        if self._started_at <= 0.0 or self._kind != "busy":
            self._started_at = time.monotonic()
        self._step = max(1, int(step))
        self._status = status
        self._kind = "busy"
        self._hide_at = 0.0
        if self._win is not None:
            self._win.deiconify()
        if self._anim_job is None:
            self._animate()

    def show_done(self, status: str = "Listo", state_kind: str = "done") -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._status = status
        self._kind = state_kind
        self._hide_at = time.monotonic() + 2.2
        self._win.deiconify()
        if self._anim_job is None:
            self._animate()

    def hide(self) -> None:
        if self._anim_job is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        self._started_at = 0.0
        if self._win is not None and self._win.winfo_exists():
            self._win.withdraw()

    def destroy(self) -> None:
        self.hide()
        if self._win is not None and self._win.winfo_exists():
            self._win.destroy()
        self._win = None

    def _animate(self) -> None:
        self._anim_job = None
        if self._win is None or not self._win.winfo_exists() or self._lbl is None:
            return
        now = time.monotonic()
        if self._hide_at > 0 and now >= self._hide_at:
            self.hide()
            return
        elapsed = max(0.0, now - self._started_at) if self._started_at > 0 else 0.0
        self._tick += 1
        pil_im = render_pilot_pill_frame(
            status=self._status,
            step=self._step,
            elapsed_sec=elapsed,
            tick=self._tick,
            accent_hex=self.accent_hex,
            state_kind=self._kind,
        )
        self._photo = ImageTk.PhotoImage(pil_im)
        self._lbl.configure(image=self._photo)
        self._anim_job = self.root.after(80, self._animate)
