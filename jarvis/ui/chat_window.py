"""Ventana de escritorio profesional estilo IDE/Studio (tipo Antigravity) para Jarvis en Windows 11.

Incluye:
- Chat por texto con traza de herramientas y pensamiento opcional.
- Centro de control lateral: Modelo IA, Voz TTS/STT, Skills & MCP, Sistema y VRAM.
- Ventanas emergentes (modales oscuros) explicando cómo añadir modelos de IA (Ollama),
  modelos de voz (Kokoro / Piper / Whisper) y servidores MCP, más descarga integrada (`ollama pull`).
- Control directo para cerrar/descargar el modelo de la VRAM (0 MB en juegos).
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Any, Optional

from jarvis.config import PROJECT_ROOT, save_config
from jarvis.ui.autostart import is_autostart_enabled, set_autostart
from jarvis.voice.audio import list_audio_devices, record_command

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paleta oscura profesional (inspirada en Antigravity / Obsidian Studio)
# ---------------------------------------------------------------------------
BG_CANVAS = "#0b0d12"      # Fondo principal
BG_SIDEBAR = "#10131a"     # Panel lateral
BG_SURFACE = "#151923"     # Header, barras y tarjetas
BG_ELEVATED = "#1b202d"    # Botones / hover sutil
BG_HOVER = "#232a3a"       # Hover activo
BG_INPUT = "#0c0f15"       # Campos de entrada y transcript
FG_PRIMARY = "#eef2f7"     # Texto principal
FG_SECONDARY = "#a3b1c6"   # Texto secundario
FG_MUTED = "#6b7890"       # Etiquetas y timestamps
BORDER = "#242b3a"         # Bordes hairline 1px
BORDER_FOCUS = "#3b76e8"

ACCENT = "#4f8cff"         # Azul eléctrico / índigo
ACCENT_HOVER = "#3b76e8"
ACCENT_SOFT = "#14223d"    # Fondo suave de badges azules
ACCENT_TEXT = "#9cc2ff"

GREEN = "#10b981"
GREEN_SOFT = "#0d2922"
AMBER = "#f59e0b"
AMBER_SOFT = "#2b200d"
RED = "#f43f5e"
RED_SOFT = "#2d1219"
RED_HOVER = "#be123c"
VIOLET = "#a78bfa"


def _enable_dpi_awareness() -> None:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _apply_dark_titlebar(window: tk.Misc) -> None:
    """Activa la barra de título oscura nativa de Windows 11 en la ventana y modales."""
    try:
        import ctypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        val = ctypes.c_int(1)
        # DWMWA_USE_IMMUTABLE_DARK_MODE (20 en Win11 / Win10 20H1+)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


class _DarkModal(tk.Toplevel):
    """Ventana emergente modal oscura con estética uniforme tipo Antigravity."""

    def __init__(self, parent: tk.Tk, title: str, width: int = 640, height: int = 520) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG_CANVAS)
        self.transient(parent)
        self.resizable(True, True)
        self.minsize(480, 360)

        # Centrar sobre la ventana principal
        parent.update_idletasks()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        x = max(20, px + (pw - width) // 2)
        y = max(20, py + (ph - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

        _apply_dark_titlebar(self)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()
        self.focus_set()


class JarvisChatWindow:
    """Interfaz gráfica profesional de chat por texto y centro de control para Jarvis."""

    def __init__(self, app: JarvisApplication, config_path: Optional[str | Path] = None) -> None:
        self.app = app
        self.config_path = config_path
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._panel_visible = True
        self._show_thinking = False
        self._audio_inputs: list[dict[str, Any]] = []
        self._audio_outputs: list[dict[str, Any]] = []
        self._installed_models: list[dict[str, Any]] = []
        self._running_models: list[dict[str, Any]] = []
        self._skill_items: list[dict[str, Any]] = []
        self._gem_items: list[dict[str, str]] = []
        self._speak_var_val = bool(app.config.ui.chat_speak_replies)
        self._last_vram_text = "VRAM: ..."

        # Redirigir confirmación de seguridad a un diálogo gráfico en el hilo de UI
        self.app.safety.confirm_callback = self._gui_confirm

        _enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.title(f"Jarvis Studio — {self.app.config.llm.model}")
        self.root.geometry("1280x810")
        self.root.minsize(960, 640)
        self.root.configure(bg=BG_CANVAS)
        _apply_dark_titlebar(self.root)

        self._setup_styles()
        self._build_header()
        self._build_body()
        self._build_statusbar()
        self._populate_controls_from_config()

        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self._append_welcome_card(
            model=self.app.config.llm.model,
            skills_count=self.app.skills.count(),
            tools_count=len(self.app.registry.list_names()),
            mcp_count=mcp_count,
        )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._drain_queue)
        self.root.after(200, self._refresh_all_async)

    # ------------------------------------------------------------------
    # Estilos y helpers visuales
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
        style.configure("TFrame", background=BG_SIDEBAR)
        style.configure("Surface.TFrame", background=BG_SURFACE)
        style.configure("TLabel", background=BG_SIDEBAR, foreground=FG_PRIMARY)
        style.configure("Muted.TLabel", background=BG_SIDEBAR, foreground=FG_MUTED, font=("Segoe UI", 8))
        style.configure("Sec.TLabel", background=BG_SIDEBAR, foreground=FG_SECONDARY, font=("Segoe UI", 8))
        style.configure("Section.TLabel", background=BG_SIDEBAR, foreground=FG_PRIMARY, font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background=BG_SIDEBAR, foreground=FG_SECONDARY)
        style.map(
            "TCheckbutton",
            background=[("active", BG_SIDEBAR)],
            foreground=[("active", FG_PRIMARY)],
        )
        style.configure("TNotebook", background=BG_SIDEBAR, borderwidth=0, tabmargins=(6, 6, 6, 0))
        style.configure(
            "TNotebook.Tab",
            background=BG_SIDEBAR,
            foreground=FG_MUTED,
            padding=(12, 7),
            borderwidth=0,
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_SURFACE), ("active", BG_ELEVATED)],
            foreground=[("selected", ACCENT_TEXT), ("active", FG_PRIMARY)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_ELEVATED,
            foreground=FG_PRIMARY,
            arrowcolor=FG_SECONDARY,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", FG_PRIMARY)],
            bordercolor=[("focus", BORDER_FOCUS)],
        )
        style.configure(
            "Jarvis.Horizontal.TProgressbar",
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
        bg: str = BG_ELEVATED,
        fg: str = FG_PRIMARY,
        hover_bg: str = BG_HOVER,
        border_color: str = BORDER,
        font: tuple[Any, ...] = ("Segoe UI", 9),
        padx: int = 11,
        pady: int = 5,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            disabledforeground=FG_MUTED,
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            font=font,
            padx=padx,
            pady=pady,
            highlightthickness=1,
            highlightbackground=border_color,
        )
        btn.bind("<Enter>", lambda _e: btn.cget("state") != tk.DISABLED and btn.config(bg=hover_bg))
        btn.bind("<Leave>", lambda _e: btn.config(bg=bg))
        return btn

    def _make_card(self, parent: tk.Misc, title: str = "", padx: int = 10, pady: int = 8) -> tk.Frame:
        outer = tk.Frame(parent, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        outer.pack(fill=tk.X, padx=10, pady=(0, 8))
        if title:
            tk.Label(
                outer,
                text=title.upper(),
                bg=BG_SURFACE,
                fg=FG_MUTED,
                font=("Segoe UI", 7, "bold"),
            ).pack(anchor="w", padx=padx, pady=(7, 2))
        inner = tk.Frame(outer, bg=BG_SURFACE)
        inner.pack(fill=tk.X, padx=padx, pady=(0, pady))
        return inner

    def _make_pill(self, parent: tk.Misc, text: str, bg: str = BG_ELEVATED, fg: str = FG_SECONDARY) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=3,
            highlightthickness=1,
            highlightbackground=BORDER,
        )

    # ------------------------------------------------------------------
    # Header superior estilo Studio
    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        hdr = tk.Frame(self.root, bg=BG_SURFACE, height=56, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        hdr.pack_propagate(False)

        left = tk.Frame(hdr, bg=BG_SURFACE)
        left.pack(side=tk.LEFT, padx=14, pady=8)

        # Emblema minimalista tipo Studio
        logo = tk.Label(
            left,
            text="J",
            bg=ACCENT_SOFT,
            fg=ACCENT_TEXT,
            font=("Segoe UI", 11, "bold"),
            width=2,
            pady=1,
            highlightthickness=1,
            highlightbackground=BORDER_FOCUS,
        )
        logo.pack(side=tk.LEFT, padx=(0, 10))

        title_col = tk.Frame(left, bg=BG_SURFACE)
        title_col.pack(side=tk.LEFT, padx=(0, 14))
        tk.Label(title_col, text="Jarvis Studio", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 11, "bold")).pack(
            anchor="w"
        )
        state_row = tk.Frame(title_col, bg=BG_SURFACE)
        state_row.pack(anchor="w")
        self.status_dot = tk.Label(state_row, text="●", bg=BG_SURFACE, fg=GREEN, font=("Segoe UI", 7))
        self.status_dot.pack(side=tk.LEFT, padx=(0, 4))
        self.status_label = tk.Label(state_row, text="Listo", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8))
        self.status_label.pack(side=tk.LEFT)

        # Pills clicables
        self.model_pill = self._make_pill(left, f"⬡ {self.app.config.llm.model}", bg=ACCENT_SOFT, fg=ACCENT_TEXT)
        self.model_pill.pack(side=tk.LEFT, padx=3)
        self.model_pill.configure(cursor="hand2")
        self.model_pill.bind("<Button-1>", lambda _e: self._open_model_manager_dialog())

        self.vram_pill = self._make_pill(left, "VRAM: ...", bg=BG_ELEVATED, fg=FG_SECONDARY)
        self.vram_pill.pack(side=tk.LEFT, padx=3)
        self.vram_pill.configure(cursor="hand2")
        self.vram_pill.bind("<Button-1>", lambda _e: self._open_vram_dialog())

        self.ollama_pill = self._make_pill(left, "Ollama: ...", bg=BG_ELEVATED, fg=FG_SECONDARY)
        self.ollama_pill.pack(side=tk.LEFT, padx=3)

        right = tk.Frame(hdr, bg=BG_SURFACE)
        right.pack(side=tk.RIGHT, padx=12, pady=8)

        self._make_btn(
            right,
            "⏻ Cerrar modelo (0 MB)",
            self._release_vram_async,
            bg=AMBER_SOFT,
            fg="#fcd34d",
            hover_bg="#3f2d0f",
            border_color="#5a4116",
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=4,
        ).pack(side=tk.LEFT, padx=3)
        self._make_btn(
            right,
            "↻ Refrescar",
            self._refresh_all_async,
            font=("Segoe UI", 8),
            padx=9,
            pady=4,
        ).pack(side=tk.LEFT, padx=3)
        self._make_btn(
            right,
            "＋ Nuevo chat",
            self._clear_chat,
            font=("Segoe UI", 8),
            padx=9,
            pady=4,
        ).pack(side=tk.LEFT, padx=3)
        self._make_btn(
            right,
            "Reiniciar",
            self._restart_jarvis,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=4,
        ).pack(side=tk.LEFT, padx=3)
        self._make_btn(
            right,
            "◧ Panel",
            self._toggle_panel,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=4,
        ).pack(side=tk.LEFT, padx=3)

    # ------------------------------------------------------------------
    # Cuerpo principal: Chat + Inspector derecho
    # ------------------------------------------------------------------

    def _build_body(self) -> None:
        self.body = tk.Frame(self.root, bg=BG_CANVAS)
        self.body.pack(fill=tk.BOTH, expand=True)

        # ---- Panel izquierdo: Chat ----
        self.chat_frame = tk.Frame(self.body, bg=BG_CANVAS)
        self.chat_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 6), pady=(10, 6))

        self.transcript = scrolledtext.ScrolledText(
            self.chat_frame,
            wrap=tk.WORD,
            bg=BG_SIDEBAR,
            fg=FG_PRIMARY,
            insertbackground=ACCENT,
            selectbackground=ACCENT_SOFT,
            selectforeground="#ffffff",
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 10),
            padx=18,
            pady=14,
            spacing3=3,
            state=tk.DISABLED,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.transcript.pack(fill=tk.BOTH, expand=True)

        # Estilos de mensajes tipo IDE/Studio
        self.transcript.tag_configure(
            "welcome_title", foreground="#ffffff", font=("Segoe UI", 11, "bold"), spacing1=2, spacing3=3
        )
        self.transcript.tag_configure("welcome_body", foreground=FG_SECONDARY, font=("Segoe UI", 9), spacing3=6)
        self.transcript.tag_configure(
            "user_hdr", foreground=ACCENT_TEXT, font=("Segoe UI", 8, "bold"), spacing1=12, spacing3=2
        )
        self.transcript.tag_configure(
            "user_msg", foreground="#f8fafc", font=("Segoe UI", 10), lmargin1=14, lmargin2=14, spacing3=2
        )
        self.transcript.tag_configure(
            "bot_hdr", foreground=GREEN, font=("Segoe UI", 8, "bold"), spacing1=12, spacing3=2
        )
        self.transcript.tag_configure(
            "bot_msg", foreground=FG_PRIMARY, font=("Segoe UI", 10), lmargin1=14, lmargin2=14, spacing3=2
        )
        self.transcript.tag_configure(
            "tool_msg", foreground="#fbbf24", font=("Consolas", 8), lmargin1=20, lmargin2=20, spacing1=1
        )
        self.transcript.tag_configure(
            "think_msg", foreground=VIOLET, font=("Segoe UI", 8, "italic"), lmargin1=20, lmargin2=20, spacing1=1
        )
        self.transcript.tag_configure(
            "sys_msg", foreground=FG_MUTED, font=("Segoe UI", 8, "italic"), spacing1=4, spacing3=1
        )
        self.transcript.tag_configure(
            "err_msg", foreground=RED, font=("Segoe UI", 9, "bold"), lmargin1=14, lmargin2=14, spacing1=3
        )

        # Barra compacta de acciones del chat
        chat_tools = tk.Frame(self.chat_frame, bg=BG_CANVAS)
        chat_tools.pack(fill=tk.X, pady=(7, 4))

        self.speak_var = tk.BooleanVar(value=self._speak_var_val)
        ttk.Checkbutton(
            chat_tools,
            text="Leer respuestas en voz alta",
            variable=self.speak_var,
            command=self._on_toggle_speak,
        ).pack(side=tk.LEFT, padx=(2, 14))

        self.show_think_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            chat_tools,
            text="Mostrar pensamiento interno",
            variable=self.show_think_var,
            command=lambda: setattr(self, "_show_thinking", bool(self.show_think_var.get())),
        ).pack(side=tk.LEFT)

        self._make_btn(
            chat_tools, "Guardar chat", self._export_chat, bg=BG_SURFACE, font=("Segoe UI", 8), padx=8, pady=2
        ).pack(side=tk.RIGHT, padx=2)
        self._make_btn(
            chat_tools, "Copiar último", self._copy_last_reply, bg=BG_SURFACE, font=("Segoe UI", 8), padx=8, pady=2
        ).pack(side=tk.RIGHT, padx=2)
        self._make_btn(
            chat_tools, "Detener voz", self._stop_tts, bg=BG_SURFACE, font=("Segoe UI", 8), padx=8, pady=2
        ).pack(side=tk.RIGHT, padx=2)

        # Compositor moderno
        composer = tk.Frame(self.chat_frame, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        composer.pack(fill=tk.X, pady=(2, 0))

        self.input_box = tk.Text(
            composer,
            height=3,
            wrap=tk.WORD,
            bg=BG_INPUT,
            fg="#ffffff",
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 10),
            padx=12,
            pady=9,
        )
        self.input_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=7, pady=7)
        self.input_box.bind("<Return>", self._on_enter_key)
        self.input_box.bind("<Shift-Return>", self._on_shift_enter_key)
        self.input_box.bind("<FocusIn>", lambda _e: composer.config(highlightbackground=BORDER_FOCUS))
        self.input_box.bind("<FocusOut>", lambda _e: composer.config(highlightbackground=BORDER))
        self.input_box.focus_set()

        btn_col = tk.Frame(composer, bg=BG_SURFACE)
        btn_col.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 7), pady=7)

        self.send_btn = self._make_btn(
            btn_col,
            "Enviar  ↵",
            self._send_text_message,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 9, "bold"),
            padx=16,
            pady=7,
        )
        self.send_btn.pack(fill=tk.X, pady=(0, 5))

        self.mic_btn = self._make_btn(
            btn_col,
            "Dictar (voz)",
            self._dictate_once_async,
            bg=BG_ELEVATED,
            font=("Segoe UI", 8),
            padx=10,
            pady=4,
        )
        self.mic_btn.pack(fill=tk.X)

        # ---- Panel derecho: Inspector Studio ----
        self.side_panel = tk.Frame(self.body, bg=BG_SIDEBAR, width=385, highlightthickness=1, highlightbackground=BORDER)
        self.side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 12), pady=(10, 6))
        self.side_panel.pack_propagate(False)

        self.notebook = ttk.Notebook(self.side_panel)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

        self.tab_model = ttk.Frame(self.notebook)
        self.tab_voice = ttk.Frame(self.notebook)
        self.tab_skills = ttk.Frame(self.notebook)
        self.tab_sys = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_model, text="Modelo")
        self.notebook.add(self.tab_voice, text="Voz")
        self.notebook.add(self.tab_skills, text="Skills & MCP")
        self.notebook.add(self.tab_sys, text="Sistema")

        self._build_model_tab()
        self._build_voice_tab()
        self._build_skills_tab()
        self._build_system_tab()

    def _build_statusbar(self) -> None:
        sb = tk.Frame(self.root, bg=BG_SURFACE, height=24, highlightthickness=1, highlightbackground=BORDER)
        sb.pack(side=tk.BOTTOM, fill=tk.X)
        sb.pack_propagate(False)
        self.footer_left = tk.Label(
            sb,
            text="100% Local • Sin APIs externas • Enter envía  |  Shift+Enter nueva línea",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7),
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

    def _build_model_tab(self) -> None:
        f = self.tab_model
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_model = self._make_card(f, "Modelo activo (Ollama)")
        mrow = tk.Frame(c_model, bg=BG_SURFACE)
        mrow.pack(fill=tk.X, pady=(2, 4))
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(mrow, textvariable=self.model_var, state="normal")
        self.model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        self._make_btn(mrow, "↻", self._refresh_models_async, padx=8, pady=3).pack(side=tk.RIGHT, padx=(4, 0))

        self.model_info_lbl = tk.Label(c_model, text="", bg=BG_SURFACE, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w")
        self.model_info_lbl.pack(fill=tk.X, pady=(0, 6))

        m_actions = tk.Frame(c_model, bg=BG_SURFACE)
        m_actions.pack(fill=tk.X)
        self._make_btn(
            m_actions,
            "＋ Añadir / Cambiar modelo...",
            self._open_model_manager_dialog,
            bg=ACCENT_SOFT,
            fg=ACCENT_TEXT,
            hover_bg="#1a2d4f",
            border_color=BORDER_FOCUS,
            font=("Segoe UI", 8, "bold"),
            pady=4,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self._make_btn(
            m_actions,
            "Ver VRAM",
            self._open_vram_dialog,
            font=("Segoe UI", 8),
            pady=4,
        ).pack(side=tk.RIGHT, padx=(3, 0))

        c_params = self._make_card(f, "Parámetros de inferencia")
        grid = tk.Frame(c_params, bg=BG_SURFACE)
        grid.pack(fill=tk.X)
        grid.columnconfigure(1, weight=1)

        self.temp_var = tk.DoubleVar()
        self.ctx_var = tk.StringVar()
        self.predict_var = tk.StringVar()
        self.steps_var = tk.StringVar()
        self.keep_alive_var = tk.StringVar()
        self.base_url_var = tk.StringVar()

        fields = [
            ("Temperatura (0–1.5)", self.temp_var, "scale"),
            ("Contexto (num_ctx)", self.ctx_var, "entry"),
            ("Máx. tokens (predict)", self.predict_var, "entry"),
            ("Máx. pasos agente", self.steps_var, "entry"),
            ("Keep alive (ej. 90s)", self.keep_alive_var, "entry"),
            ("URL de Ollama", self.base_url_var, "entry"),
        ]
        for row, (label, var, kind) in enumerate(fields):
            tk.Label(grid, text=label, bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).grid(
                row=row, column=0, sticky="w", pady=4, padx=(0, 8)
            )
            if kind == "scale":
                tk.Scale(
                    grid,
                    from_=0.0,
                    to=1.5,
                    resolution=0.05,
                    orient=tk.HORIZONTAL,
                    variable=var,
                    bg=BG_SURFACE,
                    fg=FG_PRIMARY,
                    highlightthickness=0,
                    troughcolor=BG_INPUT,
                    activebackground=ACCENT,
                ).grid(row=row, column=1, sticky="ew", pady=2)
            else:
                tk.Entry(
                    grid,
                    textvariable=var,
                    bg=BG_INPUT,
                    fg=FG_PRIMARY,
                    insertbackground=ACCENT,
                    relief=tk.FLAT,
                    font=("Consolas", 9),
                    highlightthickness=1,
                    highlightbackground=BORDER,
                ).grid(row=row, column=1, sticky="ew", pady=3, ipady=3)

        self.think_var = tk.BooleanVar()
        self.warmup_var = tk.BooleanVar()
        tk.Checkbutton(
            c_params,
            text="Activar razonamiento breve (think)",
            variable=self.think_var,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=FG_PRIMARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(6, 1))
        tk.Checkbutton(
            c_params,
            text="Precalentar modelo al iniciar Windows",
            variable=self.warmup_var,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=FG_PRIMARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=1)

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_btn(
            btns,
            "Aplicar y guardar config.yaml",
            self._apply_model_settings,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=3)
        row_vram = tk.Frame(btns, bg=BG_SIDEBAR)
        row_vram.pack(fill=tk.X, pady=2)
        self._make_btn(
            row_vram,
            "Precalentar VRAM",
            self._warmup_async,
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self._make_btn(
            row_vram,
            "⏻ Cerrar modelo (0 MB)",
            self._release_vram_async,
            bg=AMBER_SOFT,
            fg="#fcd34d",
            hover_bg="#3f2d0f",
            border_color="#5a4116",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(3, 0))
        self._make_btn(btns, "Probar conexión con Ollama", self._test_ollama_async, font=("Segoe UI", 8)).pack(
            fill=tk.X, pady=2
        )

    # ------------------------------------------------------------------
    # Tab 2: Voz (TTS / STT / Audio)
    # ------------------------------------------------------------------

    def _build_voice_tab(self) -> None:
        f = self.tab_voice
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_tts = self._make_card(f, "Motor de voz local (TTS — 0 MB VRAM)")
        tk.Label(c_tts, text="Motor", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w")
        self.tts_engine_var = tk.StringVar()
        ttk.Combobox(c_tts, textvariable=self.tts_engine_var, values=["kokoro", "piper"], state="readonly").pack(
            fill=tk.X, pady=(2, 6)
        )

        tk.Label(c_tts, text="Voz Kokoro (español)", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(
            anchor="w"
        )
        self.kokoro_voice_var = tk.StringVar()
        ttk.Combobox(
            c_tts,
            textvariable=self.kokoro_voice_var,
            values=["em_alex", "ef_dora", "em_santa", "af_heart", "am_michael"],
            state="normal",
        ).pack(fill=tk.X, pady=(2, 6))

        tk.Label(c_tts, text="Velocidad", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w")
        self.kokoro_speed_var = tk.DoubleVar()
        tk.Scale(
            c_tts,
            from_=0.7,
            to=1.5,
            resolution=0.02,
            orient=tk.HORIZONTAL,
            variable=self.kokoro_speed_var,
            bg=BG_SURFACE,
            fg=FG_PRIMARY,
            highlightthickness=0,
            troughcolor=BG_INPUT,
            activebackground=ACCENT,
        ).pack(fill=tk.X)

        tk.Label(c_tts, text="Volumen", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w")
        self.tts_vol_var = tk.DoubleVar()
        tk.Scale(
            c_tts,
            from_=0.1,
            to=1.5,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.tts_vol_var,
            bg=BG_SURFACE,
            fg=FG_PRIMARY,
            highlightthickness=0,
            troughcolor=BG_INPUT,
            activebackground=ACCENT,
        ).pack(fill=tk.X, pady=(0, 4))

        self._make_btn(
            c_tts,
            "? Cómo añadir más voces (Kokoro / Piper)",
            self._open_voice_guide_dialog,
            bg=ACCENT_SOFT,
            fg=ACCENT_TEXT,
            hover_bg="#1a2d4f",
            border_color=BORDER_FOCUS,
            font=("Segoe UI", 8, "bold"),
            pady=4,
        ).pack(fill=tk.X, pady=(2, 0))

        c_io = self._make_card(f, "Dispositivos de audio")
        tk.Label(c_io, text="Micrófono (entrada)", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(
            anchor="w"
        )
        self.mic_combo_var = tk.StringVar()
        self.mic_combo = ttk.Combobox(c_io, textvariable=self.mic_combo_var, state="readonly")
        self.mic_combo.pack(fill=tk.X, pady=(2, 6))

        tk.Label(c_io, text="Altavoces / Audífonos (salida)", bg=BG_SURFACE, fg=FG_SECONDARY, font=("Segoe UI", 8)).pack(
            anchor="w"
        )
        self.spk_combo_var = tk.StringVar()
        self.spk_combo = ttk.Combobox(c_io, textvariable=self.spk_combo_var, state="readonly")
        self.spk_combo.pack(fill=tk.X, pady=(2, 4))

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_btn(
            btns,
            "Aplicar y guardar voz",
            self._apply_voice_settings,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=3)
        row_v = tk.Frame(btns, bg=BG_SIDEBAR)
        row_v.pack(fill=tk.X, pady=2)
        self._make_btn(row_v, "Probar voz", self._test_voice_async, font=("Segoe UI", 8)).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_btn(row_v, "↻ Dispositivos", self._refresh_audio_devices, font=("Segoe UI", 8)).pack(
            side=tk.RIGHT, fill=tk.X, expand=True, padx=(3, 0)
        )

    # ------------------------------------------------------------------
    # Tab 3: Skills, Gems & MCP
    # ------------------------------------------------------------------

    def _build_skills_tab(self) -> None:
        f = self.tab_skills
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_gem = self._make_card(f, "Gem activo")
        self.gem_var = tk.StringVar(value="(Ninguno — Jarvis general)")
        self.gem_combo = ttk.Combobox(c_gem, textvariable=self.gem_var, state="readonly")
        self.gem_combo.pack(fill=tk.X, pady=2)
        self.gem_combo.bind("<<ComboboxSelected>>", self._on_select_gem)

        c_mcp = self._make_card(f, "Servidores MCP conectados")
        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self.mcp_summary_lbl = tk.Label(
            c_mcp,
            text=f"{mcp_count} servidor(es) MCP configurado(s)",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self.mcp_summary_lbl.pack(fill=tk.X, pady=(0, 4))
        self._make_btn(
            c_mcp,
            "Gestionar / Añadir servidores MCP...",
            self._open_mcp_guide_dialog,
            bg=ACCENT_SOFT,
            fg=ACCENT_TEXT,
            hover_bg="#1a2d4f",
            border_color=BORDER_FOCUS,
            font=("Segoe UI", 8, "bold"),
            pady=4,
        ).pack(fill=tk.X)

        self.skills_count_lbl = ttk.Label(f, text=f"Skills disponibles ({self.app.skills.count()}):", style="Section.TLabel")
        self.skills_count_lbl.pack(anchor="w", padx=12, pady=(2, 2))

        self.skill_search_var = tk.StringVar()
        self.skill_search_var.trace_add("write", lambda *_: self._filter_skills_list())
        tk.Entry(
            f,
            textvariable=self.skill_search_var,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
        ).pack(fill=tk.X, padx=10, pady=2, ipady=4)

        list_wrap = tk.Frame(f, bg=BG_SIDEBAR)
        list_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        sb = tk.Scrollbar(list_wrap)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.skills_listbox = tk.Listbox(
            list_wrap,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
            font=("Consolas", 8),
            yscrollcommand=sb.set,
        )
        self.skills_listbox.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self.skills_listbox.yview)
        self.skills_listbox.bind("<Double-Button-1>", lambda _e: self._view_selected_skill())

        sbtns = tk.Frame(f, bg=BG_SIDEBAR)
        sbtns.pack(fill=tk.X, padx=10, pady=(2, 8))
        self._make_btn(
            sbtns,
            "Activar / Desactivar skill",
            self._toggle_selected_skill,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 8, "bold"),
        ).pack(fill=tk.X, pady=2)
        row2 = tk.Frame(sbtns, bg=BG_SIDEBAR)
        row2.pack(fill=tk.X)
        self._make_btn(row2, "Ver SKILL.md", self._view_selected_skill, font=("Segoe UI", 8)).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3)
        )
        self._make_btn(row2, "↻ Refrescar", self._refresh_skills, font=("Segoe UI", 8)).pack(
            side=tk.RIGHT, fill=tk.X, expand=True, padx=(3, 0)
        )

    # ------------------------------------------------------------------
    # Tab 4: Sistema
    # ------------------------------------------------------------------

    def _build_system_tab(self) -> None:
        f = self.tab_sys
        tk.Frame(f, bg=BG_SIDEBAR, height=8).pack()

        c_stat = self._make_card(f, "Telemetría local")
        self.sys_status_box = tk.Text(
            c_stat,
            height=9,
            bg=BG_INPUT,
            fg=FG_SECONDARY,
            relief=tk.FLAT,
            font=("Consolas", 8),
            padx=9,
            pady=7,
            state=tk.DISABLED,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.sys_status_box.pack(fill=tk.X, pady=2)

        self.autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        tk.Checkbutton(
            c_stat,
            text="Iniciar Jarvis automáticamente con Windows",
            variable=self.autostart_var,
            command=self._toggle_autostart,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            selectcolor=BG_INPUT,
            activebackground=BG_SURFACE,
            activeforeground=FG_PRIMARY,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(6, 0))

        c_acts = self._make_card(f, "Acciones rápidas")
        self._make_btn(c_acts, "↻ Refrescar todo (config, modelos, skills)", self._refresh_all_async, font=("Segoe UI", 8)).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(c_acts, "Gestionar VRAM y modelos en GPU", self._open_vram_dialog, font=("Segoe UI", 8)).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(c_acts, "Limpiar historial de conversación", self._clear_chat, font=("Segoe UI", 8)).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(c_acts, "Abrir Edge rápido con Jarvis (CDP)", self._open_fast_edge, font=("Segoe UI", 8)).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(
            c_acts,
            "Abrir carpeta de Jarvis",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT)]),
            font=("Segoe UI", 8),
        ).pack(fill=tk.X, pady=2)
        self._make_btn(
            c_acts,
            "Abrir carpeta de Memoria y Gems",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "memory")]),
            font=("Segoe UI", 8),
        ).pack(fill=tk.X, pady=2)
        self._make_btn(c_acts, "Abrir archivo de logs", self._open_logs, font=("Segoe UI", 8)).pack(fill=tk.X, pady=2)

        btns = tk.Frame(f, bg=BG_SIDEBAR)
        btns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_btn(
            btns,
            "Reiniciar Jarvis Studio",
            self._restart_jarvis,
            bg=RED_SOFT,
            fg="#fda4af",
            hover_bg=RED_HOVER,
            border_color="#5b1f2d",
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=2)

    # ------------------------------------------------------------------
    # Ventanas emergentes profesionales (Modelos IA / Voz / VRAM / MCP)
    # ------------------------------------------------------------------

    def _open_model_manager_dialog(self, prefill_model: str = "") -> None:
        win = _DarkModal(self.root, "Gestor de Modelos de IA Locales (Ollama)", width=680, height=580)

        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="Modelos de IA Locales — Ollama",
            bg=BG_SURFACE,
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(
            hdr,
            text="Cambia, descarga o cierra modelos de la VRAM para liberar memoria cuando juegues.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        # Lista de instalados
        tk.Label(body, text="MODELOS INSTALADOS EN TU PC", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 7, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        list_frame = tk.Frame(body, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        list_frame.pack(fill=tk.X, pady=(0, 10))

        m_list = tk.Listbox(
            list_frame,
            height=5,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            selectbackground=ACCENT_SOFT,
            selectforeground=ACCENT_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        m_list.pack(fill=tk.X, padx=8, pady=8)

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
            chosen = self._installed_models[sel[0]]["name"]
            self._switch_model_with_prompt(chosen, close_parent=win)

        l_btns = tk.Frame(body, bg=BG_CANVAS)
        l_btns.pack(fill=tk.X, pady=(0, 12))
        self._make_btn(
            l_btns,
            "Usar modelo seleccionado",
            _use_selected,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(
            l_btns,
            "⏻ Cerrar modelos en VRAM (0 MB)",
            lambda: (self._release_vram_async(), self._refresh_status_async()),
            bg=AMBER_SOFT,
            fg="#fcd34d",
            hover_bg="#3f2d0f",
            border_color="#5a4116",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(l_btns, "↻ Actualizar lista", lambda: (self._refresh_models_async(), win.after(600, _fill_installed))).pack(
            side=tk.RIGHT
        )

        # Guía y descarga directa
        guide = tk.Frame(body, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        guide.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        tk.Label(
            guide,
            text="CÓMO AÑADIR NUEVOS MODELOS DE IA",
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", padx=12, pady=(10, 4))
        guide_txt = (
            "1. Escribe el nombre del modelo abajo (ej. gemma4:e2b, qwen3:8b, llama3.2:3b) y pulsa Descargar.\n"
            "2. O en PowerShell ejecuta:   ollama pull <nombre_del_modelo>\n"
            "3. Recomendados para RTX 5070 (12 GB VRAM) con tool calling y español:\n"
            "   • gemma4:e4b  (~6.6 GB) — Equilibrio ideal, visión y herramientas nativas (actual)\n"
            "   • gemma4:e2b  (~3.2 GB) — Ultra ligero y más rápido\n"
            "   • qwen3:8b    (~5.2 GB) — Excelente razonamiento y código\n"
            "4. Consejo: antes de jugar, pulsa «Cerrar modelos en VRAM» para dejar 0 MB ocupados."
        )
        tk.Label(
            guide,
            text=guide_txt,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=(0, 8))

        dl_row = tk.Frame(guide, bg=BG_SURFACE)
        dl_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        pull_var = tk.StringVar(value=prefill_model or "gemma4:e2b")
        ent = tk.Entry(
            dl_row,
            textvariable=pull_var,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            font=("Consolas", 9),
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        ent.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))

        prog_lbl = tk.Label(guide, text="", bg=BG_SURFACE, fg=FG_MUTED, font=("Consolas", 8), anchor="w")
        prog_lbl.pack(fill=tk.X, padx=12, pady=(0, 3))
        prog_bar = ttk.Progressbar(guide, style="Jarvis.Horizontal.TProgressbar", mode="determinate", maximum=100)
        prog_bar.pack(fill=tk.X, padx=12, pady=(0, 10))

        def _start_pull() -> None:
            target = pull_var.get().strip()
            if not target:
                return
            pull_btn.config(state=tk.DISABLED)
            prog_lbl.config(text=f"Iniciando descarga de '{target}'...")
            prog_bar["value"] = 0

            def _worker() -> None:
                def _cb(status: str, pct: Optional[int]) -> None:
                    if win.winfo_exists():
                        win.after(
                            0,
                            lambda: (
                                prog_lbl.config(text=f"{status} ({pct}%)" if pct is not None else status),
                                prog_bar.config(value=pct) if pct is not None else None,
                            ),
                        )

                ok = self.app.llm.pull_model(target, progress_cb=_cb)

                def _done() -> None:
                    if not win.winfo_exists():
                        return
                    pull_btn.config(state=tk.NORMAL)
                    if ok:
                        prog_lbl.config(text=f"✓ '{target}' descargado correctamente.")
                        prog_bar["value"] = 100
                        self._refresh_models_async()
                        win.after(700, _fill_installed)
                        self._append_system(f"Nuevo modelo descargado en Ollama: {target}")
                    else:
                        prog_lbl.config(text=f"✗ Falló la descarga de '{target}'.")

                win.after(0, _done)

            threading.Thread(target=_worker, daemon=True).start()

        pull_btn = self._make_btn(
            dl_row,
            "Descargar (ollama pull)",
            _start_pull,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 8, "bold"),
        )
        pull_btn.pack(side=tk.RIGHT)

        foot = tk.Frame(win, bg=BG_CANVAS)
        foot.pack(fill=tk.X, padx=16, pady=(0, 12))
        self._make_btn(foot, "Explorar ollama.com/library", lambda: webbrowser.open("https://ollama.com/library")).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(
            foot,
            "Abrir terminal PowerShell",
            lambda: subprocess.Popen(["cmd", "/c", "start", "powershell", "-NoExit", "-Command", "ollama list"]),
        ).pack(side=tk.LEFT)
        self._make_btn(foot, "Cerrar", win.destroy).pack(side=tk.RIGHT)

    def _open_voice_guide_dialog(self) -> None:
        win = _DarkModal(self.root, "Cómo añadir y cambiar modelos de voz (TTS / STT)", width=650, height=520)

        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Guía de Modelos de Voz Offline", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(12, 2)
        )
        tk.Label(
            hdr,
            text="Todo el sistema de voz corre en CPU (0 MB de VRAM) usando modelos locales en models/.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        info_box = scrolledtext.ScrolledText(
            body,
            wrap=tk.WORD,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
            padx=14,
            pady=12,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        info_box.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        info_box.insert(
            "1.0",
            "1. KOKORO-82M v1.0 (Voz más humana — Recomendada)\n"
            "   • Archivos requeridos en: models/kokoro/\n"
            "     - kokoro-v1.0.int8.onnx\n"
            "     - voices-v1.0.bin\n"
            "   • Voces en español integradas:\n"
            "     - em_alex  (masculina natural)\n"
            "     - ef_dora  (femenina natural)\n"
            "     - em_santa (masculina grave)\n"
            "   • Solo selecciona la voz en la pestaña 'Voz' y pulsa 'Aplicar y guardar voz'.\n\n"
            "2. PIPER TTS (Respaldo ultraligero)\n"
            "   • Archivos requeridos en: models/piper/\n"
            "     - <nombre>.onnx  y  <nombre>.onnx.json\n"
            "   • Puedes descargar más voces en español desde:\n"
            "     https://huggingface.co/rhasspy/piper-voices/tree/main/es\n"
            "     (Ejemplos: es_MX-claude-high, es_ES-davefx-medium, es_ES-carlfm-high)\n"
            "   • Coloca ambos archivos en models/piper/ y actualiza config.yaml -> voice.tts.voice_model.\n\n"
            "3. FASTER-WHISPER (Reconocimiento de voz STT)\n"
            "   • Configurado en config.yaml -> voice.stt.model_size\n"
            "   • Opciones: tiny (más rápido), base, small (equilibrio actual), medium (más preciso).\n"
            "   • Se guarda automáticamente en models/whisper/.\n",
        )
        info_box.config(state=tk.DISABLED)

        row = tk.Frame(body, bg=BG_CANVAS)
        row.pack(fill=tk.X)
        self._make_btn(
            row,
            "Abrir models/kokoro",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "models" / "kokoro")]),
        ).pack(side=tk.LEFT, padx=(0, 5))
        self._make_btn(
            row,
            "Abrir models/piper",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "models" / "piper")]),
        ).pack(side=tk.LEFT, padx=(0, 5))
        self._make_btn(
            row,
            "Descargar voces Piper (web)",
            lambda: webbrowser.open("https://huggingface.co/rhasspy/piper-voices/tree/main/es"),
        ).pack(side=tk.LEFT, padx=(0, 5))
        self._make_btn(row, "Cerrar", win.destroy).pack(side=tk.RIGHT)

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

        txt = tk.Text(
            body,
            height=9,
            bg=BG_INPUT,
            fg=FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 9),
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        txt.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        def _refresh_view() -> None:
            def _worker() -> None:
                vram_res = self.app._get_vram_status()
                running = self.app.llm.get_running_models() if self.app.llm.is_server_running() else []
                lines = []
                if vram_res.ok and isinstance(vram_res.output, dict):
                    lines.append(f"GPU: {vram_res.output.get('gpu')}")
                    lines.append(f"Usada: {vram_res.output.get('vram_used')}  |  Libre: {vram_res.output.get('vram_free')}  |  Total: {vram_res.output.get('vram_total')}")
                else:
                    lines.append("GPU: No se pudo consultar nvidia-smi.")
                lines.append("")
                lines.append("Modelos de Ollama actualmente en VRAM:")
                if running:
                    for m in running:
                        lines.append(f"  • {m.get('name')}  —  {m.get('vram_gb')} GB VRAM")
                else:
                    lines.append("  (Ninguno cargado — 0 MB usados por Jarvis)")
                content = "\n".join(lines)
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

            threading.Thread(target=_worker, daemon=True).start()

        _refresh_view()

        def _unload_all() -> None:
            self._append_system("Cerrando todos los modelos de Ollama en VRAM...")
            def _w() -> None:
                n = self.app.llm.unload_all_models()
                self._enqueue("append", ("sys_msg", f"VRAM liberada ({n} modelo(s) descargado(s)).\n"))
                self._refresh_status_async()
                if win.winfo_exists():
                    win.after(300, _refresh_view)
            threading.Thread(target=_w, daemon=True).start()

        row = tk.Frame(body, bg=BG_CANVAS)
        row.pack(fill=tk.X)
        self._make_btn(
            row,
            "⏻ Cerrar todos (0 MB VRAM)",
            _unload_all,
            bg=AMBER_SOFT,
            fg="#fcd34d",
            hover_bg="#3f2d0f",
            border_color="#5a4116",
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(row, "Precalentar activo", lambda: (self._warmup_async(), win.after(1500, _refresh_view))).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._make_btn(row, "↻ Actualizar", _refresh_view).pack(side=tk.LEFT)
        self._make_btn(row, "Cerrar", win.destroy).pack(side=tk.RIGHT)

    def _open_mcp_guide_dialog(self) -> None:
        win = _DarkModal(self.root, "Servidores MCP (Model Context Protocol)", width=650, height=500)

        hdr = tk.Frame(win, bg=BG_SURFACE, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Conexiones MCP de Jarvis", bg=BG_SURFACE, fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=16, pady=(12, 2)
        )
        tk.Label(
            hdr,
            text="Conecta herramientas externas estándar desde mcp_config.json o ~/.gemini/config/mcp_config.json.",
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(0, 10))

        body = tk.Frame(win, bg=BG_CANVAS)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        box = scrolledtext.ScrolledText(
            body,
            wrap=tk.WORD,
            bg=BG_SURFACE,
            fg=FG_SECONDARY,
            relief=tk.FLAT,
            font=("Consolas", 8),
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        box.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        status = self.app.mcp.get_status() if hasattr(self.app, "mcp") and self.app.mcp else {}
        lines = ["ESTADO ACTUAL DE SERVIDORES MCP:"]
        if status:
            for name, info in status.items():
                ok = "CONECTADO" if info.get("connected") else "ERROR/OFF"
                lines.append(f"  • {name}: {ok} ({info.get('tools', 0)} herramientas) {info.get('error', '')}")
        else:
            lines.append("  (Sin servidores MCP configurados actualmente)")

        lines.append("\nEJEMPLO PARA mcp_config.json (transporte Stdio o Streamable HTTP):")
        lines.append(
            '{\n'
            '  "mcpServers": {\n'
            '    "filesystem": {\n'
            '      "command": "npx",\n'
            '      "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\\\Users\\\\TU_USUARIO\\\\Desktop"]\n'
            '    },\n'
            '    "remoto": {\n'
            '      "url": "https://tu-servidor-mcp.com/mcp"\n'
            '    }\n'
            '  }\n'
            '}'
        )
        lines.append("\nLuego reinicia Jarvis Studio para descubrir y registrar sus herramientas automáticamente.")
        box.insert("1.0", "\n".join(lines))
        box.config(state=tk.DISABLED)

        def _edit_mcp_config() -> None:
            cfg_path = PROJECT_ROOT / "mcp_config.json"
            if not cfg_path.exists():
                ex = PROJECT_ROOT / "mcp_config.example.json"
                if ex.exists():
                    cfg_path.write_text(ex.read_text(encoding="utf-8"), encoding="utf-8")
                else:
                    cfg_path.write_text('{\n  "mcpServers": {}\n}\n', encoding="utf-8")
            os.startfile(str(cfg_path))  # type: ignore[attr-defined]

        row = tk.Frame(body, bg=BG_CANVAS)
        row.pack(fill=tk.X)
        self._make_btn(
            row,
            "Editar mcp_config.json",
            _edit_mcp_config,
            bg=ACCENT,
            fg="#ffffff",
            hover_bg=ACCENT_HOVER,
            border_color=ACCENT_HOVER,
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._make_btn(row, "Cerrar", win.destroy).pack(side=tk.RIGHT)

    def _switch_model_with_prompt(self, new_model: str, close_parent: Optional[tk.Toplevel] = None) -> None:
        old_model = self.app.config.llm.model
        new_model = new_model.strip()
        if not new_model:
            return

        installed_names = {m.get("name", "") for m in self._installed_models}
        if installed_names and not any(n == new_model or n.startswith(f"{new_model}:") for n in installed_names):
            # Si el usuario intentó cambiar a un modelo NO instalado, mostrar ventana explicativa con pull
            self._open_model_manager_dialog(prefill_model=new_model)
            return

        unload_old = False
        if new_model != old_model and self._running_models:
            unload_old = messagebox.askyesno(
                "Cambiar modelo local",
                f"Vas a cambiar de '{old_model}' a '{new_model}'.\n\n"
                "¿Deseas descargar el modelo anterior de la VRAM ahora mismo para no desperdiciar memoria de video?",
                parent=close_parent or self.root,
            )

        self.model_var.set(new_model)
        self.app.config.llm.model = new_model
        save_config(self.app.config, self.config_path)
        self.root.title(f"Jarvis Studio — {new_model}")
        self.model_pill.config(text=f"⬡ {new_model}")
        self._append_system(f"Modelo activo cambiado a: {new_model}")

        if unload_old:
            threading.Thread(
                target=lambda: (self.app.llm.unload_vram(old_model), self._refresh_status_async()),
                daemon=True,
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
    # Helpers de UI / cola de eventos
    # ------------------------------------------------------------------

    def _enqueue(self, kind: str, payload: Any = None) -> None:
        self._ui_queue.put((kind, payload))

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "append":
                    tag, text = payload
                    self._append_raw(tag, text)
                elif kind == "status":
                    color, label = payload
                    self.status_dot.config(fg=color)
                    self.status_label.config(text=label)
                elif kind == "busy":
                    self._is_busy = bool(payload)
                    self.send_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                    self.mic_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                elif kind == "models":
                    self._apply_models_list(payload)
                elif kind == "status_pills":
                    ollama_ok, vram_text, sys_dump, running = payload
                    self._running_models = running
                    self._last_vram_text = vram_text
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
                    box["ans"] = messagebox.askyesno(
                        "Jarvis Studio — Confirmación de seguridad",
                        f"{summary}\n\n¿Autorizas ejecutar esta acción?",
                        parent=self.root,
                    )
                    event.set()
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(80, self._drain_queue)

    def _append_raw(self, tag: str, text: str) -> None:
        self.transcript.config(state=tk.NORMAL)
        self.transcript.insert(tk.END, text, tag)
        self.transcript.see(tk.END)
        self.transcript.config(state=tk.DISABLED)

    def _append_welcome_card(self, model: str, skills_count: int, tools_count: int, mcp_count: int) -> None:
        self._append_raw("welcome_title", "Bienvenido a Jarvis Studio\n")
        self._append_raw(
            "welcome_body",
            f"Asistente 100% local • Modelo: {model} • {tools_count} herramientas • {skills_count} skills • {mcp_count} MCP.\n"
            "Usa el panel derecho o haz clic en las etiquetas superiores para gestionar modelos, voces, VRAM y MCP.\n",
        )

    def _append_system(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._append_raw("sys_msg", f"[{ts}] {msg}\n")

    def _append_user(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self._append_raw("user_hdr", f"TÚ · {ts}\n")
        self._append_raw("user_msg", f"{msg}\n")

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

    def _send_text_message(self) -> None:
        if self._is_busy:
            return
        text = self.input_box.get("1.0", tk.END).strip()
        if not text:
            return
        self.input_box.delete("1.0", tk.END)
        self._append_user(text)

        self._enqueue("busy", True)
        self._enqueue("status", (VIOLET, "Pensando..."))

        def worker() -> None:
            t0 = time.monotonic()

            def on_event(kind: str, payload: dict[str, Any]) -> None:
                if kind == "status":
                    self._enqueue("status", (VIOLET, payload.get("detail", "Pensando...")))
                elif kind == "thinking" and self._show_thinking:
                    txt = str(payload.get("text", "")).strip()
                    if txt:
                        self._enqueue("append", ("think_msg", f"  ⋯ {txt[:420]}\n"))
                elif kind == "tool_call":
                    args = payload.get("arguments", {})
                    self._enqueue("status", (AMBER, f"Ejecutando: {payload.get('name')}"))
                    self._enqueue("append", ("tool_msg", f"  ▸ TOOL {payload.get('name')}({args})\n"))
                elif kind == "tool_result":
                    mark = "✓" if payload.get("ok") else "✗"
                    self._enqueue("append", ("tool_msg", f"  {mark} {payload.get('name')}: {payload.get('preview', '')[:160]}\n"))

            try:
                reply = self.app.agent.run(text, on_event=on_event)
                dt = time.monotonic() - t0
                ts = datetime.now().strftime("%H:%M")
                self._enqueue("append", ("bot_hdr", f"JARVIS · {self.app.config.llm.model} · {ts} ({dt:.1f}s)\n"))
                self._enqueue("append", ("bot_msg", f"{reply}\n"))
                if self.speak_var.get() and reply:
                    self._speak_text_worker(reply)
            except Exception as exc:
                self._enqueue("append", ("err_msg", f"Error: {exc}\n"))
            finally:
                self._enqueue("busy", False)
                self._enqueue("status", (GREEN, "Listo"))
                self._refresh_status_async()

        threading.Thread(target=worker, name="JarvisChatWorker", daemon=True).start()

    def _dictate_once_async(self) -> None:
        if self._is_busy:
            return
        self._enqueue("busy", True)
        self._enqueue("status", (ACCENT, "Escuchando micrófono..."))
        self._append_system("Escuchando tu voz... habla ahora.")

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
                    silence_duration_sec=1.8,
                    max_duration_sec=25.0,
                    initial_wait_sec=6.0,
                )
                if audio.size == 0:
                    self._enqueue("append", ("sys_msg", "No se detectó voz.\n"))
                    return
                self._enqueue("status", (VIOLET, "Transcribiendo..."))
                text = self.app.stt.transcribe_pcm(audio, sample_rate=self.app.config.voice.sample_rate)
                if text and len(text.strip()) >= 2:
                    self._enqueue("busy", False)
                    self._enqueue("set_input", text.strip())
                    return
                self._enqueue("append", ("sys_msg", "No pude transcribir un comando claro.\n"))
            except Exception as exc:
                self._enqueue("append", ("err_msg", f"Error de micrófono/STT: {exc}\n"))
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
            self._append_system("Lectura de voz detenida.")

    def _speak_text_worker(self, text: str) -> None:
        try:
            tts = self._ensure_tts()
            tts.config = self.app.config.voice.tts
            tts.output_device = self.app.config.voice.output_device
            tts.speak(text)
        except Exception as exc:
            self._enqueue("append", ("sys_msg", f"[TTS no disponible: {exc}]\n"))

    def _copy_last_reply(self) -> None:
        for msg in reversed(self.app.agent.history):
            if msg.get("role") == "assistant":
                self.root.clipboard_clear()
                self.root.clipboard_append(msg.get("content", ""))
                self._append_system("Última respuesta copiada al portapapeles.")
                return

    def _export_chat(self) -> None:
        content = self.transcript.get("1.0", tk.END).strip()
        if not content:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("Texto", "*.txt")],
            initialfile=f"jarvis_chat_{datetime.now().strftime('%Y%m%d_%H%M')}.md",
        )
        if path:
            Path(path).write_text(content, encoding="utf-8")
            self._append_system(f"Conversación guardada en {path}")

    def _clear_chat(self) -> None:
        self.app.agent.reset_memory()
        self.transcript.config(state=tk.NORMAL)
        self.transcript.delete("1.0", tk.END)
        self.transcript.config(state=tk.DISABLED)
        self._append_system("Conversación y memoria de corto plazo reiniciadas.")

    def _toggle_panel(self) -> None:
        if self._panel_visible:
            self.side_panel.pack_forget()
            self._panel_visible = False
        else:
            self.side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 12), pady=(10, 6))
            self._panel_visible = True

    def _on_toggle_speak(self) -> None:
        self.app.config.ui.chat_speak_replies = bool(self.speak_var.get())
        try:
            save_config(self.app.config, self.config_path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Configuración de Modelo / Voz / Skills / Sistema
    # ------------------------------------------------------------------

    def _populate_controls_from_config(self) -> None:
        cfg = self.app.config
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
        self.kokoro_voice_var.set(cfg.voice.tts.kokoro_voice)
        self.kokoro_speed_var.set(cfg.voice.tts.kokoro_speed)
        self.tts_vol_var.set(cfg.voice.tts.volume)
        self._refresh_audio_devices()
        self._refresh_gems()
        self._filter_skills_list()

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

            self.root.title(f"Jarvis Studio — {cfg.model}")
            self.model_pill.config(text=f"⬡ {cfg.model}")
            self._append_system(
                f"Configuración guardada: {cfg.model} (temp={cfg.temperature}, ctx={cfg.num_ctx}, think={cfg.think})."
            )
            if new_model != old_model and self._running_models:
                if messagebox.askyesno(
                    "Liberar modelo anterior",
                    f"Cambiaste de '{old_model}' a '{new_model}'.\n¿Descargar '{old_model}' de la VRAM ahora?",
                    parent=self.root,
                ):
                    threading.Thread(
                        target=lambda: (self.app.llm.unload_vram(old_model), self._refresh_status_async()),
                        daemon=True,
                    ).start()
                    return
            self._refresh_all_async()
        except Exception as exc:
            messagebox.showerror("Error en configuración", str(exc), parent=self.root)

    def _apply_voice_settings(self) -> None:
        try:
            v = self.app.config.voice
            v.tts.engine = self.tts_engine_var.get().strip() or "kokoro"
            v.tts.kokoro_voice = self.kokoro_voice_var.get().strip() or "em_alex"
            v.tts.kokoro_speed = float(self.kokoro_speed_var.get())
            v.tts.volume = float(self.tts_vol_var.get())

            # Si el usuario eligió un motor cuyos archivos no existen, abrir guía de voces
            if v.tts.engine == "kokoro" and not self.app.config.resolve_path(v.tts.kokoro_model).exists():
                self._open_voice_guide_dialog()
                return
            if v.tts.engine == "piper" and not self.app.config.resolve_path(v.tts.voice_model).exists():
                self._open_voice_guide_dialog()
                return

            mic_sel = self.mic_combo_var.get()
            v.input_device = None if not mic_sel or mic_sel.startswith("Predeterminado") else int(mic_sel.split("]", 1)[0].lstrip("["))
            spk_sel = self.spk_combo_var.get()
            v.output_device = None if not spk_sel or spk_sel.startswith("Predeterminado") else int(spk_sel.split("]", 1)[0].lstrip("["))

            if self.app.tts is not None:
                self.app.tts.config = v.tts
                self.app.tts.output_device = v.output_device
                self.app.tts._active_engine = None

            save_config(self.app.config, self.config_path)
            self._append_system(
                f"Voz guardada: motor={v.tts.engine}, voz={v.tts.kokoro_voice}, vel={v.tts.kokoro_speed:.2f}, vol={v.tts.volume:.2f}."
            )
        except Exception as exc:
            messagebox.showerror("Error en voz", str(exc), parent=self.root)

    def _test_voice_async(self) -> None:
        self._apply_voice_settings()
        self._append_system("Probando voz local...")
        threading.Thread(
            target=lambda: self._speak_text_worker(
                "Hola, soy Jarvis Studio. La voz local está configurada y lista."
            ),
            daemon=True,
        ).start()

    def _refresh_audio_devices(self) -> None:
        try:
            devs = list_audio_devices()
            self._audio_inputs = devs.get("inputs", [])
            self._audio_outputs = devs.get("outputs", [])
            mic_vals = ["Predeterminado del sistema"] + [
                f"[{d['index']}] {d['name']}" for d in self._audio_inputs
            ]
            spk_vals = ["Predeterminado del sistema"] + [
                f"[{d['index']}] {d['name']}" for d in self._audio_outputs
            ]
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
        def worker() -> None:
            models = self.app.llm.list_models()
            self._enqueue("models", models)

        threading.Thread(target=worker, daemon=True).start()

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
                self._enqueue("append", ("sys_msg", f"Ollama conectado ({len(models)} modelo(s) instalados).\n"))
            else:
                self._enqueue("append", ("err_msg", "No pude conectar con Ollama en " + self.app.config.llm.base_url + "\n"))

        threading.Thread(target=worker, daemon=True).start()

    def _warmup_async(self) -> None:
        self._append_system(f"Precalentando {self.app.config.llm.model} en VRAM...")
        threading.Thread(
            target=lambda: (
                self._enqueue(
                    "append",
                    (
                        "sys_msg",
                        "Modelo precalentado y listo en VRAM.\n"
                        if self.app.llm.warmup()
                        else "No se pudo precalentar el modelo.\n",
                    ),
                ),
                self._refresh_status_async(),
            ),
            daemon=True,
        ).start()

    def _release_vram_async(self) -> None:
        self._append_system("Cerrando modelo de VRAM (Modo Juego — 0 MB)...")

        def worker() -> None:
            count = self.app.llm.unload_all_models()
            self._enqueue(
                "append",
                ("sys_msg", f"VRAM liberada ({count} modelo(s) descargado(s)).\n" if count else "No había modelos activos en VRAM.\n"),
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
                "\n".join(f"  • {m['name']} ({m['vram_gb']} GB VRAM)" for m in running)
                if running
                else "  (Ninguno cargado en VRAM)"
            )
            mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
            dump = (
                f"Ollama: {'ACTIVO' if ollama_ok else 'INACTIVO'}\n"
                f"URL: {self.app.config.llm.base_url}\n"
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
        self._refresh_status_async()
        self._refresh_audio_devices()
        self._refresh_gems()
        self.app.skills.refresh()
        self.skills_count_lbl.config(text=f"Skills disponibles ({self.app.skills.count()}):")
        self.footer_right.config(
            text=f"Skills: {self.app.skills.count()}  •  Herramientas: {len(self.app.registry.list_names())}"
        )
        mcp_count = len(self.app.mcp.get_status()) if hasattr(self.app, "mcp") and self.app.mcp else 0
        self.mcp_summary_lbl.config(text=f"{mcp_count} servidor(es) MCP configurado(s)")
        self._filter_skills_list()

    def _refresh_gems(self) -> None:
        self._gem_items = self.app.memory._list_gem_names()
        values = ["(Ninguno — Jarvis general)"] + [f"{g['title']} [{g['id']}]" for g in self._gem_items]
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
            self._append_system("Gem desactivado. Modo Jarvis general.")
            return
        gem_id = val.rsplit("[", 1)[-1].rstrip("]")
        res = self.app.memory.activate_gem(gem_id)
        self._append_system(str(res.output))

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
        if 0 <= idx < len(self._skill_items):
            return self._skill_items[idx]
        return None

    def _toggle_selected_skill(self) -> None:
        item = self._get_selected_skill()
        if not item:
            return
        sid = item["id"]
        if sid in self.app.skills.active_skills or item["name"] in self.app.skills.active_skills:
            res = self.app.skills.deactivate_skill(sid)
        else:
            res = self.app.skills.activate_skill(sid)
        save_config(self.app.config, self.config_path)
        self._append_system(str(res.output))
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
        txt = scrolledtext.ScrolledText(
            win,
            wrap=tk.WORD,
            bg=BG_SURFACE,
            fg=FG_PRIMARY,
            font=("Consolas", 9),
            padx=14,
            pady=12,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        txt.insert("1.0", res.output.get("content", ""))
        txt.config(state=tk.DISABLED)

    def _refresh_skills(self) -> None:
        n = self.app.skills.refresh()
        self.skills_count_lbl.config(text=f"Skills disponibles ({n}):")
        self._filter_skills_list()
        self._append_system(f"Skills refrescadas: {n} encontradas.")

    def _toggle_autostart(self) -> None:
        set_autostart(bool(self.autostart_var.get()))
        self._append_system(
            "Inicio automático con Windows activado." if self.autostart_var.get() else "Inicio automático desactivado."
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

    def _restart_jarvis(self) -> None:
        self._append_system("Reiniciando Jarvis Studio...")
        try:
            py = sys.executable
            script = str(PROJECT_ROOT / "run_jarvis.py")
            args = [py, script, "--chat"]
            if self.config_path:
                args.extend(["--config", str(self.config_path)])
            subprocess.Popen(args, cwd=str(PROJECT_ROOT))
        except Exception as exc:
            messagebox.showerror("Error al reiniciar", str(exc), parent=self.root)
            return
        self._on_close()

    def _on_close(self) -> None:
        try:
            self.app.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()
