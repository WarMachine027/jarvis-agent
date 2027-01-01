"""Herramientas de control de escritorio (Computer Use) y mensajería verificada en Windows 11.

Mejoras de precisión visual y seguridad:
- `desktop_screenshot` dibuja una cuadrícula numerada en píxeles reales de pantalla (cada 200 px)
  para que Gemma 4 lea coordenadas (x, y) exactas sin errores de escala.
- `whatsapp_open_chat` y `whatsapp_write_message` buscan al contacto, cambian al chat correcto y
  VERIFICAN por UI Automation que el chat abierto realmente pertenece a ese contacto antes de escribir.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import difflib
import hashlib
import logging
import re
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

import mss
import pyautogui
import pyperclip
import win32con
import win32gui
from PIL import Image, ImageDraw, ImageFont

from jarvis.core.redact import is_sensitive_window
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec
from jarvis.tools.windows_apps import _enum_visible_windows, focus_window, open_app
from jarvis.ui.pilot_hud import get_global_pilot_monitor, smooth_move_cursor

logger = logging.getLogger(__name__)

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.08

# --- Pilot Reliability (#494 OpenUltron): Caché OCR por hash perceptual + límite de reintentos en pantalla sin cambios ---
_OCR_CACHE: dict[str, tuple[float, str]] = {}
_OCR_CACHE_TTL_SEC = 45.0
_OCR_CACHE_MAX = 16
_CLICK_RETRY_STATE: dict[str, int] = {}
_LAST_SCREEN_HASH: str = ""
_MAX_SAME_TARGET_RETRIES = 3


def _compute_image_hash(img: Image.Image) -> str:
    """Hash rápido (64×36 escala de grises) para detectar si la pantalla realmente cambió (~0.4 ms)."""
    small = img.convert("L").resize((64, 36), Image.Resampling.BILINEAR)
    return hashlib.blake2b(small.tobytes(), digest_size=12).hexdigest()


def _quick_monitor_hash(monitor: int = 1) -> str:
    try:
        with mss.mss() as sct:
            idx = int(monitor if monitor is not None else 1)
            if idx < 0 or idx >= len(sct.monitors):
                idx = min(max(1, idx), len(sct.monitors) - 1)
            raw = sct.grab(sct.monitors[idx])
            im = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            return _compute_image_hash(im)
    except Exception:
        return ""


def _check_click_retry_guard(target_key: str, screen_hash: str) -> tuple[bool, int]:
    """Permite varios clics si la pantalla cambia; bloquea bucles idénticos (>3) en pantalla sin cambios."""
    global _LAST_SCREEN_HASH
    if screen_hash and screen_hash != _LAST_SCREEN_HASH:
        _CLICK_RETRY_STATE.clear()
        _LAST_SCREEN_HASH = screen_hash
    sig = f"{_norm(target_key)}@{screen_hash}"
    count = _CLICK_RETRY_STATE.get(sig, 0) + 1
    _CLICK_RETRY_STATE[sig] = count
    return count <= _MAX_SAME_TARGET_RETRIES, count


def reset_pilot_action_caches() -> None:
    """Limpia cachés de OCR y contadores de reintento (útil entre turnos/tests)."""
    _OCR_CACHE.clear()
    _CLICK_RETRY_STATE.clear()


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.strip().lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", t).strip()


def _draw_coordinate_grid(
    img: Image.Image,
    orig_w: int,
    orig_h: int,
    step_px: int = 200,
    origin_x: int = 0,
    origin_y: int = 0,
) -> Image.Image:
    """Superpone una cuadrícula sutil con etiquetas en píxeles REALES de escritorio virtual (soporta multimonitor)."""
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    sx = w / float(orig_w)
    sy = h / float(orig_h)

    try:
        font = ImageFont.truetype("segoeui.ttf", 13)
    except Exception:
        font = ImageFont.load_default()

    # Líneas verticales (X real incluyendo offset del monitor)
    for rx in range(step_px, orig_w, step_px):
        ix = int(rx * sx)
        draw.line([(ix, 0), (ix, h)], fill=(255, 60, 60, 95), width=1)
        draw.rectangle([(ix + 2, 2), (ix + 48, 18)], fill=(0, 0, 0, 170))
        draw.text((ix + 4, 3), str(origin_x + rx), fill=(255, 230, 80, 240), font=font)

    # Líneas horizontales (Y real incluyendo offset del monitor)
    for ry in range(step_px, orig_h, step_px):
        iy = int(ry * sy)
        draw.line([(0, iy), (w, iy)], fill=(255, 60, 60, 95), width=1)
        draw.rectangle([(2, iy + 2), (48, iy + 18)], fill=(0, 0, 0, 170))
        draw.text((4, iy + 3), str(origin_y + ry), fill=(255, 230, 80, 240), font=font)

    return Image.alpha_composite(base, overlay).convert("RGB")


def _prune_desktop_screenshots(out_dir: Path, keep: int = 10) -> None:
    try:
        files = sorted(out_dir.glob("screen_*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass


# ---- Ventanas y Mosaico nativo Win32 (OpenUltron #572) ----

class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _get_monitor_work_area(hwnd: int) -> tuple[int, int, int, int]:
    user32 = ctypes.windll.user32
    hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        r = mi.rcWork
        return int(r.left), int(r.top), int(r.right), int(r.bottom)
    return 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def _get_dwm_border_insets(hwnd: int) -> tuple[int, int, int, int]:
    """Compensa el borde invisible de sombra de Windows 11 usando DWMWA_EXTENDED_FRAME_BOUNDS."""
    try:
        win_r = win32gui.GetWindowRect(hwnd)
        ext = wintypes.RECT()
        res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(9),  # DWMWA_EXTENDED_FRAME_BOUNDS
            ctypes.byref(ext),
            ctypes.sizeof(ext),
        )
        if res == 0:
            return (
                ext.left - win_r[0],
                ext.top - win_r[1],
                win_r[2] - ext.right,
                win_r[3] - ext.bottom,
            )
    except Exception:
        pass
    return 0, 0, 0, 0


def _find_window_hwnd(title_or_app: str) -> Optional[int]:
    q = _norm(title_or_app)
    if not q:
        hwnd = win32gui.GetForegroundWindow()
        return int(hwnd) if hwnd else None
    for w in _enum_visible_windows():
        if q in _norm(w["title"]) or q in _norm(w["process"]):
            return int(w["hwnd"])
    return None


def _place_window_in_rect(hwnd: int, left: int, top: int, right: int, bottom: int) -> None:
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    except Exception:
        pass
    il, it, ir, ib = _get_dwm_border_insets(hwnd)
    x = int(left - il)
    y = int(top - it)
    w = max(240, int((right - left) + il + ir))
    h = max(180, int((bottom - top) + it + ib))
    win32gui.SetWindowPos(hwnd, 0, x, y, w, h, win32con.SWP_NOZORDER | win32con.SWP_SHOWWINDOW)


def desktop_tile_window(position: str, title_or_app: str = "") -> ToolResult:
    """Alinea una ventana con precisión al área útil del monitor (left/right/top/bottom/cuadrantes/maximize/center)."""
    hwnd = _find_window_hwnd(title_or_app)
    if not hwnd:
        return ToolResult(ok=False, output=f"No encontré la ventana '{title_or_app or 'activa'}'.")
    pos = (position or "left").strip().lower()
    wl, wt, wr, wb = _get_monitor_work_area(hwnd)
    ww, wh = wr - wl, wb - wt
    mx, my = wl + ww // 2, wt + wh // 2

    if pos in ("maximize", "max", "maximizar"):
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        return ToolResult(ok=True, output=f"Ventana '{win32gui.GetWindowText(hwnd)}' maximizada.")

    rects = {
        "left": (wl, wt, mx, wb),
        "izquierda": (wl, wt, mx, wb),
        "right": (mx, wt, wr, wb),
        "derecha": (mx, wt, wr, wb),
        "top": (wl, wt, wr, my),
        "arriba": (wl, wt, wr, my),
        "bottom": (wl, my, wr, wb),
        "abajo": (wl, my, wr, wb),
        "top_left": (wl, wt, mx, my),
        "top_right": (mx, wt, wr, my),
        "bottom_left": (wl, my, mx, wb),
        "bottom_right": (mx, my, wr, wb),
        "center": (wl + int(ww * 0.12), wt + int(wh * 0.10), wr - int(ww * 0.12), wb - int(wh * 0.10)),
        "centro": (wl + int(ww * 0.12), wt + int(wh * 0.10), wr - int(ww * 0.12), wb - int(wh * 0.10)),
    }
    if pos not in rects:
        return ToolResult(ok=False, output=f"Posición inválida '{position}'. Usa left, right, top, bottom, top_left, top_right, bottom_left, bottom_right, center o maximize.")
    _place_window_in_rect(hwnd, *rects[pos])
    return ToolResult(ok=True, output=f"Ventana '{win32gui.GetWindowText(hwnd)}' posicionada en '{pos}'.")


def desktop_arrange_windows(layout: str = "side_by_side", window_titles: Optional[list[str]] = None) -> ToolResult:
    """Organiza 2 a 4 ventanas en mosaico automático (`side_by_side`, `grid`, `stack`)."""
    titles = [t for t in (window_titles or []) if str(t).strip()]
    hwnds: list[int] = []
    if titles:
        for t in titles[:4]:
            h = _find_window_hwnd(str(t))
            if h and h not in hwnds:
                hwnds.append(h)
    else:
        for w in _enum_visible_windows():
            if w["hwnd"] not in hwnds:
                hwnds.append(int(w["hwnd"]))
            if len(hwnds) >= (2 if layout == "side_by_side" else 4):
                break
    if not hwnds:
        return ToolResult(ok=False, output="No hay ventanas disponibles para organizar.")

    wl, wt, wr, wb = _get_monitor_work_area(hwnds[0])
    ww, wh = wr - wl, wb - wt
    n = len(hwnds)
    mode = (layout or "side_by_side").strip().lower()
    if mode in ("stack", "apilado"):
        step = wh // n
        for i, h in enumerate(hwnds):
            _place_window_in_rect(h, wl, wt + i * step, wr, wt + (i + 1) * step)
    elif mode in ("grid", "cuadricula") and n >= 3:
        mx, my = wl + ww // 2, wt + wh // 2
        slots = [(wl, wt, mx, my), (mx, wt, wr, my), (wl, my, mx, wb), (mx, my, wr, wb)]
        for h, s in zip(hwnds, slots):
            _place_window_in_rect(h, *s)
    else:
        step = ww // n
        for i, h in enumerate(hwnds):
            _place_window_in_rect(h, wl + i * step, wt, wl + (i + 1) * step, wb)
    return ToolResult(ok=True, output=f"{len(hwnds)} ventanas organizadas en modo '{mode}'.")


def desktop_list_windows() -> ToolResult:
    """Lista las ventanas visibles abiertas en el escritorio con su posición y proceso."""
    wins = _enum_visible_windows()
    result = []
    for w in wins[:30]:
        try:
            left, top, right, bottom = win32gui.GetWindowRect(w["hwnd"])
            result.append(
                {
                    "title": w["title"],
                    "process": w["process"],
                    "rect": {"left": left, "top": top, "width": right - left, "height": bottom - top},
                }
            )
        except Exception:
            result.append({"title": w["title"], "process": w["process"]})
    return ToolResult(ok=True, output={"windows": result})


def desktop_inspect_window(title_or_app: str = "", max_controls: int = 55) -> ToolResult:
    """Inspecciona los controles interactivos de una ventana mediante UI Automation."""
    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        target_win = None
        q = title_or_app.strip().lower()
        if q:
            for w in desktop.windows():
                try:
                    t = (w.window_text() or "").strip()
                    if q in t.lower():
                        target_win = w
                        break
                except Exception:
                    continue
        else:
            hwnd = win32gui.GetForegroundWindow()
            for w in desktop.windows():
                try:
                    if w.handle == hwnd:
                        target_win = w
                        break
                except Exception:
                    continue

        if target_win is None:
            return ToolResult(ok=False, output=f"No encontré la ventana '{title_or_app or 'activa'}' para inspeccionar.")

        interesting_types = {
            "Button",
            "Edit",
            "Hyperlink",
            "MenuItem",
            "TabItem",
            "CheckBox",
            "RadioButton",
            "ComboBox",
            "ListItem",
            "Text",
        }
        controls: list[dict[str, Any]] = []
        deadline = time.monotonic() + 4.5

        for elem in target_win.descendants():
            if time.monotonic() > deadline or len(controls) >= max_controls:
                break
            try:
                ctype = elem.element_info.control_type
                if ctype not in interesting_types:
                    continue
                name = (elem.window_text() or "").strip()
                if not name:
                    continue
                rect = elem.rectangle()
                if rect.width() <= 0 or rect.height() <= 0:
                    continue
                controls.append(
                    {
                        "type": ctype,
                        "name": name[:100],
                        "center_x": int((rect.left + rect.right) / 2),
                        "center_y": int((rect.top + rect.bottom) / 2),
                    }
                )
            except Exception:
                continue

        # Si UI Automation no expuso controles (ej. menús dibujados en Canvas/juegos), usar OCR local cacheado (#494)
        ocr_fallback = ""
        if len(controls) == 0:
            try:
                ocr_res = desktop_read_screen_ocr(window_title=title_or_app, monitor=1)
                if ocr_res.ok and isinstance(ocr_res.output, dict):
                    ocr_fallback = str(ocr_res.output.get("ocr_text") or "")
            except Exception:
                ocr_fallback = ""

        payload: dict[str, Any] = {
            "window_title": target_win.window_text(),
            "controls_found": len(controls),
            "controls": controls,
        }
        if ocr_fallback:
            payload["ocr_fallback_text"] = ocr_fallback[:2500]
            payload["note"] = "La ventana no expone controles UIA (menú dibujado/juego); se añadió texto por OCR local."
        return ToolResult(ok=True, output=payload)
    except Exception as exc:
        logger.exception("Error inspeccionando UI de ventana")
        return ToolResult(ok=False, output=f"Error al inspeccionar ventana: {exc}")


def desktop_list_monitors() -> ToolResult:
    """Lista los monitores conectados con su índice (1 = principal, 2 = segundo monitor, 0 = todos combinados) y resolución."""
    try:
        with mss.mss() as sct:
            mons = []
            for idx, m in enumerate(sct.monitors):
                mons.append(
                    {
                        "monitor_index": idx,
                        "role": "todos_combinados" if idx == 0 else ("principal" if idx == 1 else f"monitor_{idx}"),
                        "left": m["left"],
                        "top": m["top"],
                        "width": m["width"],
                        "height": m["height"],
                    }
                )
        return ToolResult(ok=True, output={"count": max(0, len(mons) - 1), "monitors": mons})
    except Exception as exc:
        return ToolResult(ok=False, output=f"No se pudieron listar los monitores: {exc}")


def desktop_screenshot(window_title: str = "", show_grid: bool = True, monitor: int = 1) -> ToolResult:
    """Captura el monitor indicado (1 = principal, 2 = segundo monitor, 0 = todos) con cuadrícula de coordenadas exactas."""
    try:
        if window_title.strip():
            focus_window(window_title)
            time.sleep(0.35)

        img = None
        mon_offset = (0, 0)
        selected_mon_idx = int(monitor if monitor is not None else 1)
        total_monitors = 1
        try:
            with mss.mss() as sct:
                total_monitors = max(1, len(sct.monitors) - 1)
                if selected_mon_idx < 0 or selected_mon_idx >= len(sct.monitors):
                    selected_mon_idx = min(max(1, selected_mon_idx), len(sct.monitors) - 1)
                mon_box = sct.monitors[selected_mon_idx]
                mon_offset = (int(mon_box.get("left", 0)), int(mon_box.get("top", 0)))
                raw = sct.grab(mon_box)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        except Exception as mss_exc:
            try:
                from PIL import ImageGrab

                img = ImageGrab.grab()
            except Exception:
                return ToolResult(
                    ok=False,
                    output=(
                        f"No se pudo capturar la pantalla (posiblemente Windows está bloqueado o en pantalla UAC): {mss_exc}"
                    ),
                )

        orig_w, orig_h = img.size
        max_w = 1600
        if orig_w > max_w:
            scale = max_w / orig_w
            img = img.resize((max_w, int(orig_h * scale)), Image.Resampling.LANCZOS)

        if show_grid:
            img = _draw_coordinate_grid(img, orig_w, orig_h, step_px=200, origin_x=mon_offset[0], origin_y=mon_offset[1])

        active_title = ""
        try:
            active_title = win32gui.GetWindowText(win32gui.GetForegroundWindow())
        except Exception:
            pass

        # Privacidad estilo OpenUltron #208: ocultar contenido si la ventana activa es un gestor de contraseñas / banca
        sens_reason = is_sensitive_window(active_title)
        privacy_note = ""
        if sens_reason:
            draw_p = ImageDraw.Draw(img)
            draw_p.rectangle([(0, 0), img.size], fill=(15, 18, 26))
            try:
                f_p = ImageFont.truetype("segoeui.ttf", 26)
            except Exception:
                f_p = ImageFont.load_default()
            draw_p.text(
                (40, max(40, img.size[1] // 2 - 20)),
                f"Captura ocultada por privacidad ({sens_reason})",
                fill=(248, 113, 113),
                font=f_p,
            )
            privacy_note = f"Contenido ocultado automáticamente por seguridad ({sens_reason})."

        out_dir = Path(tempfile.gettempdir()) / "jarvis_screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"screen_{int(time.time() * 1000)}.jpg"
        img.save(out_path, format="JPEG", quality=90)
        _prune_desktop_screenshots(out_dir, keep=10)

        return ToolResult(
            ok=True,
            output={
                "message": privacy_note
                or (
                    "Captura de pantalla lista con cuadrícula de píxeles reales (cada 200 px)."
                    if show_grid
                    else "Captura de pantalla limpia lista para leer texto e interfaz."
                ),
                "active_window": active_title,
                "monitor_index": selected_mon_idx,
                "total_monitors": total_monitors,
                "monitor_origin": {"left": mon_offset[0], "top": mon_offset[1]},
                "privacy_redacted": bool(sens_reason),
                "screen_resolution": {"width": orig_w, "height": orig_h},
                "note": privacy_note
                or (
                    "Usa los números amarillos de la cuadrícula como coordenadas (x, y) exactas para desktop_click."
                    if show_grid
                    else "Lee directamente el contenido visible. Si necesitas el texto literal exacto, usa desktop_read_screen_ocr."
                ),
            },
            image_path=str(out_path),
            requires_followup_vision=True,
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"No se pudo tomar la captura de pantalla: {exc}")


def _run_windows_ocr(image_path: Path, max_chars: int = 4500) -> str:
    """Extrae texto literal de una imagen usando el motor OCR nativo local de Windows 11 (sin APIs externas)."""
    import subprocess

    escaped_path = str(image_path).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
function Await($op, $type) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped_path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {{
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($langs.Count -gt 0) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0]) }}
}}
if ($null -eq $engine) {{ Write-Output ''; exit 0 }}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = $result.Lines | ForEach-Object {{ $_.Text }}
Write-Output ($lines -join "`n")
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
            **hidden_subprocess_kwargs(),
        )
        txt = (proc.stdout or "").strip()
        if len(txt) > max_chars:
            txt = txt[:max_chars] + "\n...[OCR truncado]"
        return txt
    except Exception as exc:
        logger.warning("Windows OCR falló: %s", exc)
        return ""


def _run_windows_ocr_boxes(image_path: Path, max_lines: int = 80) -> list[dict[str, Any]]:
    """Extrae líneas y sus cajas de píxeles reales (x, y, w, h) vía WinRT OCR local para menús dibujados/juegos."""
    import json
    import subprocess

    escaped_path = str(image_path).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
function Await($op, $type) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped_path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {{
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($langs.Count -gt 0) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0]) }}
}}
if ($null -eq $engine) {{ Write-Output '[]'; exit 0 }}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$items = @()
foreach ($ln in $result.Lines) {{
    if (-not $ln.Words -or $ln.Words.Count -eq 0) {{ continue }}
    $x1 = 99999; $y1 = 99999; $x2 = 0; $y2 = 0
    foreach ($wd in $ln.Words) {{
        $r = $wd.BoundingRect
        if ($r.X -lt $x1) {{ $x1 = $r.X }}
        if ($r.Y -lt $y1) {{ $y1 = $r.Y }}
        if (($r.X + $r.Width) -gt $x2) {{ $x2 = $r.X + $r.Width }}
        if (($r.Y + $r.Height) -gt $y2) {{ $y2 = $r.Y + $r.Height }}
    }}
    $items += [PSCustomObject]@{{ text = $ln.Text; x = [int]$x1; y = [int]$y1; w = [int]($x2 - $x1); h = [int]($y2 - $y1) }}
}}
ConvertTo-Json -InputObject $items -Compress
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
            **hidden_subprocess_kwargs(),
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return [it for it in (parsed or [])[:max_lines] if isinstance(it, dict) and it.get("text")]
    except Exception as exc:
        logger.debug("Windows OCR boxes falló: %s", exc)
        return []


def desktop_read_screen_ocr(window_title: str = "", monitor: int = 1) -> ToolResult:
    """Lee TODO el texto visible en el monitor indicado usando OCR nativo de Windows 11 con caché por hash de pantalla (#494)."""
    res = desktop_screenshot(window_title=window_title, show_grid=False, monitor=monitor)
    if not res.ok or not res.image_path:
        return res
    img_path = Path(res.image_path)
    img_hash = ""
    try:
        with Image.open(img_path) as im:
            img_hash = _compute_image_hash(im)
    except Exception:
        img_hash = ""
    cache_key = f"{int(monitor)}:{_norm(window_title)}:{img_hash}" if img_hash else ""
    now_m = time.monotonic()
    ocr_cached = False
    ocr_text = ""
    if cache_key and cache_key in _OCR_CACHE:
        ts, cached_txt = _OCR_CACHE[cache_key]
        if (now_m - ts) <= _OCR_CACHE_TTL_SEC:
            ocr_text = cached_txt
            ocr_cached = True
    if not ocr_cached:
        ocr_text = _run_windows_ocr(img_path)
        if cache_key:
            if len(_OCR_CACHE) >= _OCR_CACHE_MAX:
                oldest = min(_OCR_CACHE.items(), key=lambda kv: kv[1][0])[0]
                _OCR_CACHE.pop(oldest, None)
            _OCR_CACHE[cache_key] = (now_m, ocr_text)
    data = dict(res.output) if isinstance(res.output, dict) else {"message": str(res.output)}
    data["ocr_text"] = ocr_text or "(No se detectó texto con OCR; lee la imagen adjunta directamente.)"
    data["ocr_cached"] = ocr_cached
    data["screen_hash"] = img_hash
    data["note"] = "Tienes el texto literal extraído por OCR local (`ocr_text`) y además la captura limpia adjunta."
    return ToolResult(
        ok=True,
        output=data,
        image_path=res.image_path,
        requires_followup_vision=True,
    )


def _fuzzy_ui_score(query: str, label: str) -> float:
    q = _norm(re.sub(r"\.(url|lnk|exe)\b", " ", query, flags=re.IGNORECASE))
    l = _norm(re.sub(r"\.(url|lnk|exe)\b", " ", label, flags=re.IGNORECASE))
    if not q or not l:
        return 0.0
    if q == l:
        return 1.0
    if q in l:
        return 0.92
    q_toks = [t for t in q.split() if len(t) >= 2]
    l_toks = [t for t in l.split() if len(t) >= 2]
    if q_toks and l_toks:
        hits = 0.0
        for qt in q_toks:
            if qt in l:
                hits += 1.0
            else:
                best = max((difflib.SequenceMatcher(None, qt, lt).ratio() for lt in l_toks), default=0.0)
                if best >= 0.72:
                    hits += best
        tok_score = hits / len(q_toks)
    else:
        tok_score = 0.0
    seq_score = difflib.SequenceMatcher(None, q, l).ratio()
    return max(tok_score, seq_score)


def desktop_click_ui(
    target_text: str,
    double_click: bool = False,
    window_title: str = "",
    on_desktop: bool = False,
) -> ToolResult:
    """Localiza con coincidencia difusa un botón, elemento UI o ícono del Escritorio de Windows y hace clic o doble clic exacto con el ratón."""
    q = target_text.strip()
    if not q:
        return ToolResult(ok=False, output="Indica el nombre o texto del botón/ícono a pulsar.")

    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        if on_desktop:
            # Mostrar escritorio con Win+D si el usuario pidió un ícono del escritorio
            pyautogui.hotkey("win", "d")
            time.sleep(0.55)

        candidate_windows = []
        if on_desktop:
            for w in desktop.windows():
                try:
                    t = (w.window_text() or "").lower()
                    cls = w.element_info.class_name or ""
                    if "program manager" in t or cls in ("Progman", "WorkerW"):
                        candidate_windows.append(w)
                except Exception:
                    continue
        elif window_title.strip():
            focus_window(window_title)
            time.sleep(0.25)
            wt = window_title.strip().lower()
            for w in desktop.windows():
                try:
                    if wt in (w.window_text() or "").lower():
                        candidate_windows.append(w)
                        break
                except Exception:
                    continue
        else:
            hwnd = win32gui.GetForegroundWindow()
            for w in desktop.windows():
                try:
                    if w.handle == hwnd:
                        candidate_windows.append(w)
                        break
                except Exception:
                    continue
            # También revisar el Escritorio como respaldo
            for w in desktop.windows():
                try:
                    if "program manager" in (w.window_text() or "").lower():
                        candidate_windows.append(w)
                        break
                except Exception:
                    continue

        best_match: Optional[tuple[float, str, int, int]] = None
        deadline = time.monotonic() + 4.0

        for win in candidate_windows:
            if time.monotonic() > deadline:
                break
            try:
                for elem in win.descendants():
                    if time.monotonic() > deadline:
                        break
                    try:
                        name = (elem.window_text() or "").strip()
                        if not name:
                            continue
                        sc = _fuzzy_ui_score(q, name)
                        if sc < 0.65:
                            continue
                        rect = elem.rectangle()
                        if rect.width() <= 0 or rect.height() <= 0:
                            continue
                        cx = int((rect.left + rect.right) / 2)
                        cy = int((rect.top + rect.bottom) / 2)
                        if best_match is None or sc > best_match[0]:
                            best_match = (sc, name, cx, cy)
                            if sc >= 0.98:
                                break
                    except Exception:
                        continue
            except Exception:
                continue

        used_source = "uia"
        if best_match is None and not on_desktop:
            # Respaldo local para menús dibujados/juegos/canvas (#494): buscar etiqueta visible vía OCR con BoundingRect
            try:
                shot = desktop_screenshot(window_title=window_title, show_grid=False, monitor=1)
                if shot.ok and shot.image_path and isinstance(shot.output, dict):
                    s_res = shot.output.get("screen_resolution") or {}
                    mon_org = shot.output.get("monitor_origin") or {"left": 0, "top": 0}
                    with Image.open(shot.image_path) as im_s:
                        sx = float(s_res.get("width") or im_s.width) / max(1.0, float(im_s.width))
                        sy = float(s_res.get("height") or im_s.height) / max(1.0, float(im_s.height))
                    boxes = _run_windows_ocr_boxes(Path(shot.image_path))
                    for b in boxes:
                        sc = _fuzzy_ui_score(q, str(b.get("text", "")))
                        if sc < 0.68:
                            continue
                        cx = int(mon_org.get("left", 0) + (float(b["x"]) + float(b["w"]) / 2.0) * sx)
                        cy = int(mon_org.get("top", 0) + (float(b["y"]) + float(b["h"]) / 2.0) * sy)
                        if best_match is None or sc > best_match[0]:
                            best_match = (sc, str(b["text"]), cx, cy)
                            used_source = "ocr"
            except Exception as exc_ocr:
                logger.debug("Fallback OCR en desktop_click_ui falló: %s", exc_ocr)

        if best_match is None:
            return ToolResult(
                ok=False,
                output=f"No encontré en la interfaz ni por OCR ningún botón o ícono similar a '{q}'. Usa desktop_screenshot para inspeccionarlo visualmente.",
            )

        sc, matched_name, cx, cy = best_match
        scr_hash = _quick_monitor_hash(1)
        allowed, attempt_n = _check_click_retry_guard(f"{window_title}:{matched_name}", scr_hash)
        if not allowed:
            return ToolResult(
                ok=False,
                output=(
                    f"Límite de seguridad Pilot (#494): ya intentaste pulsar '{matched_name}' {attempt_n - 1} veces "
                    "sin que la pantalla cambiara. Prueba otra estrategia o pide ayuda al usuario."
                ),
            )
        clicks = 2 if double_click else 1
        smooth_move_cursor(cx, cy, duration=0.18)
        pyautogui.click(x=cx, y=cy, clicks=clicks, interval=0.1, button="left")
        return ToolResult(
            ok=True,
            output=f"{'Doble clic' if double_click else 'Clic'} realizado sobre '{matched_name}' en ({cx}, {cy}) [fuente={used_source}, coincidencia={sc:.2f}].",
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error al buscar y pulsar '{q}' en la UI: {exc}")


def desktop_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    clicks: int = 1,
    element_name: str = "",
    window_title: str = "",
) -> ToolResult:
    """Hace clic en coordenadas (x, y) o directamente sobre un control UIA por nombre."""
    if element_name.strip():
        try:
            from pywinauto import Desktop

            if window_title.strip():
                focus_window(window_title)
                time.sleep(0.25)
            desktop = Desktop(backend="uia")
            q_win = window_title.strip().lower()
            q_elem = _norm(element_name)
            target_win = None
            if q_win:
                for w in desktop.windows():
                    if q_win in (w.window_text() or "").lower():
                        target_win = w
                        break
            else:
                hwnd = win32gui.GetForegroundWindow()
                for w in desktop.windows():
                    if w.handle == hwnd:
                        target_win = w
                        break
            if target_win is not None:
                deadline = time.monotonic() + 4.5
                for elem in target_win.descendants():
                    if time.monotonic() > deadline:
                        break
                    try:
                        name = (elem.window_text() or "").strip()
                        if name and q_elem in _norm(name):
                            rect = elem.rectangle()
                            if rect.width() > 0 and rect.height() > 0:
                                cx = int((rect.left + rect.right) / 2)
                                cy = int((rect.top + rect.bottom) / 2)
                                scr_hash = _quick_monitor_hash(1)
                                allowed, attempt_n = _check_click_retry_guard(f"{window_title}:{name}", scr_hash)
                                if not allowed:
                                    return ToolResult(ok=False, output=f"Límite de seguridad Pilot: '{name}' pulsado {attempt_n - 1} veces sin cambios.")
                                smooth_move_cursor(cx, cy, duration=0.16)
                                pyautogui.click(x=cx, y=cy, clicks=clicks, button=button)
                                return ToolResult(ok=True, output=f"Clic en control '{name}' ({cx}, {cy}).")
                    except Exception:
                        continue
            return ToolResult(ok=False, output=f"No encontré el control '{element_name}' en la ventana.")
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error haciendo clic en control '{element_name}': {exc}")

    if x is None or y is None:
        return ToolResult(ok=False, output="Debes proporcionar coordenadas (x, y) o element_name.")

    active_title = ""
    try:
        active_title = win32gui.GetWindowText(win32gui.GetForegroundWindow())
    except Exception:
        pass
    sens = is_sensitive_window(active_title)
    if sens:
        return ToolResult(ok=False, output=f"Clic automático bloqueado por privacidad en ventana sensible ({sens}: '{active_title}').")

    try:
        scr_hash = _quick_monitor_hash(1)
        allowed, attempt_n = _check_click_retry_guard(f"xy:{int(x)},{int(y)}", scr_hash)
        if not allowed:
            return ToolResult(ok=False, output=f"Límite de seguridad Pilot: ({x}, {y}) pulsado {attempt_n - 1} veces sin cambios.")
        smooth_move_cursor(int(x), int(y), duration=0.16)
        pyautogui.click(x=int(x), y=int(y), clicks=int(clicks), button=button)
        return ToolResult(ok=True, output=f"Clic ({button}, x{clicks}) en ({x}, {y}).")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error al hacer clic: {exc}")


def desktop_type(text: str, press_enter: bool = False) -> ToolResult:
    """Escribe texto en el campo enfocado soportando acentos, ñ y símbolos del español (con guardia de ventanas sensibles)."""
    try:
        active_title = ""
        try:
            active_title = win32gui.GetWindowText(win32gui.GetForegroundWindow())
        except Exception:
            pass
        sens = is_sensitive_window(active_title)
        if sens:
            return ToolResult(
                ok=False,
                output=f"Escritura automática bloqueada por seguridad en ventana sensible ({sens}: '{active_title}').",
            )
        try:
            prev_clip = pyperclip.paste()
        except Exception:
            prev_clip = None

        pyperclip.copy(text)
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.22)

        if press_enter:
            pyautogui.press("enter")

        if prev_clip is not None:
            try:
                pyperclip.copy(prev_clip)
            except Exception:
                pass

        return ToolResult(ok=True, output=f"Texto escrito ({len(text)} caracteres){' + Enter' if press_enter else ''}.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error al escribir texto: {exc}")


