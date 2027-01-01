"""Ícono en la bandeja del sistema (System Tray) para ejecución 24/7 en Windows 11."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw

from jarvis.config import PROJECT_ROOT, ThemeConfig
from jarvis.core.state import AgentState, StateManager
from jarvis.ui.autostart import is_autostart_enabled, set_autostart
from jarvis.ui.logo_theme import recolor_logo_image

logger = logging.getLogger(__name__)

DEFAULT_STATE_COLORS: dict[AgentState, tuple[int, int, int]] = {
    AgentState.STARTING: (100, 116, 139),    # Slate
    AgentState.LISTENING: (34, 197, 94),     # Verde vivo
    AgentState.RECORDING: (14, 165, 233),    # Azul celeste
    AgentState.THINKING: (168, 85, 247),     # Púrpura
    AgentState.EXECUTING: (245, 158, 11),    # Ámbar
    AgentState.SPEAKING: (20, 184, 166),     # Turquesa
    AgentState.CONFIRMING: (234, 179, 8),    # Amarillo alerta
    AgentState.PAUSED: (113, 113, 122),      # Gris
    AgentState.ERROR: (239, 68, 68),         # Rojo
    AgentState.STOPPED: (63, 63, 70),
}

_LOGO_PNG = Path(__file__).resolve().parent / "jarvis_logo.png"


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def state_colors_from_theme(theme: Optional[ThemeConfig]) -> dict[AgentState, tuple[int, int, int]]:
    """Convierte ThemeConfig en mapa RGB por estado del agente."""
    colors = dict(DEFAULT_STATE_COLORS)
    if theme is None:
        return colors
    colors[AgentState.LISTENING] = _hex_to_rgb(theme.state_listening, colors[AgentState.LISTENING])
    colors[AgentState.RECORDING] = _hex_to_rgb(theme.state_recording, colors[AgentState.RECORDING])
    colors[AgentState.THINKING] = _hex_to_rgb(theme.state_thinking, colors[AgentState.THINKING])
    colors[AgentState.EXECUTING] = _hex_to_rgb(theme.state_executing, colors[AgentState.EXECUTING])
    colors[AgentState.SPEAKING] = _hex_to_rgb(theme.state_speaking, colors[AgentState.SPEAKING])
    colors[AgentState.CONFIRMING] = _hex_to_rgb(theme.state_confirming, colors[AgentState.CONFIRMING])
    colors[AgentState.PAUSED] = _hex_to_rgb(theme.state_paused, colors[AgentState.PAUSED])
    colors[AgentState.ERROR] = _hex_to_rgb(theme.state_error, colors[AgentState.ERROR])
    return colors


def render_tray_icon(
    state: AgentState,
    size: int = 64,
    theme: Optional[ThemeConfig] = None,
    mandala_mode: Optional[str] = None,
) -> Image.Image:
    """Genera el ícono del tray basado en el modelo matemático y paleta activos con aro y punto de estado."""
    colors = state_colors_from_theme(theme)
    color = colors.get(state, (34, 197, 94))

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # Fondo circular oscuro + aro del color del estado actual
    pad = 2
    ring_w = max(4, size // 14)
    draw.ellipse((pad, pad, size - pad - 1, size - pad - 1), fill=(9, 11, 16, 255))

    # Incrustar el logo mandala recoloreado al acento del tema actual
    inner_margin = pad + ring_w + 1
    inner_size = max(16, size - inner_margin * 2)
    accent_hex = getattr(theme, "accent", "#f59e0b") if theme is not None else "#f59e0b"
    try:
        logo = recolor_logo_image(accent_hex, size=inner_size, mode=mandala_mode)
        if logo is not None:
            # Recortar circularmente para que encaje limpio dentro del anillo
            mask = Image.new("L", (inner_size, inner_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, inner_size - 1, inner_size - 1), fill=255)
            # En estado pausado, atenuar ligeramente el mandala
            if state in (AgentState.PAUSED, AgentState.STOPPED):
                r, g, b, a = logo.split()
                a = a.point(lambda v: int(v * 0.45))
                logo = Image.merge("RGBA", (r, g, b, a))
            canvas.paste(logo, (inner_margin, inner_margin), mask)
    except Exception:
        logger.debug("No se pudo cargar jarvis_logo.png para tray; usando anillo simple.")

    # Dibujar el anillo exterior del color de estado
    draw.ellipse(
        (pad, pad, size - pad - 1, size - pad - 1),
        outline=(*color, 255),
        width=ring_w,
    )

    # Punto indicador de estado en esquina inferior derecha (muy legible incluso a 16x16)
    dot_r = max(5, int(size * 0.17))
    dx, dy = size - dot_r - 2, size - dot_r - 2
    draw.ellipse(
        (dx - dot_r - 2, dy - dot_r - 2, dx + dot_r + 2, dy + dot_r + 2),
        fill=(9, 11, 16, 255),
    )
    draw.ellipse(
        (dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r),
        fill=(*color, 255),
    )
    return canvas


class JarvisTray:
    """Gestiona el ícono de la bandeja del sistema y las acciones rápidas del usuario."""

    def __init__(
        self,
        state: StateManager,
        log_file: Path,
        on_open_browser: Callable[[], None],
        on_reset_memory: Callable[[], None],
        on_release_vram: Callable[[], None],
        on_exit: Callable[[], None],
        theme: Optional[ThemeConfig] = None,
        assistant_name: str = "Jarvis",
        on_cancel: Optional[Callable[[], None]] = None,
        mandala_mode: Optional[str] = None,
        on_open_chat: Optional[Callable[[], None]] = None,
        config_path: Optional[Path] = None,
        on_config_changed: Optional[Callable[[], None]] = None,
    ) -> None:
        self.state = state
        self.log_file = log_file
        self.on_open_browser = on_open_browser
        self.on_reset_memory = on_reset_memory
        self.on_release_vram = on_release_vram
        self.on_exit = on_exit
        self.on_cancel = on_cancel
        self.on_open_chat = on_open_chat
        self.config_path = config_path
        self.on_config_changed = on_config_changed
        self.theme = theme
        self.mandala_mode = mandala_mode
        self.assistant_name = (assistant_name or "Jarvis").strip()
        self._icon: Optional[pystray.Icon] = None
        self._silent_cache: Optional[tuple[float, bool]] = None
        self._autostart_cache: Optional[tuple[float, bool]] = None
        self._state_icons: dict[AgentState, Image.Image] = {
            s: render_tray_icon(s, theme=self.theme, mandala_mode=self.mandala_mode) for s in AgentState
        }

    def reload_theme(
        self,
        theme: Optional[ThemeConfig],
        assistant_name: Optional[str] = None,
        mandala_mode: Optional[str] = None,
    ) -> None:
        """Regenera los íconos del tray al cambiar el modelo matemático, la paleta o el nombre."""
        self.theme = theme
        if mandala_mode is not None:
            self.mandala_mode = mandala_mode
        if assistant_name:
            self.assistant_name = assistant_name.strip()
        self._state_icons = {
            s: render_tray_icon(s, theme=self.theme, mandala_mode=self.mandala_mode) for s in AgentState
        }
        if self._icon is not None:
            try:
                cur = self.state.state
                self._icon.icon = self._state_icons.get(cur, self._state_icons[AgentState.LISTENING])
                self._icon.title = f"{self.assistant_name} — {cur.value.capitalize()}"
                self._icon.update_menu()
            except Exception:
                logger.debug("No se pudo refrescar el ícono del tray")

    def _on_state_change(self, new_state: AgentState, detail: str) -> None:
        if self._icon is None:
            return
        try:
            self._icon.icon = self._state_icons.get(new_state, self._state_icons[AgentState.LISTENING])
            short_detail = (detail or "").strip()
            if new_state in (AgentState.ERROR, AgentState.STARTING) and short_detail:
                self._icon.title = f"{self.assistant_name} — {new_state.value.capitalize()}: {short_detail}"[:120]
            else:
                self._icon.title = f"{self.assistant_name} — {new_state.value.capitalize()}"
            self._icon.update_menu()
        except Exception:
            logger.debug("No se pudo actualizar ícono de bandeja")

    def _toggle_pause(self, icon, item) -> None:
        if self.state.is_paused:
            self.state.resume()
        else:
            self.state.pause()

    def _toggle_silent_mode(self, icon, item) -> None:
        try:
            from jarvis.config import load_config, save_config
            import time

            cfg = load_config(self.config_path)
            new_val = not bool(getattr(cfg.ui, "silent_mode", False))
            cfg.ui.silent_mode = new_val
            save_config(cfg, self.config_path)
            self._silent_cache = (time.monotonic(), new_val)
            if self.on_config_changed is not None:
                try:
                    self.on_config_changed()
                except Exception:
                    pass
            if self._icon:
                self._icon.update_menu()
        except Exception:
            pass

    def _is_silent_mode(self) -> bool:
        import time

        now = time.monotonic()
        if self._silent_cache is not None and (now - self._silent_cache[0]) < 2.0:
            return self._silent_cache[1]
        try:
            from jarvis.config import load_config

            val = bool(getattr(load_config(self.config_path).ui, "silent_mode", False))
            self._silent_cache = (now, val)
            return val
        except Exception:
            return False

    def _is_autostart_cached(self) -> bool:
        import time

        now = time.monotonic()
        if self._autostart_cache is not None and (now - self._autostart_cache[0]) < 5.0:
            return self._autostart_cache[1]
        val = is_autostart_enabled()
        self._autostart_cache = (now, val)
        return val

    def _talk_now(self, icon, item) -> None:
        if self.state.is_paused:
            self.state.resume()
        self.state.trigger_manual_listen()

    def _cancel_now(self, icon, item) -> None:
        if self.on_cancel is not None:
            self.on_cancel()
        if self._icon:
            self._icon.update_menu()

    def _toggle_autostart(self, icon, item) -> None:
        import time

        new_val = not is_autostart_enabled()
        set_autostart(new_val)
        self._autostart_cache = (time.monotonic(), new_val)
        if self._icon:
            self._icon.update_menu()

    def _open_logs(self, icon, item) -> None:
        if self.log_file.exists():
            os.startfile(str(self.log_file))  # type: ignore[attr-defined]
        else:
            os.startfile(str(self.log_file.parent))  # type: ignore[attr-defined]

    def _open_folder(self, icon, item) -> None:
        subprocess.Popen(["explorer.exe", str(PROJECT_ROOT)])

    def _open_chat_window(self, icon, item) -> None:
        if self.on_open_chat is not None:
            try:
                self.on_open_chat()
                return
            except Exception:
                pass
        from jarvis.core.win_hidden import hidden_subprocess_kwargs

        vbs = PROJECT_ROOT / "start_jarvis_chat.vbs"
        if vbs.exists():
            subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(PROJECT_ROOT), **hidden_subprocess_kwargs())
        else:
            py = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
            exe = str(py) if py.exists() else "pythonw.exe"
            subprocess.Popen([exe, str(PROJECT_ROOT / "run_jarvis.py"), "--chat"], cwd=str(PROJECT_ROOT), **hidden_subprocess_kwargs())

    def _open_gems_folder(self, icon, item) -> None:
        subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "memory")])

    def _open_fast_edge(self, icon, item) -> None:
        from jarvis.core.win_hidden import hidden_subprocess_kwargs

        bat = PROJECT_ROOT / "start_edge_jarvis.bat"
        if bat.exists():
            subprocess.Popen(["cmd", "/c", str(bat)], **hidden_subprocess_kwargs())
        else:
            self.on_open_browser()

    def _exit_app(self, icon, item) -> None:
        self.on_exit()
        if self._icon:
            self._icon.stop()

    def build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: (
                    f"Estado: {self.state.state.value.capitalize()} — {self.state.detail}"
                    if self.state.state in (AgentState.ERROR, AgentState.STARTING) and self.state.detail
                    else f"Estado: {self.state.state.value.capitalize()}"
                ),
                lambda icon, item: None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Abrir chat y panel de control", self._open_chat_window, default=True),
            pystray.MenuItem("Buscar actualizaciones (GitHub)", self._open_chat_window),
            pystray.MenuItem("Hablar ahora (activar)", self._talk_now),
            pystray.MenuItem(
                "Cancelar operación actual",
                self._cancel_now,
                enabled=lambda item: self.state.state in (
                    AgentState.THINKING,
                    AgentState.EXECUTING,
                    AgentState.SPEAKING,
                    AgentState.RECORDING,
                    AgentState.CONFIRMING,
                ),
            ),
            pystray.MenuItem(
                lambda item: "Reanudar escucha" if self.state.is_paused else "Pausar escucha",
                self._toggle_pause,
            ),
            pystray.MenuItem(
                "Modo silencio (solo texto)",
                self._toggle_silent_mode,
                checked=lambda item: self._is_silent_mode(),
            ),
            pystray.MenuItem(lambda item: f"Abrir Edge rápido con {self.assistant_name} (CDP)", self._open_fast_edge),
            pystray.MenuItem("Abrir carpeta de Gems y Memoria", self._open_gems_folder),
            pystray.MenuItem("Liberar VRAM ahora (Modo Juego - 0 MB)", lambda i, it: self.on_release_vram()),
            pystray.MenuItem("Reiniciar memoria de conversación", lambda i, it: self.on_reset_memory()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Iniciar automáticamente con Windows",
                self._toggle_autostart,
                checked=lambda item: self._is_autostart_cached(),
            ),
            pystray.MenuItem("Ver archivo de logs", self._open_logs),
            pystray.MenuItem("Abrir carpeta del asistente", self._open_folder),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda item: f"Salir de {self.assistant_name}", self._exit_app),
        )

    def run(self) -> None:
        """Inicia el bucle del ícono en la bandeja del sistema (bloqueante en el hilo principal)."""
        self.state.subscribe(self._on_state_change)
        self._icon = pystray.Icon(
            name="JarvisLocalAssistant",
            icon=self._state_icons[self.state.state],
            title=f"{self.assistant_name} — {self.state.state.value.capitalize()}",
            menu=self.build_menu(),
        )
        self._icon.run()

    def stop(self) -> None:
        self.state.unsubscribe(self._on_state_change)
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
