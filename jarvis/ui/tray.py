"""Ícono en la bandeja del sistema (System Tray) para ejecución 24/7 en Windows 11."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw, ImageFont

from jarvis.config import PROJECT_ROOT
from jarvis.core.state import AgentState, StateManager
from jarvis.ui.autostart import is_autostart_enabled, set_autostart

logger = logging.getLogger(__name__)

STATE_COLORS: dict[AgentState, tuple[int, int, int]] = {
    AgentState.STARTING: (100, 116, 139),    # Slate
    AgentState.LISTENING: (34, 197, 94),     # Verde vivo
    AgentState.RECORDING: (14, 165, 233),    # Azul celeste
    AgentState.THINKING: (168, 85, 247),     # Púrpura
    AgentState.EXECUTING: (249, 115, 22),    # Naranja
    AgentState.SPEAKING: (20, 184, 166),     # Turquesa
    AgentState.CONFIRMING: (234, 179, 8),    # Amarillo alerta
    AgentState.PAUSED: (113, 113, 122),      # Gris
    AgentState.ERROR: (239, 68, 68),         # Rojo
    AgentState.STOPPED: (63, 63, 70),
}


def render_tray_icon(state: AgentState, size: int = 64) -> Image.Image:
    """Genera un ícono circular limpio con color de estado y la inicial 'J'."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    color = STATE_COLORS.get(state, (34, 197, 94))

    # Fondo oscuro con anillo del color del estado
    pad = 4
    draw.ellipse((pad, pad, size - pad, size - pad), fill=(18, 22, 30, 255), outline=color, width=6)

    # Punto central / letra J
    cx, cy = size // 2, size // 2
    try:
        font = ImageFont.truetype("segoeui.ttf", int(size * 0.48))
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), "J", font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2, cy - th / 2 - 3), "J", fill=color, font=font)
    return img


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
    ) -> None:
        self.state = state
        self.log_file = log_file
        self.on_open_browser = on_open_browser
        self.on_reset_memory = on_reset_memory
        self.on_release_vram = on_release_vram
        self.on_exit = on_exit
        self._icon: Optional[pystray.Icon] = None
        self._state_icons: dict[AgentState, Image.Image] = {s: render_tray_icon(s) for s in AgentState}

    def _on_state_change(self, new_state: AgentState, detail: str) -> None:
        if self._icon is None:
            return
        try:
            self._icon.icon = self._state_icons.get(new_state, self._state_icons[AgentState.LISTENING])
            self._icon.title = f"Jarvis — {new_state.value.capitalize()}"
            self._icon.update_menu()
        except Exception:
            logger.debug("No se pudo actualizar ícono de bandeja")

    def _toggle_pause(self, icon, item) -> None:
        if self.state.is_paused:
            self.state.resume()
        else:
            self.state.pause()

    def _talk_now(self, icon, item) -> None:
        if self.state.is_paused:
            self.state.resume()
        self.state.trigger_manual_listen()

    def _toggle_autostart(self, icon, item) -> None:
        set_autostart(not is_autostart_enabled())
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
        vbs = PROJECT_ROOT / "start_jarvis_chat.vbs"
        if vbs.exists():
            subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(PROJECT_ROOT))
        else:
            py = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
            exe = str(py) if py.exists() else "pythonw.exe"
            subprocess.Popen([exe, str(PROJECT_ROOT / "run_jarvis.py"), "--chat"], cwd=str(PROJECT_ROOT))

    def _open_gems_folder(self, icon, item) -> None:
        subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "memory")])

    def _open_fast_edge(self, icon, item) -> None:
        bat = PROJECT_ROOT / "start_edge_jarvis.bat"
        if bat.exists():
            subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000)
        else:
            self.on_open_browser()

    def _exit_app(self, icon, item) -> None:
        self.on_exit()
        if self._icon:
            self._icon.stop()

    def build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: f"Estado: {self.state.state.value.capitalize()}",
                lambda icon, item: None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Abrir chat y panel de control", self._open_chat_window),
            pystray.MenuItem("Hablar ahora (activar)", self._talk_now),
            pystray.MenuItem(
                lambda item: "Reanudar escucha" if self.state.is_paused else "Pausar escucha",
                self._toggle_pause,
            ),
            pystray.MenuItem("Abrir Edge rápido con Jarvis (CDP)", self._open_fast_edge),
            pystray.MenuItem("Abrir carpeta de Gems y Memoria", self._open_gems_folder),
            pystray.MenuItem("Liberar VRAM ahora (Modo Juego - 0 MB)", lambda i, it: self.on_release_vram()),
            pystray.MenuItem("Reiniciar memoria de conversación", lambda i, it: self.on_reset_memory()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Iniciar automáticamente con Windows",
                self._toggle_autostart,
                checked=lambda item: is_autostart_enabled(),
            ),
            pystray.MenuItem("Ver archivo de logs", self._open_logs),
            pystray.MenuItem("Abrir carpeta de Jarvis", self._open_folder),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir de Jarvis", self._exit_app),
        )

    def run(self) -> None:
        """Inicia el bucle del ícono en la bandeja del sistema (bloqueante en el hilo principal)."""
        self.state.subscribe(self._on_state_change)
        self._icon = pystray.Icon(
            name="JarvisLocalAssistant",
            icon=self._state_icons[self.state.state],
            title=f"Jarvis — {self.state.state.value.capitalize()}",
            menu=self.build_menu(),
        )
        self._icon.run()

    def stop(self) -> None:
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