def desktop_hotkey(keys: list[str]) -> ToolResult:
    """Ejecuta un atajo de teclado en Windows (ej. ['ctrl', 'a'], ['ctrl', 'x'], ['backspace'])."""
    if not keys:
        return ToolResult(ok=False, output="Debes indicar al menos una tecla.")
    try:
        clean_keys = [k.strip().lower() for k in keys if k.strip()]
        if any(k in ("esc", "escape") for k in clean_keys):
            mon = get_global_pilot_monitor()
            if mon is not None:
                mon.mark_own_esc()
        if len(clean_keys) == 1:
            pyautogui.press(clean_keys[0])
        else:
            pyautogui.hotkey(*clean_keys)
        return ToolResult(ok=True, output=f"Atajo ejecutado: {' + '.join(clean_keys)}.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error ejecutando atajo {keys}: {exc}")


def desktop_scroll(clicks: int, x: Optional[int] = None, y: Optional[int] = None) -> ToolResult:
    """Hace scroll vertical (positivo = arriba, negativo = abajo)."""
    try:
        if x is not None and y is not None:
            pyautogui.scroll(int(clicks), x=int(x), y=int(y))
        else:
            pyautogui.scroll(int(clicks))
        return ToolResult(ok=True, output=f"Scroll realizado ({clicks}).")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error en scroll: {exc}")


