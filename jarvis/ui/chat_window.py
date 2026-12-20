"""Ventana de escritorio (Chat por texto + Panel de control) para Jarvis en Windows 11."""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import TYPE_CHECKING, Any, Optional

from jarvis.config import PROJECT_ROOT, save_config
from jarvis.core.state import AgentState
from jarvis.ui.autostart import is_autostart_enabled, set_autostart
from jarvis.voice.audio import list_audio_devices, record_command

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)

# Paleta oscura estilo Windows 11
BG_DARK = "#0f141e"
BG_PANEL = "#151c28"
BG_CARD = "#1c2536"
BG_INPUT = "#101724"
FG_TEXT = "#e2e8f0"
FG_MUTED = "#94a3b8"
ACCENT = "#38bdf8"
ACCENT_HOVER = "#0ea5e9"
GREEN = "#22c55e"
AMBER = "#f59e0b"
RED = "#ef4444"
PURPLE = "#a855f7"
BORDER = "#2a3548"


def _enable_dpi_awareness() -> None:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class JarvisChatWindow:
    """Interfaz gráfica moderna de chat por texto y administración local para Jarvis."""

    def __init__(self, app: JarvisApplication, config_path: Optional[str | Path] = None) -> None:
        self.app = app
        self.config_path = config_path
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._is_busy = False
        self._panel_visible = True
        self._show_thinking = False
        self._audio_inputs: list[dict[str, Any]] = []
        self._audio_outputs: list[dict[str, Any]] = []
        self._skill_items: list[dict[str, Any]] = []
        self._gem_items: list[dict[str, str]] = []
        self._speak_var_val = bool(app.config.ui.chat_speak_replies)

        # Redirigir confirmación de seguridad a un diálogo gráfico en el hilo de UI
        self.app.safety.confirm_callback = self._gui_confirm

        _enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.title(f"Jarvis — Asistente Local ({self.app.config.llm.model})")
        self.root.geometry("1220x780")
        self.root.minsize(920, 620)
        self.root.configure(bg=BG_DARK)

        self._setup_styles()
        self._build_header()
        self._build_body()
        self._populate_controls_from_config()
        self._append_system(
            f"Jarvis listo en modo texto y control.\n"
            f"Modelo: {self.app.config.llm.model} | "
            f"Skills: {self.app.skills.count()} | "
            f"Herramientas: {len(self.app.registry.list_names())}\n"
            f"Atajos: Enter envía • Shift+Enter nueva línea • Usa el panel derecho para cambiar modelo, voz, skills y más."
        )

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._drain_queue)
        self.root.after(200, self._refresh_all_async)

    # ------------------------------------------------------------------
    # Estilos y construcción de UI
    # ------------------------------------------------------------------

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=BG_PANEL, foreground=FG_TEXT, fieldbackground=BG_INPUT, font=("Segoe UI", 9))
        style.configure("TFrame", background=BG_PANEL)
        style.configure("Dark.TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("TLabel", background=BG_PANEL, foreground=FG_TEXT)
        style.configure("Muted.TLabel", background=BG_PANEL, foreground=FG_MUTED, font=("Segoe UI", 8))
        style.configure("Card.TLabel", background=BG_CARD, foreground=FG_TEXT)
        style.configure("TCheckbutton", background=BG_PANEL, foreground=FG_TEXT)
        style.map("TCheckbutton", background=[("active", BG_PANEL)])
        style.configure(
            "TNotebook",
            background=BG_PANEL,
            borderwidth=0,
        )
        style.configure(
            "TNotebook.Tab",
            background=BG_CARD,
            foreground=FG_MUTED,
            padding=(10, 6),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", ACCENT_HOVER)],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_CARD,
            foreground=FG_TEXT,
            arrowcolor=FG_TEXT,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", FG_TEXT)],
        )

    def _make_btn(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        bg: str = BG_CARD,
        fg: str = FG_TEXT,
        active_bg: str = "#273449",
        font: tuple[Any, ...] = ("Segoe UI", 9),
        padx: int = 10,
        pady: int = 5,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active_bg,
            activeforeground=fg,
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            font=font,
            padx=padx,
            pady=pady,
            highlightthickness=1,
            highlightbackground=BORDER,
        )

    def _build_header(self) -> None:
        hdr = tk.Frame(self.root, bg=BG_CARD, height=54, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(side=tk.TOP, fill=tk.X)
        hdr.pack_propagate(False)

        left = tk.Frame(hdr, bg=BG_CARD)
        left.pack(side=tk.LEFT, padx=14, pady=8)

        self.status_dot = tk.Label(left, text="●", bg=BG_CARD, fg=GREEN, font=("Segoe UI", 14))
        self.status_dot.pack(side=tk.LEFT, padx=(0, 6))

        tk.Label(left, text="JARVIS", bg=BG_CARD, fg="#ffffff", font=("Segoe UI", 13, "bold")).pack(side=tk.LEFT)
        self.status_label = tk.Label(left, text="  Listo", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9))
        self.status_label.pack(side=tk.LEFT, padx=(4, 12))

        self.model_pill = tk.Label(
            left,
            text=f"Modelo: {self.app.config.llm.model}",
            bg="#0c4a6e",
            fg="#e0f2fe",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
        )
        self.model_pill.pack(side=tk.LEFT, padx=4)

        self.vram_pill = tk.Label(
            left,
            text="VRAM: ...",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            padx=8,
            pady=2,
        )
        self.vram_pill.pack(side=tk.LEFT, padx=4)

        self.ollama_pill = tk.Label(
            left,
            text="Ollama: ...",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=("Segoe UI", 8),
            padx=8,
            pady=2,
        )
        self.ollama_pill.pack(side=tk.LEFT, padx=4)

        right = tk.Frame(hdr, bg=BG_CARD)
        right.pack(side=tk.RIGHT, padx=12, pady=8)

        self._make_btn(right, "↻ Refrescar", self._refresh_all_async, font=("Segoe UI", 8, "bold")).pack(
            side=tk.LEFT, padx=3
        )
        self._make_btn(right, "🧹 Nuevo chat", self._clear_chat, font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=3)
        self._make_btn(right, "🎮 Liberar VRAM", self._release_vram_async, font=("Segoe UI", 8)).pack(
            side=tk.LEFT, padx=3
        )
        self._make_btn(
            right,
            "🔄 Reiniciar Jarvis",
            self._restart_jarvis,
            bg="#7f1d1d",
            active_bg="#991b1b",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=3)
        self._make_btn(right, "⚙ Panel", self._toggle_panel, font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT, padx=3)

    def _build_body(self) -> None:
        self.body = tk.Frame(self.root, bg=BG_DARK)
        self.body.pack(fill=tk.BOTH, expand=True)

        # ---- Panel izquierdo: Chat ----
        self.chat_frame = tk.Frame(self.body, bg=BG_DARK)
        self.chat_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 5), pady=10)

        self.transcript = scrolledtext.ScrolledText(
            self.chat_frame,
            wrap=tk.WORD,
            bg=BG_PANEL,
            fg=FG_TEXT,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 10),
            padx=14,
            pady=12,
            state=tk.DISABLED,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.transcript.pack(fill=tk.BOTH, expand=True)

        # Etiquetas de formato del chat
        self.transcript.tag_configure("user_hdr", foreground=ACCENT, font=("Segoe UI", 9, "bold"), spacing1=10)
        self.transcript.tag_configure("user_msg", foreground="#f8fafc", font=("Segoe UI", 10), lmargin1=12, lmargin2=12)
        self.transcript.tag_configure("bot_hdr", foreground=GREEN, font=("Segoe UI", 9, "bold"), spacing1=10)
        self.transcript.tag_configure("bot_msg", foreground=FG_TEXT, font=("Segoe UI", 10), lmargin1=12, lmargin2=12)
        self.transcript.tag_configure("tool_msg", foreground=AMBER, font=("Consolas", 8), lmargin1=18, lmargin2=18)
        self.transcript.tag_configure("think_msg", foreground=PURPLE, font=("Segoe UI", 8, "italic"), lmargin1=18, lmargin2=18)
        self.transcript.tag_configure("sys_msg", foreground=FG_MUTED, font=("Segoe UI", 8, "italic"), spacing1=4)
        self.transcript.tag_configure("err_msg", foreground=RED, font=("Segoe UI", 9, "bold"), lmargin1=12, lmargin2=12)

        # Barra de utilidades del chat
        chat_tools = tk.Frame(self.chat_frame, bg=BG_DARK)
        chat_tools.pack(fill=tk.X, pady=(6, 4))

        self.speak_var = tk.BooleanVar(value=self._speak_var_val)
        ttk.Checkbutton(
            chat_tools,
            text="🔊 Leer respuestas en voz alta",
            variable=self.speak_var,
            command=self._on_toggle_speak,
            style="TCheckbutton",
        ).pack(side=tk.LEFT, padx=(0, 12))

        self.show_think_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            chat_tools,
            text="Mostrar pensamiento",
            variable=self.show_think_var,
            command=lambda: setattr(self, "_show_thinking", bool(self.show_think_var.get())),
            style="TCheckbutton",
        ).pack(side=tk.LEFT)

        self._make_btn(chat_tools, "Guardar chat", self._export_chat, font=("Segoe UI", 8), padx=8, pady=2).pack(
            side=tk.RIGHT, padx=2
        )
        self._make_btn(chat_tools, "Copiar último", self._copy_last_reply, font=("Segoe UI", 8), padx=8, pady=2).pack(
            side=tk.RIGHT, padx=2
        )

        # Caja de entrada de texto
        input_wrap = tk.Frame(self.chat_frame, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        input_wrap.pack(fill=tk.X, pady=(2, 0))

        self.input_box = tk.Text(
            input_wrap,
            height=3,
            wrap=tk.WORD,
            bg=BG_INPUT,
            fg="#ffffff",
            insertbackground=ACCENT,
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 10),
            padx=10,
            pady=8,
        )
        self.input_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.input_box.bind("<Return>", self._on_enter_key)
        self.input_box.bind("<Shift-Return>", self._on_shift_enter_key)
        self.input_box.focus_set()

        btn_col = tk.Frame(input_wrap, bg=BG_CARD)
        btn_col.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 6), pady=6)

        self.send_btn = self._make_btn(
            btn_col,
            "Enviar  ↵",
            self._send_text_message,
            bg=ACCENT_HOVER,
            fg="#ffffff",
            active_bg="#0284c7",
            font=("Segoe UI", 9, "bold"),
            padx=14,
            pady=6,
        )
        self.send_btn.pack(fill=tk.X, pady=(0, 4))

        self.mic_btn = self._make_btn(
            btn_col,
            "🎤 Dictar",
            self._dictate_once_async,
            font=("Segoe UI", 8),
            padx=10,
            pady=4,
        )
        self.mic_btn.pack(fill=tk.X)

        # ---- Panel derecho: Centro de control ----
        self.side_panel = tk.Frame(self.body, bg=BG_PANEL, width=360, highlightthickness=1, highlightbackground=BORDER)
        self.side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 10), pady=10)
        self.side_panel.pack_propagate(False)

        self.notebook = ttk.Notebook(self.side_panel)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self.tab_model = ttk.Frame(self.notebook)
        self.tab_voice = ttk.Frame(self.notebook)
        self.tab_skills = ttk.Frame(self.notebook)
        self.tab_sys = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_model, text="Modelo")
        self.notebook.add(self.tab_voice, text="Voz")
        self.notebook.add(self.tab_skills, text="Skills")
        self.notebook.add(self.tab_sys, text="Sistema")

        self._build_model_tab()
        self._build_voice_tab()
        self._build_skills_tab()
        self._build_system_tab()

    # ------------------------------------------------------------------
    # Tab 1: Modelo conversacional local
    # ------------------------------------------------------------------

    def _build_model_tab(self) -> None:
        pad = {"padx": 10, "pady": 4}
        f = self.tab_model

        ttk.Label(f, text="Modelo de Ollama:", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(10, 2))
        mrow = tk.Frame(f, bg=BG_PANEL)
        mrow.pack(fill=tk.X, padx=10, pady=2)
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(mrow, textvariable=self.model_var, state="normal")
        self.model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._make_btn(mrow, "↻", self._refresh_models_async, padx=8, pady=2).pack(side=tk.RIGHT, padx=(4, 0))

        self.model_info_lbl = ttk.Label(f, text="", style="Muted.TLabel")
        self.model_info_lbl.pack(anchor="w", padx=10, pady=(0, 6))

        grid = tk.Frame(f, bg=BG_PANEL)
        grid.pack(fill=tk.X, padx=10, pady=4)
        grid.columnconfigure(1, weight=1)

        self.temp_var = tk.DoubleVar()
        self.ctx_var = tk.StringVar()
        self.predict_var = tk.StringVar()
        self.steps_var = tk.StringVar()
        self.keep_alive_var = tk.StringVar()
        self.base_url_var = tk.StringVar()

        fields = [
            ("Temperatura (0-1.5):", self.temp_var, "scale"),
            ("Contexto (num_ctx):", self.ctx_var, "entry"),
            ("Máx. tokens (predict):", self.predict_var, "entry"),
            ("Máx. pasos agente:", self.steps_var, "entry"),
            ("Keep alive (ej. 90s):", self.keep_alive_var, "entry"),
            ("URL de Ollama:", self.base_url_var, "entry"),
        ]
        for row, (label, var, kind) in enumerate(fields):
            ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 6))
            if kind == "scale":
                sc = tk.Scale(
                    grid,
                    from_=0.0,
                    to=1.5,
                    resolution=0.05,
                    orient=tk.HORIZONTAL,
                    variable=var,
                    bg=BG_PANEL,
                    fg=FG_TEXT,
                    highlightthickness=0,
                    troughcolor=BG_INPUT,
                    activebackground=ACCENT,
                )
                sc.grid(row=row, column=1, sticky="ew", pady=2)
            else:
                ent = tk.Entry(
                    grid,
                    textvariable=var,
                    bg=BG_INPUT,
                    fg=FG_TEXT,
                    insertbackground=ACCENT,
                    relief=tk.FLAT,
                    highlightthickness=1,
                    highlightbackground=BORDER,
                )
                ent.grid(row=row, column=1, sticky="ew", pady=4, ipady=3)

        self.think_var = tk.BooleanVar()
        self.warmup_var = tk.BooleanVar()
        ttk.Checkbutton(f, text="Activar razonamiento (think)", variable=self.think_var).pack(anchor="w", **pad)
        ttk.Checkbutton(f, text="Precalentar modelo al iniciar Windows", variable=self.warmup_var).pack(anchor="w", **pad)

        btns = tk.Frame(f, bg=BG_PANEL)
        btns.pack(fill=tk.X, padx=10, pady=(12, 4))
        self._make_btn(
            btns,
            "Aplicar y guardar config.yaml",
            self._apply_model_settings,
            bg=ACCENT_HOVER,
            fg="#ffffff",
            active_bg="#0284c7",
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=3)
        self._make_btn(btns, "Probar conexión con Ollama", self._test_ollama_async).pack(fill=tk.X, pady=3)
        self._make_btn(btns, "Precalentar modelo en VRAM ahora", self._warmup_async).pack(fill=tk.X, pady=3)
        self._make_btn(btns, "Descargar modelo de VRAM (0 MB)", self._release_vram_async).pack(fill=tk.X, pady=3)

    # ------------------------------------------------------------------
    # Tab 2: Voz (TTS / STT / Audio)
    # ------------------------------------------------------------------

    def _build_voice_tab(self) -> None:
        f = self.tab_voice
        ttk.Label(f, text="Motor TTS local:", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(10, 2))
        self.tts_engine_var = tk.StringVar()
        ttk.Combobox(f, textvariable=self.tts_engine_var, values=["kokoro", "piper"], state="readonly").pack(
            fill=tk.X, padx=10, pady=2
        )

        ttk.Label(f, text="Voz Kokoro (español):").pack(anchor="w", padx=10, pady=(8, 2))
        self.kokoro_voice_var = tk.StringVar()
        ttk.Combobox(
            f,
            textvariable=self.kokoro_voice_var,
            values=["em_alex", "ef_dora", "em_santa", "af_heart", "am_michael"],
            state="normal",
        ).pack(fill=tk.X, padx=10, pady=2)

        ttk.Label(f, text="Velocidad Kokoro:").pack(anchor="w", padx=10, pady=(8, 0))
        self.kokoro_speed_var = tk.DoubleVar()
        tk.Scale(
            f,
            from_=0.7,
            to=1.5,
            resolution=0.02,
            orient=tk.HORIZONTAL,
            variable=self.kokoro_speed_var,
            bg=BG_PANEL,
            fg=FG_TEXT,
            highlightthickness=0,
            troughcolor=BG_INPUT,
            activebackground=ACCENT,
        ).pack(fill=tk.X, padx=10)

        ttk.Label(f, text="Volumen de voz:").pack(anchor="w", padx=10, pady=(6, 0))
        self.tts_vol_var = tk.DoubleVar()
        tk.Scale(
            f,
            from_=0.1,
            to=1.5,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.tts_vol_var,
            bg=BG_PANEL,
            fg=FG_TEXT,
            highlightthickness=0,
            troughcolor=BG_INPUT,
            activebackground=ACCENT,
        ).pack(fill=tk.X, padx=10)

        ttk.Label(f, text="Micrófono (entrada):").pack(anchor="w", padx=10, pady=(8, 2))
        self.mic_combo_var = tk.StringVar()
        self.mic_combo = ttk.Combobox(f, textvariable=self.mic_combo_var, state="readonly")
        self.mic_combo.pack(fill=tk.X, padx=10, pady=2)

        ttk.Label(f, text="Altavoces / Audífonos (salida):").pack(anchor="w", padx=10, pady=(8, 2))
        self.spk_combo_var = tk.StringVar()
        self.spk_combo = ttk.Combobox(f, textvariable=self.spk_combo_var, state="readonly")
        self.spk_combo.pack(fill=tk.X, padx=10, pady=2)

        btns = tk.Frame(f, bg=BG_PANEL)
        btns.pack(fill=tk.X, padx=10, pady=(12, 4))
        self._make_btn(
            btns,
            "Aplicar y guardar voz",
            self._apply_voice_settings,
            bg=ACCENT_HOVER,
            fg="#ffffff",
            active_bg="#0284c7",
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=3)
        self._make_btn(btns, "🔊 Probar voz actual", self._test_voice_async).pack(fill=tk.X, pady=3)
        self._make_btn(btns, "↻ Actualizar dispositivos de audio", self._refresh_audio_devices).pack(fill=tk.X, pady=3)

    # ------------------------------------------------------------------
    # Tab 3: Skills & Gems
    # ------------------------------------------------------------------

    def _build_skills_tab(self) -> None:
        f = self.tab_skills
        # Gems
        ttk.Label(f, text="Gem activo:", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        grow = tk.Frame(f, bg=BG_PANEL)
        grow.pack(fill=tk.X, padx=10, pady=2)
        self.gem_var = tk.StringVar(value="(Ninguno — Jarvis general)")
        self.gem_combo = ttk.Combobox(grow, textvariable=self.gem_var, state="readonly")
        self.gem_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.gem_combo.bind("<<ComboboxSelected>>", self._on_select_gem)

        # Skills
        self.skills_count_lbl = ttk.Label(
            f, text=f"Skills disponibles ({self.app.skills.count()}):", font=("Segoe UI", 9, "bold")
        )
        self.skills_count_lbl.pack(anchor="w", padx=10, pady=(10, 2))

        self.skill_search_var = tk.StringVar()
        self.skill_search_var.trace_add("write", lambda *_: self._filter_skills_list())
        ent = tk.Entry(
            f,
            textvariable=self.skill_search_var,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        ent.pack(fill=tk.X, padx=10, pady=2, ipady=3)
        ttk.Label(f, text="Escribe para filtrar (ej. canva, figma, pdf, gmail...)", style="Muted.TLabel").pack(
            anchor="w", padx=10
        )

        list_wrap = tk.Frame(f, bg=BG_PANEL)
        list_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)
        sb = tk.Scrollbar(list_wrap)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.skills_listbox = tk.Listbox(
            list_wrap,
            bg=BG_INPUT,
            fg=FG_TEXT,
            selectbackground=ACCENT_HOVER,
            selectforeground="#ffffff",
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
            font=("Consolas", 8),
            yscrollcommand=sb.set,
        )
        self.skills_listbox.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self.skills_listbox.yview)
        self.skills_listbox.bind("<Double-Button-1>", lambda e: self._view_selected_skill())

        sbtns = tk.Frame(f, bg=BG_PANEL)
        sbtns.pack(fill=tk.X, padx=10, pady=(2, 6))
        self._make_btn(sbtns, "Activar / Desactivar", self._toggle_selected_skill, bg=ACCENT_HOVER, fg="#ffffff").pack(
            fill=tk.X, pady=2
        )
        row2 = tk.Frame(sbtns, bg=BG_PANEL)
        row2.pack(fill=tk.X)
        self._make_btn(row2, "Ver SKILL.md", self._view_selected_skill).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 2))
        self._make_btn(row2, "↻ Refrescar", self._refresh_skills).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(2, 0))

    # ------------------------------------------------------------------
    # Tab 4: Sistema
    # ------------------------------------------------------------------

    def _build_system_tab(self) -> None:
        f = self.tab_sys
        ttk.Label(f, text="Estado del sistema:", font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(10, 4))
        self.sys_status_box = tk.Text(
            f,
            height=9,
            bg=BG_INPUT,
            fg=FG_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 8),
            padx=8,
            pady=6,
            state=tk.DISABLED,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.sys_status_box.pack(fill=tk.X, padx=10, pady=4)

        self.autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        ttk.Checkbutton(
            f,
            text="Iniciar Jarvis con Windows",
            variable=self.autostart_var,
            command=self._toggle_autostart,
        ).pack(anchor="w", padx=10, pady=(8, 4))

        btns = tk.Frame(f, bg=BG_PANEL)
        btns.pack(fill=tk.X, padx=10, pady=6)
        self._make_btn(btns, "↻ Refrescar todo (config, modelos, skills)", self._refresh_all_async).pack(fill=tk.X, pady=2)
        self._make_btn(btns, "🧹 Limpiar historial de conversación", self._clear_chat).pack(fill=tk.X, pady=2)
        self._make_btn(btns, "🌐 Abrir Edge rápido con Jarvis (CDP)", self._open_fast_edge).pack(fill=tk.X, pady=2)
        self._make_btn(btns, "📁 Abrir carpeta de Jarvis", lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT)])).pack(
            fill=tk.X, pady=2
        )
        self._make_btn(
            btns,
            "🧠 Abrir carpeta de Memoria y Gems",
            lambda: subprocess.Popen(["explorer.exe", str(PROJECT_ROOT / "data" / "memory")]),
        ).pack(fill=tk.X, pady=2)
        self._make_btn(btns, "📄 Abrir archivo de logs", self._open_logs).pack(fill=tk.X, pady=2)
        self._make_btn(
            btns,
            "🔄 Reiniciar ventana de Jarvis",
            self._restart_jarvis,
            bg="#7f1d1d",
            active_bg="#991b1b",
            font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, pady=(8, 2))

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
                    self.status_label.config(text=f"  {label}")
                elif kind == "busy":
                    self._is_busy = bool(payload)
                    self.send_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                    self.mic_btn.config(state=tk.DISABLED if self._is_busy else tk.NORMAL)
                elif kind == "models":
                    self._apply_models_list(payload)
                elif kind == "status_pills":
                    ollama_ok, vram_text, sys_dump = payload
                    self.ollama_pill.config(
                        text="Ollama: OK" if ollama_ok else "Ollama: OFF",
                        fg=GREEN if ollama_ok else RED,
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
                        "Jarvis — Confirmación de seguridad",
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

    def _append_system(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._append_raw("sys_msg", f"[{ts}] {msg}\n")

    def _append_user(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self._append_raw("user_hdr", f"Tú · {ts}\n")
        self._append_raw("user_msg", f"{msg}\n")

    def _append_bot(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self._append_raw("bot_hdr", f"Jarvis ({self.app.config.llm.model}) · {ts}\n")
        self._append_raw("bot_msg", f"{msg}\n")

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
        if not (event.state & 0x0001):  # sin Shift
            self._send_text_message()
            return "break"
        return ""

    def _on_shift_enter_key(self, event: tk.Event) -> str:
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
        self._enqueue("status", (PURPLE, "Pensando..."))

        def worker() -> None:
            t0 = time.monotonic()

            def on_event(kind: str, payload: dict[str, Any]) -> None:
                if kind == "status":
                    self._enqueue("status", (PURPLE, payload.get("detail", "Pensando...")))
                elif kind == "thinking" and self._show_thinking:
                    txt = str(payload.get("text", "")).strip()
                    if txt:
                        self._enqueue("append", ("think_msg", f"  💭 {txt[:400]}\n"))
                elif kind == "tool_call":
                    args = payload.get("arguments", {})
                    self._enqueue("status", (AMBER, f"Ejecutando: {payload.get('name')}"))
                    self._enqueue("append", ("tool_msg", f"  ⚙ {payload.get('name')}({args})\n"))
                elif kind == "tool_result":
                    mark = "✓" if payload.get("ok") else "✗"
                    self._enqueue("append", ("tool_msg", f"  {mark} {payload.get('name')}: {payload.get('preview', '')[:160]}\n"))

            try:
                reply = self.app.agent.run(text, on_event=on_event)
                dt = time.monotonic() - t0
                ts = datetime.now().strftime("%H:%M")
                self._enqueue("append", ("bot_hdr", f"Jarvis ({self.app.config.llm.model}) · {ts} ({dt:.1f}s)\n"))
                self._enqueue("append", ("bot_msg", f"{reply}\n"))
                if self.speak_var.get() and reply:
                    self._speak_text_worker(reply)
            except Exception as exc:
                self._enqueue("append", ("err_msg", f"Error: {exc}\n"))
            finally:
                self._enqueue("busy", False)
                self._enqueue("status", (GREEN, "Listo"))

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
                    silence_duration_sec=1.6,
                    max_duration_sec=20.0,
                    initial_wait_sec=6.0,
                )
                if audio.size == 0:
                    self._enqueue("append", ("sys_msg", "No se detectó voz.\n"))
                    return
                self._enqueue("status", (PURPLE, "Transcribiendo..."))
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
            defaultextension=".txt",
            filetypes=[("Texto", "*.txt"), ("Markdown", "*.md")],
            initialfile=f"jarvis_chat_{datetime.now().strftime('%Y%m%d_%H%M')}.txt",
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
            self.side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 10), pady=10)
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
            cfg.model = self.model_var.get().strip() or cfg.model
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

            self.root.title(f"Jarvis — Asistente Local ({cfg.model})")
            self.model_pill.config(text=f"Modelo: {cfg.model}")
            self._append_system(
                f"Configuración de modelo guardada: {cfg.model} (temp={cfg.temperature}, ctx={cfg.num_ctx}, think={cfg.think})."
            )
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

            mic_sel = self.mic_combo_var.get()
            v.input_device = None if not mic_sel or mic_sel.startswith("Predeterminado") else int(mic_sel.split("]", 1)[0].lstrip("["))
            spk_sel = self.spk_combo_var.get()
            v.output_device = None if not spk_sel or spk_sel.startswith("Predeterminado") else int(spk_sel.split("]", 1)[0].lstrip("["))

            if self.app.tts is not None:
                self.app.tts.config = v.tts
                self.app.tts.output_device = v.output_device
                self.app.tts._active_engine = None  # Forzar recarga si cambió motor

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
                "Hola, soy Jarvis. La voz local está configurada y funcionando correctamente."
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
        names = [m["name"] for m in models if m.get("name")]
        if names:
            self.model_combo["values"] = names
            desc = " · ".join(f"{m['name']} ({m['size_gb']} GB)" for m in models[:3])
            self.model_info_lbl.config(text=f"Instalados ({len(names)}): {desc}")
        else:
            self.model_info_lbl.config(text="No se encontraron modelos (¿Ollama encendido?)")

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
        self._append_system("Descargando modelo de VRAM (Modo Juego)...")

        def worker() -> None:
            ok = self.app.llm.unload_vram()
            self._enqueue("append", ("sys_msg", "VRAM liberada.\n" if ok else "No se pudo liberar VRAM.\n"))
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
                "\n".join(f"  - {m['name']} ({m['vram_gb']} GB VRAM)" for m in running)
                if running
                else "  (Ninguno cargado en VRAM)"
            )
            dump = (
                f"Ollama: {'ACTIVO' if ollama_ok else 'INACTIVO'}\n"
                f"URL: {self.app.config.llm.base_url}\n"
                f"{gpu_line}\n"
                f"Modelos en VRAM:\n{running_str}\n"
                f"Herramientas: {len(self.app.registry.list_names())}\n"
                f"Skills: {self.app.skills.count()} ({len(self.app.skills.active_skills)} activas)\n"
                f"Historial: {len(self.app.agent.history) // 2} turnos"
            )
            self._enqueue("status_pills", (ollama_ok, vram_text, dump))

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_all_async(self) -> None:
        self._refresh_models_async()
        self._refresh_status_async()
        self._refresh_audio_devices()
        self._refresh_gems()
        self.app.skills.refresh()
        self.skills_count_lbl.config(text=f"Skills disponibles ({self.app.skills.count()}):")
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
            badge = "★" if active else " "
            self.skills_listbox.insert(tk.END, f"{badge} {s.name}  ({s.source})")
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
        win = tk.Toplevel(self.root)
        win.title(f"Skill — {item['name']} ({item['source']})")
        win.geometry("760x560")
        win.configure(bg=BG_DARK)
        txt = scrolledtext.ScrolledText(
            win,
            wrap=tk.WORD,
            bg=BG_PANEL,
            fg=FG_TEXT,
            font=("Consolas", 9),
            padx=12,
            pady=10,
        )
        txt.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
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
        self._append_system("Reiniciando Jarvis...")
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
