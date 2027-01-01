"""Control 100% local de Spotify (Microsoft Store) sin usar la API web de Spotify.

Distingue claramente entre:
- `spotify_play_library` / `spotify_list_library`: playlists propias creadas en "Tu biblioteca".
- `spotify_play_search`: canciones, artistas o playlists públicas en el catálogo general.
- `spotify_control`: pausar/reanudar/siguiente/anterior/volumen vía teclas multimedia Win32.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
import time
import unicodedata
import urllib.parse
from pathlib import Path

import pyautogui
import pyperclip
import psutil
import win32process

from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools._core_audio import adjust_master_volume, set_master_mute
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec
from jarvis.tools.windows_apps import focus_window

logger = logging.getLogger(__name__)

SPOTIFY_APP_ID = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.strip().lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w\s]", "", t).strip()


def _clean_playlist_name(raw: str) -> str:
    """Elimina muletillas como 'mi lista de reproducción' para dejar el nombre real de la playlist."""
    cleaned = re.sub(
        r"\b(mi lista de reproducci[oó]n|lista de reproducci[oó]n|mi playlist|playlist|"
        r"de mi biblioteca|en mi biblioteca|tu biblioteca|m[ií]a|propia|que cre[eé])\b",
        " ",
        raw,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    return cleaned or raw.strip()


def _send_vk(vk_code: int) -> None:
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
    time.sleep(0.05)
    user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)


def _get_spotify_uia_window():
    from pywinauto import Desktop

    desktop = Desktop(backend="uia")
    fallback = None
    deadline = time.monotonic() + 3.0
    for w in desktop.windows():
        if time.monotonic() > deadline:
            break
        try:
            title = (w.window_text() or "").lower()
            if "spotify" not in title:
                continue
            try:
                _, pid = win32process.GetWindowThreadProcessId(w.handle)
                if "spotify" in psutil.Process(pid).name().lower():
                    return w
            except Exception:
                pass
            if fallback is None:
                fallback = w
        except Exception:
            continue
    return fallback


def spotify_open() -> ToolResult:
    """Abre o trae al frente Spotify (versión clásica de escritorio o Microsoft Store)."""
    res = focus_window("Spotify")
    if res.ok:
        return ToolResult(ok=True, output="Spotify ya estaba abierto y fue traído al frente.")
    classic_exe = Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe"
    try:
        if classic_exe.exists():
            os.startfile(str(classic_exe))  # type: ignore[attr-defined]
            time.sleep(2.2)
            focus_window("Spotify")
            return ToolResult(ok=True, output="Spotify (escritorio) abierto.")
        try:
            os.startfile(f"shell:AppsFolder\\{SPOTIFY_APP_ID}")  # type: ignore[attr-defined]
        except Exception:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{SPOTIFY_APP_ID}"],
                **hidden_subprocess_kwargs(),
            )
        time.sleep(2.5)
        focus_window("Spotify")
        return ToolResult(ok=True, output="Spotify (Microsoft Store) abierto.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"No se pudo abrir Spotify: {exc}")


def spotify_control(action: str) -> ToolResult:
    """Controla la reproducción multimedia local de Spotify (play_pause, next, previous, volume_up, volume_down, mute, unmute)."""
    act = action.strip().lower()
    mapping = {
        "play": VK_MEDIA_PLAY_PAUSE,
        "pause": VK_MEDIA_PLAY_PAUSE,
        "play_pause": VK_MEDIA_PLAY_PAUSE,
        "pausar": VK_MEDIA_PLAY_PAUSE,
        "reanudar": VK_MEDIA_PLAY_PAUSE,
        "next": VK_MEDIA_NEXT_TRACK,
        "siguiente": VK_MEDIA_NEXT_TRACK,
        "previous": VK_MEDIA_PREV_TRACK,
        "anterior": VK_MEDIA_PREV_TRACK,
    }

    if act in ("mute", "silenciar"):
        if set_master_mute(True) is not None:
            return ToolResult(ok=True, output="Audio silenciado.")
        _send_vk(VK_VOLUME_MUTE)
        return ToolResult(ok=True, output="Silencio alternado.")

    if act in ("unmute", "quitar_silencio"):
        if set_master_mute(False) is not None:
            return ToolResult(ok=True, output="Silencio desactivado.")
        _send_vk(VK_VOLUME_MUTE)
        return ToolResult(ok=True, output="Silencio alternado.")

    if act in ("volume_up", "subir_volumen"):
        pct, _muted = adjust_master_volume(+10)
        if pct is not None:
            return ToolResult(ok=True, output=f"Volumen subido a {pct}%.")
        for _ in range(4):
            _send_vk(VK_VOLUME_UP)
            time.sleep(0.04)
        return ToolResult(ok=True, output="Volumen subido.")

    if act in ("volume_down", "bajar_volumen"):
        pct, _muted = adjust_master_volume(-10)
        if pct is not None:
            return ToolResult(ok=True, output=f"Volumen bajado a {pct}%.")
        for _ in range(4):
            _send_vk(VK_VOLUME_DOWN)
            time.sleep(0.04)
        return ToolResult(ok=True, output="Volumen bajado.")

    vk = mapping.get(act)
    if vk is None:
        return ToolResult(
            ok=False,
            output=f"Acción no reconocida '{action}'. Usa: play_pause, next, previous, volume_up, volume_down o mute.",
        )

    _send_vk(vk)
    return ToolResult(ok=True, output=f"Comando multimedia ejecutado en Spotify: {act}.")


def _find_library_items(win) -> list[tuple[str, Any, Any]]:
    """Extrae elementos clicables del panel izquierdo ('Tu biblioteca') de Spotify vía UIA."""
    items = []
    win_rect = win.rectangle()
    sidebar_max_x = win_rect.left + max(420, int(win_rect.width() * 0.34))
    bottom_bar_y = win_rect.bottom - 115
    top_bar_y = win_rect.top + 95

    deadline = time.monotonic() + 3.5
    for elem in win.descendants():
        if time.monotonic() > deadline:
            break
        try:
            ctype = elem.element_info.control_type
            if ctype not in ("Button", "ListItem", "TreeItem", "Hyperlink", "Group", "Text"):
                continue
            name = (elem.window_text() or "").strip()
            if not name or len(name) < 2:
                continue
            rect = elem.rectangle()
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            if rect.left >= win_rect.left and rect.left <= sidebar_max_x and top_bar_y <= rect.top <= bottom_bar_y:
                items.append((name, elem, rect))
        except Exception:
            continue
    return items


def spotify_list_library(**_ignored: Any) -> ToolResult:
    """Lista las playlists visibles en el panel 'Tu biblioteca' de Spotify."""
    spotify_open()
    time.sleep(0.6)
    win = _get_spotify_uia_window()
    if win is None:
        return ToolResult(ok=False, output="No pude acceder a la ventana de Spotify.")
    items = _find_library_items(win)
    names = []
    seen = set()
    for name, _, _ in items:
        low = name.lower()
        if low in seen or low in ("tu biblioteca", "your library", "crear", "create", "buscar en tu biblioteca"):
            continue
        seen.add(low)
        names.append(name)
    return ToolResult(ok=True, output={"library_items": names[:35]})


def _try_click_spotify_play_uia(main_panel_only: bool = True) -> bool:
    """Localiza y pulsa el botón principal de reproducción (verde) de una playlist o resultado en Spotify."""
    try:
        win = _get_spotify_uia_window()
        if win is None:
            return False
        win_rect = win.rectangle()
        bottom_bar_y = win_rect.bottom - 125
        min_x = win_rect.left + (260 if main_panel_only else 0)

        buttons = win.descendants(control_type="Button")
        candidates = []
        for btn in buttons:
            try:
                name = (btn.window_text() or "").strip()
                nl = name.lower()
                if not name:
                    continue
                if nl.startswith("reproducir ") or nl.startswith("play ") or nl in ("reproducir", "play"):
                    rect = btn.rectangle()
                    if (
                        rect.width() > 0
                        and rect.height() > 0
                        and rect.left >= min_x
                        and win_rect.top + 80 < rect.top < bottom_bar_y
                    ):
                        # Dar prioridad al botón grande de cabecera de playlist (width >= 40)
                        is_big = 0 if rect.width() >= 42 else 1
                        candidates.append((is_big, rect.top, rect.left, btn, name))
            except Exception:
                continue

        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1], x[2]))
            chosen = candidates[0][3]
            chosen_name = candidates[0][4]
            logger.info("Pulsando botón Play UIA en Spotify: %s", chosen_name)
            chosen.click_input()
            return True
    except Exception as exc:
        logger.debug("UIA Play en Spotify falló: %s", exc)
    return False


def spotify_play_library(playlist_name: str, auto_play: bool = True) -> ToolResult:
    """Abre y reproduce una playlist PROPIA del usuario desde 'Tu biblioteca' en Spotify."""
    clean_name = _clean_playlist_name(playlist_name)
    target_norm = _norm(clean_name)
    if not target_norm:
        return ToolResult(ok=False, output="Indica el nombre de la playlist de tu biblioteca.")

    spotify_open()
    time.sleep(0.8)
    focus_window("Spotify")
    win = _get_spotify_uia_window()
    if win is None:
        return ToolResult(ok=False, output="No pude encontrar la ventana de Spotify.")

    def _match_in_sidebar():
        sidebar_items = _find_library_items(win)
        matches = []
        for name, elem, rect in sidebar_items:
            nn = _norm(name)
            if not nn:
                continue
            if target_norm == nn:
                matches.append((100, name, elem, rect))
            elif target_norm in nn or nn in target_norm:
                matches.append((80 - abs(len(nn) - len(target_norm)) * 0.2, name, elem, rect))
        matches.sort(key=lambda x: x[0], reverse=True)
        return matches

    matches = _match_in_sidebar()

    # Si no está visible en el scroll actual de la biblioteca, usar el buscador interno de 'Tu biblioteca'
    if not matches:
        try:
            search_lib_btn = None
            for name, elem, rect in _find_library_items(win):
                nl = name.lower()
                if "buscar en tu biblioteca" in nl or "search in your library" in nl or nl == "buscar":
                    search_lib_btn = elem
                    break
            if search_lib_btn is not None:
                search_lib_btn.click_input()
                time.sleep(0.35)
                try:
                    prev_clip = pyperclip.paste()
                except Exception:
                    prev_clip = None
                pyperclip.copy(clean_name)
                pyautogui.hotkey("ctrl", "a")
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.9)
                if prev_clip is not None:
                    try:
                        pyperclip.copy(prev_clip)
                    except Exception:
                        pass
                matches = _match_in_sidebar()
        except Exception as exc:
            logger.debug("Búsqueda interna en Tu biblioteca falló: %s", exc)

    if not matches:
        return ToolResult(
            ok=False,
            output=(
                f"No encontré ninguna playlist llamada '{clean_name}' en 'Tu biblioteca' de Spotify. "
                "Asegúrate de que el panel izquierdo 'Tu biblioteca' esté expandido o verifica el nombre exacto."
            ),
        )

    _, matched_name, matched_elem, matched_rect = matches[0]
    try:
        cx = int((matched_rect.left + matched_rect.right) / 2)
        cy = int((matched_rect.top + matched_rect.bottom) / 2)
        pyautogui.click(cx, cy)
        time.sleep(1.3)
        played = False
        if auto_play:
            played = _try_click_spotify_play_uia(main_panel_only=True)
            if not played:
                # Doble clic como respaldo si no apareció el botón Play en UIA
                pyautogui.doubleClick(cx, cy)
                played = True
        return ToolResult(
            ok=True,
            output=f"Abrí tu playlist '{matched_name}' desde Tu biblioteca de Spotify{' y comencé a reproducirla' if played else ''}.",
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"Encontré '{matched_name}' en tu biblioteca, pero falló al abrirla: {exc}")


def spotify_play_search(query: str, auto_play: bool = True) -> ToolResult:
    """Busca y reproduce una canción, artista o álbum en el catálogo PÚBLICO global de Spotify."""
    q = query.strip()
    if not q:
        return ToolResult(ok=False, output="Debes indicar qué canción o artista buscar en Spotify.")

    spotify_open()
    time.sleep(0.9)
    focus_window("Spotify")
    time.sleep(0.35)

    try:
        try:
            prev_clip = pyperclip.paste()
        except Exception:
            prev_clip = None

        encoded = urllib.parse.quote(q)
        try:
            import os

            os.startfile(f"spotify:search:{encoded}")  # type: ignore[attr-defined]
        except Exception:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            subprocess.Popen(
                ["cmd", "/c", "start", "", f"spotify:search:{encoded}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **hidden_subprocess_kwargs(),
            )
        time.sleep(2.2)
        focus_window("Spotify")

        if auto_play:
            played_via_uia = _try_click_spotify_play_uia(main_panel_only=True)
            if not played_via_uia:
                pyperclip.copy(q)
                pyautogui.hotkey("ctrl", "k")
                time.sleep(0.45)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(1.3)
                pyautogui.hotkey("shift", "enter")
                time.sleep(0.4)
                pyautogui.press("enter")

        if prev_clip is not None:
            try:
                pyperclip.copy(prev_clip)
            except Exception:
                pass

        return ToolResult(
            ok=True,
            output=f"Busqué '{q}' en el catálogo de Spotify y envié la orden de reproducción.",
        )
    except Exception as exc:
        logger.exception("Error reproduciendo '%s' en Spotify", q)
        return ToolResult(ok=False, output=f"Error al controlar Spotify: {exc}")


def register_spotify_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="spotify_open",
            description="Abre o enfoca la aplicación local de Spotify.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=spotify_open,
        )
    )
    registry.register(
        ToolSpec(
            name="spotify_list_library",
            description="Lista las playlists propias visibles en el panel 'Tu biblioteca' del usuario en Spotify.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=spotify_list_library,
        )
    )
    registry.register(
        ToolSpec(
            name="spotify_play_library",
            description="Abre y reproduce una playlist PROPIA creada por el usuario en 'Tu biblioteca' de Spotify (úsala SIEMPRE que pida 'mi lista', 'mi playlist', 'en mi biblioteca').",
            parameters={
                "type": "object",
                "properties": {
                    "playlist_name": {
                        "type": "string",
                        "description": "Nombre corto de la playlist en Tu biblioteca (ej. 'ACDC', 'Gym', 'Rock'). NO incluyas palabras como 'mi playlist'.",
                    },
                    "auto_play": {"type": "boolean", "description": "Si true (por defecto), inicia reproducción."},
                },
                "required": ["playlist_name"],
            },
            handler=spotify_play_library,
        )
    )
    registry.register(
        ToolSpec(
            name="spotify_play_search",
            description="Busca y reproduce una canción, artista o álbum en el catálogo PÚBLICO global de Spotify (NO usar para playlists propias de la biblioteca).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Canción o artista a buscar."},
                    "auto_play": {"type": "boolean", "description": "Si true, reproduce automáticamente."},
                },
                "required": ["query"],
            },
            handler=spotify_play_search,
        )
    )
    registry.register(
        ToolSpec(
            name="spotify_control",
            description="Controla Spotify localmente: pausar/reanudar, siguiente, anterior o volumen.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"],
                    }
                },
                "required": ["action"],
            },
            handler=spotify_control,
        )
    )