def desktop_drag(start_x: int, start_y: int, end_x: int, end_y: int, duration: float = 0.4) -> ToolResult:
    """Arrastra el ratón desde (start_x, start_y) hasta (end_x, end_y)."""
    try:
        smooth_move_cursor(int(start_x), int(start_y), duration=0.12)
        pyautogui.mouseDown(button="left")
        smooth_move_cursor(int(end_x), int(end_y), duration=max(0.12, float(duration)))
        pyautogui.mouseUp(button="left")
        return ToolResult(ok=True, output=f"Arrastre realizado de ({start_x},{start_y}) a ({end_x},{end_y}).")
    except Exception as exc:
        try:
            pyautogui.mouseUp(button="left")
        except Exception:
            pass
        return ToolResult(ok=False, output=f"Error al arrastrar: {exc}")


def desktop_wait(seconds: float = 1.5) -> ToolResult:
    """Espera unos segundos mientras carga una ventana, app o página."""
    s = max(0.2, min(15.0, float(seconds)))
    time.sleep(s)
    return ToolResult(ok=True, output=f"Espera completada ({s:.1f} s).")


# ---- Control rápido y fiable de WhatsApp Desktop ----

def _get_whatsapp_rect() -> Optional[tuple[int, int, int, int]]:
    for w in _enum_visible_windows():
        if "whatsapp" in w["title"].lower() or "whatsapp" in w["process"].lower():
            try:
                return win32gui.GetWindowRect(w["hwnd"])
            except Exception:
                return None
    return None


