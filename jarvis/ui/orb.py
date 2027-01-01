"""Mini-widget flotante ('Orbe') siempre encima que refleja el estado en vivo del asistente."""

from __future__ import annotations

import logging
import subprocess
import tkinter as tk
from typing import Callable, Optional

from jarvis.config import PROJECT_ROOT, ThemeConfig
from jarvis.core.state import AgentState, StateManager

logger = logging.getLogger(__name__)

_CHROMA = "#010203"


def _state_hex(state: AgentState, theme: Optional[ThemeConfig]) -> str:
    if theme is not None:
        m = {
            AgentState.LISTENING: theme.state_listening,
            AgentState.RECORDING: theme.state_recording,
            AgentState.THINKING: theme.state_thinking,
            AgentState.EXECUTING: theme.state_executing,
            AgentState.SPEAKING: theme.state_speaking,
            AgentState.CONFIRMING: theme.state_confirming,
            AgentState.PAUSED: theme.state_paused,
            AgentState.ERROR: theme.state_error,
            AgentState.STARTING: theme.accent,
        }
        return m.get(state, theme.accent)
    defaults = {
        AgentState.LISTENING: "#22c55e",
        AgentState.RECORDING: "#0ea5e9",
        AgentState.THINKING: "#a855f7",
        AgentState.EXECUTING: "#f59e0b",
        AgentState.SPEAKING: "#14b8a6",
        AgentState.CONFIRMING: "#eab308",
        AgentState.PAUSED: "#71717a",
        AgentState.ERROR: "#ef4444",
    }
    return defaults.get(state, "#38bdf8")


class FloatingOrbWidget:
    """Bolita translúcida draggable y siempre visible (click = hablar, doble click = abrir Studio)."""

    def __init__(
        self,
        parent: tk.Misc,
        state: StateManager,
        theme: Optional[ThemeConfig] = None,
        on_invoke: Optional[Callable[[], None]] = None,
        on_cancel: Optional[Callable[[], None]] = None,
        on_hide: Optional[Callable[[], None]] = None,
        size: int = 58,
    ) -> None:
        self.parent = parent
        self.state = state
        self.theme = theme
        self.on_invoke = on_invoke
        self.on_cancel = on_cancel
        self.on_hide = on_hide
        self.size = size
        self._win: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._drag_off = (0, 0)
        self._moved = False
        self._visible = False
        self._pulse_phase = 0
        self._tick_job: Optional[str] = None
        self._menu: Optional[tk.Menu] = None

    @property
    def is_visible(self) -> bool:
        return self._visible and self._win is not None and self._win.winfo_exists()

    def show(self) -> None:
        if self.is_visible:
            return
        win = tk.Toplevel(self.parent)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.90)
        win.configure(bg=_CHROMA)
        try:
            win.wm_attributes("-transparentcolor", _CHROMA)
        except Exception:
            pass

        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(20, sw - self.size - 28)
        y = max(20, sh - self.size - 86)
        win.geometry(f"{self.size}x{self.size}+{x}+{y}")

        c = tk.Canvas(win, width=self.size, height=self.size, bg=_CHROMA, highlightthickness=0, bd=0, cursor="hand2")
        c.pack(fill=tk.BOTH, expand=True)

        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Double-Button-1>", lambda _e: self._open_studio())
        c.bind("<Button-3>", self._show_menu)

        self._win = win
        self._canvas = c
        self._visible = True
        self._tick()

    def hide(self) -> None:
        self._visible = False
        if self._tick_job is not None and self._win is not None:
            try:
                self._win.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        self._menu = None
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
        self._win = None
        self._canvas = None

    def set_theme(self, theme: Optional[ThemeConfig]) -> None:
        self.theme = theme
        if self.is_visible:
            self._draw()

    def _on_press(self, e: tk.Event) -> None:
        self._drag_off = (e.x, e.y)
        self._moved = False

    def _on_drag(self, e: tk.Event) -> None:
        if self._win is None:
            return
        self._moved = True
        nx = e.x_root - self._drag_off[0]
        ny = e.y_root - self._drag_off[1]
        self._win.geometry(f"+{nx}+{ny}")

    def _on_release(self, _e: tk.Event) -> None:
        if not self._moved and self.on_invoke is not None:
            self.on_invoke()

    def _open_studio(self) -> None:
        try:
            self.parent.deiconify()
            self.parent.lift()
            self.parent.focus_force()
        except Exception:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            vbs = PROJECT_ROOT / "start_jarvis_chat.vbs"
            if vbs.exists():
                subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(PROJECT_ROOT), **hidden_subprocess_kwargs())

    def _show_menu(self, e: tk.Event) -> None:
        if self._win is None:
            return
        if self._menu is None:
            menu = tk.Menu(self._win, tearoff=0, bg="#141822", fg="#f1f4f9", activebackground="#232a3b")
            menu.add_command(label="Hablar ahora", command=lambda: self.on_invoke() if self.on_invoke else None)
            menu.add_command(label="Cancelar operación", command=lambda: self.on_cancel() if self.on_cancel else None)
            menu.add_command(label="Abrir Studio", command=self._open_studio)
            menu.add_separator()
            menu.add_command(label="Ocultar orbe", command=lambda: (self.hide(), self.on_hide() if self.on_hide else None))
            self._menu = menu
        self._menu.tk_popup(e.x_root, e.y_root)

    def _draw(self) -> None:
        c = self._canvas
        if c is None or not c.winfo_exists():
            return
        c.delete("all")
        s = self.size
        cx = cy = s / 2.0
        st = self.state.state
        ring = _state_hex(st, self.theme)
        accent = getattr(self.theme, "accent", "#38bdf8") if self.theme else "#38bdf8"

        # Pulso sutil cuando piensa, escucha comando o habla
        extra = (self._pulse_phase % 6) * 0.45 if st in (AgentState.THINKING, AgentState.EXECUTING, AgentState.RECORDING, AgentState.SPEAKING) else 0.0
        r_outer = s * 0.44 + extra * 0.4
        r_inner = s * 0.31

        # Anillo exterior luminoso del estado
        c.create_oval(cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer, fill="#090b10", outline=ring, width=3)
        # Núcleo con color del tema
        c.create_oval(cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner, fill="#0d131f", outline=accent, width=2)
        c.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill=ring, outline="")

    def _tick(self) -> None:
        self._tick_job = None
        if not self.is_visible or self._win is None:
            return
        self._pulse_phase += 1
        self._draw()
        self._tick_job = self._win.after(220, self._tick)