def _wa_uia_verify_and_composer(expected_contact: str = "") -> tuple[Optional[bool], Optional[tuple[int, int]], str]:
    """Verifica por UIA el encabezado del chat activo y ubica el cuadro Edit compositor."""
    header_texts: list[str] = []
    composer_xy: Optional[tuple[int, int]] = None
    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        wa_win = None
        for w in desktop.windows():
            try:
                if "whatsapp" in (w.window_text() or "").lower():
                    wa_win = w
                    break
            except Exception:
                continue
        if wa_win is None:
            return None, None, ""
        wrect = wa_win.rectangle()
        mid_x = wrect.left + (wrect.right - wrect.left) * 0.35
        top_band = wrect.top + 140
        bot_band = wrect.bottom - 130
        deadline = time.monotonic() + 2.5
        for elem in wa_win.descendants():
            if time.monotonic() > deadline:
                break
            try:
                ctype = elem.element_info.control_type
                r = elem.rectangle()
                if r.left < mid_x:
                    continue
                if ctype == "Edit" and r.top >= bot_band and r.width() > 80:
                    composer_xy = (int((r.left + r.right) / 2), int((r.top + r.bottom) / 2))
                elif ctype in ("Text", "Button") and wrect.top <= r.top <= top_band:
                    txt = (elem.window_text() or "").strip()
                    if txt and len(txt) <= 80:
                        header_texts.append(txt)
            except Exception:
                continue
    except Exception:
        return None, None, ""

    matched_header = ""
    if expected_contact.strip():
        qn = _norm(expected_contact)
        best_sc = 0.0
        for h in header_texts:
            sc = _fuzzy_ui_score(qn, h)
            if sc > best_sc:
                best_sc = sc
                matched_header = h
        if header_texts:
            return best_sc >= 0.62, composer_xy, matched_header
        return None, composer_xy, ""
    return None, composer_xy, header_texts[0] if header_texts else ""


def _wa_extract_visible_messages_uia() -> list[str]:
    msgs: list[str] = []
    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        wa_win = next((w for w in desktop.windows() if "whatsapp" in (w.window_text() or "").lower()), None)
        if wa_win is None:
            return []
        wrect = wa_win.rectangle()
        mid_x = wrect.left + (wrect.right - wrect.left) * 0.35
        deadline = time.monotonic() + 2.5
        for elem in wa_win.descendants():
            if time.monotonic() > deadline or len(msgs) >= 40:
                break
            try:
                if elem.element_info.control_type in ("ListItem", "Text"):
                    r = elem.rectangle()
                    if r.left >= mid_x and wrect.top + 100 < r.top < wrect.bottom - 100:
                        t = (elem.window_text() or "").strip()
                        if t and len(t) > 1 and t not in msgs:
                            msgs.append(t[:300])
            except Exception:
                continue
    except Exception:
        return []
    return msgs


def whatsapp_open_chat(contact_name: str, capture_screen: bool = True) -> ToolResult:
    """Abre WhatsApp Desktop, selecciona el chat de `contact_name` y verifica el encabezado por UIA."""
    contact = contact_name.strip()
    if not contact:
        return ToolResult(ok=False, output="Indica el nombre del contacto en WhatsApp.")

    if not focus_window("WhatsApp").ok:
        open_app("WhatsApp")
        time.sleep(2.0)
        focus_window("WhatsApp")
    time.sleep(0.35)

    rect = _get_whatsapp_rect()
    if rect is None:
        return ToolResult(ok=False, output="No pude encontrar la ventana de WhatsApp abierta.")

    left, top, right, bottom = rect
    pyautogui.hotkey("ctrl", "f")
    time.sleep(0.35)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    desktop_type(contact, press_enter=False)
    time.sleep(0.85)

    pyautogui.press("down")
    time.sleep(0.15)
    pyautogui.press("enter")
    time.sleep(0.45)

    verified, composer_xy, header_txt = _wa_uia_verify_and_composer(contact)
    cx, cy = composer_xy if composer_xy else (int(left + (right - left) * 0.62), int(bottom - 52))
    smooth_move_cursor(cx, cy, duration=0.14)
    pyautogui.click(cx, cy)
    time.sleep(0.2)

    img_path = None
    if capture_screen:
        shot = desktop_screenshot(window_title="WhatsApp", show_grid=True)
        if shot.ok and shot.image_path:
            img_path = shot.image_path

    if verified is False:
        return ToolResult(
            ok=False,
            output=f"El chat abierto ('{header_txt}') no parece coincidir con '{contact}'. No enviaré nada a ciegas.",
            image_path=img_path,
            requires_followup_vision=bool(img_path),
        )

    return ToolResult(
        ok=True,
        output=f"Chat de '{contact}' abierto en WhatsApp (verificado_uia={verified}, header='{header_txt}').",
        image_path=img_path,
        requires_followup_vision=bool(img_path),
    )


def whatsapp_read_chat(contact_name: str = "", capture_screen: bool = False) -> ToolResult:
    """Lee mensajes de WhatsApp por UIA (rápido) y solo captura pantalla si UIA no devuelve mensajes o se pide explícitamente."""
    if contact_name.strip():
        res = whatsapp_open_chat(contact_name, capture_screen=False)
        if not res.ok:
            return res
        time.sleep(0.35)
    else:
        if not focus_window("WhatsApp").ok:
            open_app("WhatsApp")
            time.sleep(1.8)
            focus_window("WhatsApp")
        time.sleep(0.25)

    uia_msgs = _wa_extract_visible_messages_uia()
    if uia_msgs and not capture_screen:
        return ToolResult(
            ok=True,
            output={
                "source": "uia",
                "contact": contact_name or "(chat actual)",
                "messages": uia_msgs[-25:],
            },
        )

    shot = desktop_screenshot(window_title="WhatsApp", show_grid=True)
    if not shot.ok:
        return shot
    return ToolResult(
        ok=True,
        output={
            "source": "vision",
            "message": f"Captura de WhatsApp lista para leer el chat{' de ' + contact_name if contact_name.strip() else ' actual'}.",
            "note": "Lee directamente los mensajes visibles en la imagen adjunta y continúa con lo que pidió el usuario.",
        },
        image_path=shot.image_path,
        requires_followup_vision=True,
    )


def whatsapp_write_message(
    message: str,
    contact_name: str = "",
    already_open: bool = False,
    send: bool = True,
) -> ToolResult:
    """Escribe (y opcionalmente envía) un mensaje en WhatsApp Desktop verificando el chat activo por UIA."""
    msg = message.strip()
    if not msg:
        return ToolResult(ok=False, output="El mensaje está vacío.")
    if re.search(r"\[(?:tu\s+nombre|tu\s+profesi|lista\s+de|tema\s+o|mensaje\s+de|texto\s+aqu|escribe\s+aqu)[^\]]{0,50}\]", msg, re.IGNORECASE):
        return ToolResult(
            ok=False,
            output=(
                "Envío bloqueado: el texto contiene marcadores de plantilla sin rellenar como '[Tu Nombre]' o '[Lista de...]'. "
                "Reescribe el mensaje completo con texto real natural (sin corchetes de plantilla) y vuelve a llamar whatsapp_write_message."
            ),
        )

    if not focus_window("WhatsApp").ok:
        open_app("WhatsApp")
        time.sleep(1.8)
        focus_window("WhatsApp")
    time.sleep(0.25)

    if contact_name.strip() and not already_open:
        open_res = whatsapp_open_chat(contact_name, capture_screen=False)
        if not open_res.ok:
            return open_res
    else:
        _ver, composer_xy, _hdr = _wa_uia_verify_and_composer("")
        rect = _get_whatsapp_rect()
        if composer_xy is not None:
            cx, cy = composer_xy
            smooth_move_cursor(cx, cy, duration=0.14)
            pyautogui.click(cx, cy)
            time.sleep(0.2)
        elif rect is not None:
            left, top, right, bottom = rect
            cx, cy = int(left + (right - left) * 0.62), int(bottom - 52)
            smooth_move_cursor(cx, cy, duration=0.14)
            pyautogui.click(cx, cy)
            time.sleep(0.2)

    type_res = desktop_type(msg, press_enter=send)
    if not type_res.ok:
        return type_res

    dest = f"en el chat de '{contact_name}'" if contact_name.strip() else "en el chat actualmente abierto de WhatsApp"
    action_txt = "enviado" if send else "escrito (sin enviar)"
    return ToolResult(ok=True, output=f"Mensaje {action_txt} {dest}: \"{msg}\".")


def register_desktop_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="desktop_list_windows",
            description="Lista las ventanas visibles abiertas en Windows con sus títulos y procesos.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=desktop_list_windows,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_tile_window",
            description="Posiciona y ajusta una ventana con precisión al área útil del monitor (left, right, top, bottom, top_left, top_right, bottom_left, bottom_right, center o maximize).",
            parameters={
                "type": "object",
                "properties": {
                    "position": {
                        "type": "string",
                        "enum": ["left", "right", "top", "bottom", "top_left", "top_right", "bottom_left", "bottom_right", "center", "maximize"],
                    },
                    "title_or_app": {"type": "string", "description": "Ventana objetivo (vacío = ventana activa)."},
                },
                "required": ["position"],
            },
            handler=desktop_tile_window,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_arrange_windows",
            description="Organiza 2 a 4 ventanas en mosaico automático (`side_by_side`, `grid` o `stack`).",
            parameters={
                "type": "object",
                "properties": {
                    "layout": {"type": "string", "enum": ["side_by_side", "grid", "stack"]},
                    "window_titles": {"type": "array", "items": {"type": "string"}},
                },
                "required": [],
            },
            handler=desktop_arrange_windows,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_inspect_window",
            description="Inspecciona controles UI Automation (botones, cuadros de texto, chats, listas) con sus coordenadas exactas.",
            parameters={
                "type": "object",
                "properties": {
                    "title_or_app": {"type": "string", "description": "Título de ventana (vacío = activa)."},
                    "max_controls": {"type": "integer", "description": "Máximo de controles (por defecto 55)."},
                },
                "required": [],
            },
            handler=desktop_inspect_window,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_list_monitors",
            description="Lista todos los monitores conectados (1 = principal, 2 = segundo monitor, 0 = todos combinados) con su posición y resolución.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=desktop_list_monitors,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_screenshot",
            description="Toma una captura de pantalla del monitor indicado (1 = principal, 2 = segundo monitor, 0 = todos) con cuadrícula de coordenadas reales (x, y).",
            parameters={
                "type": "object",
                "properties": {
                    "window_title": {"type": "string", "description": "Opcional: enfocar esta ventana antes de capturar."},
                    "monitor": {"type": "integer", "description": "Índice del monitor: 1 = principal (por defecto), 2 = segundo monitor, 0 = todos."},
                },
                "required": [],
            },
            handler=desktop_screenshot,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_click_ui",
            description="Busca un botón, pestaña o ícono del Escritorio de Windows por nombre aproximado (tolera errores de voz) y hace clic o doble clic exacto con el ratón sobre él.",
            parameters={
                "type": "object",
                "properties": {
                    "target_text": {"type": "string", "description": "Nombre del botón, elemento o ícono (ej. 'Cyberpunk 2077 Bonus Content', 'Aceptar', 'Steam')."},
                    "double_click": {"type": "boolean", "description": "true para doble clic (necesario para abrir íconos del Escritorio); false para clic simple."},
                    "window_title": {"type": "string", "description": "Opcional: ventana donde buscar el botón."},
                    "on_desktop": {"type": "boolean", "description": "true si el ícono está en el Escritorio de Windows (muestra el Escritorio y hace doble clic exacto en el ícono)."},
                },
                "required": ["target_text"],
            },
            handler=desktop_click_ui,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_click",
            description="Hace clic en coordenadas (x, y) reales de pantalla o sobre un control UIA por nombre.",
            parameters={
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "clicks": {"type": "integer"},
                    "element_name": {"type": "string", "description": "Nombre del control UIA."},
                    "window_title": {"type": "string", "description": "Ventana donde buscar element_name."},
                },
                "required": [],
            },
            handler=desktop_click,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_type",
            description="Escribe texto en el campo actualmente enfocado (soporta acentos y ñ). Para WhatsApp usa mejor whatsapp_write_message.",
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
            handler=desktop_type,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_hotkey",
            description="Ejecuta una tecla o atajo de teclado (ej. ['ctrl', 'a'], ['ctrl', 'x'], ['backspace'], ['enter']).",
            parameters={
                "type": "object",
                "properties": {
                    "keys": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["keys"],
            },
            handler=desktop_hotkey,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_scroll",
            description="Hace scroll vertical (positivo = arriba, negativo = abajo).",
            parameters={
                "type": "object",
                "properties": {
                    "clicks": {"type": "integer"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["clicks"],
            },
            handler=desktop_scroll,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_drag",
            description="Arrastra el ratón desde (start_x, start_y) hasta (end_x, end_y).",
            parameters={
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer"},
                    "start_y": {"type": "integer"},
                    "end_x": {"type": "integer"},
                    "end_y": {"type": "integer"},
                    "duration": {"type": "number"},
                },
                "required": ["start_x", "start_y", "end_x", "end_y"],
            },
            handler=desktop_drag,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_read_screen_ocr",
            description="Lee TODO el texto visible en la pantalla, segundo monitor o ventana indicada usando OCR local nativo de Windows 11 + captura limpia. Pasa `monitor=2` si el usuario pregunta por su segundo monitor.",
            parameters={
                "type": "object",
                "properties": {
                    "window_title": {"type": "string", "description": "Título parcial de ventana a enfocar antes de leer (vacío = pantalla actual)."},
                    "monitor": {"type": "integer", "description": "Monitor a leer: 1 = principal (por defecto), 2 = segundo monitor, 0 = todos."},
                },
                "required": [],
            },
            handler=desktop_read_screen_ocr,
        )
    )
    registry.register(
        ToolSpec(
            name="desktop_wait",
            description="Espera unos segundos a que cargue una app o ventana.",
            parameters={
                "type": "object",
                "properties": {"seconds": {"type": "number"}},
                "required": [],
            },
            handler=desktop_wait,
        )
    )
    registry.register(
        ToolSpec(
            name="whatsapp_read_chat",
            description="Abre/enfoca WhatsApp (y cambia a `contact_name` si se indica) y captura la pantalla para LEER los mensajes reales del chat con tu visión (útil para leer lo que te escribieron, revisar qué enviaste antes, copiar/adaptar o reenviar mensajes a otro contacto).",
            parameters={
                "type": "object",
                "properties": {
                    "contact_name": {"type": "string", "description": "Contacto a abrir antes de leer (vacío = leer el chat que ya está abierto)."}
                },
                "required": [],
            },
            handler=whatsapp_read_chat,
        )
    )
    registry.register(
        ToolSpec(
            name="whatsapp_open_chat",
            description="Abre WhatsApp Desktop, cambia al chat del contacto especificado y VERIFICA que el chat abierto corresponde realmente a esa persona.",
            parameters={
                "type": "object",
                "properties": {
                    "contact_name": {"type": "string", "description": "Nombre del contacto o grupo (ej. 'Mamita Sandra', 'William')."}
                },
                "required": ["contact_name"],
            },
            handler=whatsapp_open_chat,
        )
    )
    registry.register(
        ToolSpec(
            name="whatsapp_write_message",
            description="Escribe y envía un mensaje en WhatsApp Desktop en menos de 1 segundo. Si el chat YA está abierto frente al usuario o el usuario confirma que ya está abierto, pasa already_open=true (y contact_name vacío o opcional) para escribir y enviar de inmediato.",
            parameters={
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Texto del mensaje a escribir/enviar (ej. 'ajajajaja')."},
                    "contact_name": {"type": "string", "description": "Nombre del contacto si hay que cambiar de chat; dejar vacío si ya está abierto."},
                    "already_open": {"type": "boolean", "description": "true si el chat correcto ya está abierto/visible en WhatsApp; false si debe buscarlo con Ctrl+F."},
                    "send": {"type": "boolean", "description": "true = envía pulsando Enter (predeterminado); false = solo escribe borrador."},
                },
                "required": ["message"],
            },
            handler=whatsapp_write_message,
        )
    )
