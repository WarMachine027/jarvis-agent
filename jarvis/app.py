"""Orquestador principal 24/7 de Jarvis (voz continua + agente local + bandeja del sistema)."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from jarvis.config import PROJECT_ROOT, JarvisConfig, load_config
from jarvis.core.agent import JarvisAgent
from jarvis.core.api_server import LocalOpenAIAPIServer
from jarvis.core.knowledge_base import LocalKnowledgeBase, register_knowledge_tools
from jarvis.core.llm import LocalLLMClient
from jarvis.core.loop_guard import EchoFilter
from jarvis.core.memory import MemoryManager, register_memory_tools
from jarvis.core.redact import RedactingLogFilter
from jarvis.core.routines import execute_routine, load_routines
from jarvis.core.safety import ConfirmationGuard, evaluate_confirmation_reply
from jarvis.core.scheduler import BackgroundScheduler, ScheduledTask
from jarvis.core.skills import SkillManager, register_skill_tools
from jarvis.core.state import AgentState, StateManager
from jarvis.tools.local_connectors import LocalTelegramBridge, register_local_connector_tools
from jarvis.tools.pc_care import pop_due_reminders, register_pc_care_tools
from jarvis.ui.pilot_hud import PilotSafetyMonitor, set_global_pilot_monitor
from jarvis.voice.speaker_verify import get_effective_voice_threshold_info, verify_speaker
from jarvis.tools.browser import PersistentBrowserManager, register_browser_tools
from jarvis.tools.desktop import register_desktop_tools
from jarvis.tools.engineering_utils import register_engineering_tools
from jarvis.tools.files import register_file_tools
from jarvis.tools.mcp_bridge import MCPBridge, register_mcp_meta_tools
from jarvis.tools.openjarvis_dev import register_openjarvis_dev_tools
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec
from jarvis.tools.spotify import register_spotify_tools
from jarvis.tools.system_power import register_system_power_tools
from jarvis.tools.web_access import register_web_and_search_tools
from jarvis.tools.watchers import BackgroundWatcherManager, register_watcher_tools
from jarvis.tools.windows_apps import register_windows_tools
from jarvis.ui.hotkeys import GlobalHotkeyManager, emit_global_cancel_signal
from jarvis.ui.tray import JarvisTray
from jarvis.voice.audio import ThinkingHeartbeat, play_chime, record_command
from jarvis.voice.stt import LocalSTT
from jarvis.voice.tts import LocalTTS
from jarvis.voice.wakeword import WakeWordDetector

logger = logging.getLogger(__name__)


def setup_logging(config: JarvisConfig, verbose_console: bool = False) -> Path:
    log_path = config.resolve_path(config.logging.file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, config.logging.level.upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)
    for old_h in list(root.handlers):
        root.removeHandler(old_h)
        try:
            old_h.close()
        except Exception:
            pass

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = RotatingFileHandler(
        log_path,
        maxBytes=config.logging.max_bytes,
        backupCount=config.logging.backup_count,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    fh.addFilter(RedactingLogFilter())
    root.addHandler(fh)

    if verbose_console:
        ch = logging.StreamHandler()
        ch.setFormatter(fmt)
        ch.addFilter(RedactingLogFilter())
        root.addHandler(ch)

    return log_path


class JarvisApplication:
    """Ensambla y ejecuta todos los subsistemas locales de Jarvis."""

    def __init__(self, config: JarvisConfig, cli_mode: bool = False, config_path: str | Path | None = None) -> None:
        self.config = config
        self.config_path = Path(config_path) if config_path else (PROJECT_ROOT / "config.yaml")
        self._config_mtime: float = self.config_path.stat().st_mtime if self.config_path.exists() else 0.0
        self.cli_mode = cli_mode
        self.state = StateManager()
        self.hotkeys: Optional[GlobalHotkeyManager] = None

        # 1. Cliente LLM multi-backend (Ollama local por defecto + OpenAI-compatible híbrido opcional)
        self.llm = LocalLLMClient(config.llm, engine_config=config.engine)
        self.api_server: Optional[LocalOpenAIAPIServer] = None
        self.telegram_bridge: Optional[LocalTelegramBridge] = None
        self.echo_filter = EchoFilter(window_seconds=22.0)
        self._tts_announce_lock = threading.Lock()
        self.watchers = BackgroundWatcherManager(on_notify=self._on_watcher_notify)
        self.scheduler = BackgroundScheduler(on_execute=self._run_scheduled_task, poll_seconds=15.0)
        self.pilot_monitor = PilotSafetyMonitor(on_stop=lambda reason: self.cancel_current_operation())
        set_global_pilot_monitor(self.pilot_monitor)

        # 2. Guardia de seguridad (callback conectado según modo voz o CLI)
        self.safety = ConfirmationGuard(
            config=config.safety,
            confirm_callback=self._cli_confirm if cli_mode else self._voice_confirm,
        )

        # 3. Memoria persistente + Skills de Antigravity + Gems + Navegador persistente Edge + Registro de herramientas
        self.memory = MemoryManager(memory_dir=config.resolve_path("data/memory"))
        self.skills = SkillManager(config=config.skills, app_config=config)
        self.browser = PersistentBrowserManager(
            config=config.browser,
            profile_dir=config.resolve_path(config.browser.user_data_dir),
            safety_guard=self.safety,
        )
        self.knowledge_base = LocalKnowledgeBase(
            db_path=config.resolve_path("data/knowledge.db"),
            ollama_base_url=config.llm.base_url,
        )
        self.registry = ToolRegistry(safety_guard=self.safety, capability_checker=self._check_tool_capability)
        register_windows_tools(self.registry)
        register_spotify_tools(self.registry)
        register_desktop_tools(self.registry)
        register_browser_tools(self.registry, self.browser)
        register_file_tools(self.registry)
        register_engineering_tools(self.registry)
        register_openjarvis_dev_tools(self.registry)
        register_web_and_search_tools(self.registry)
        register_system_power_tools(self.registry)
        register_memory_tools(self.registry, self.memory)
        register_knowledge_tools(self.registry, self.knowledge_base)
        register_pc_care_tools(self.registry, safety_guard=self.safety, webcam_analyzer=self._analyze_webcam_bytes)
        register_local_connector_tools(
            self.registry,
            get_home_city=lambda: self.config.connectors.home_city,
            get_ics_source=lambda: self.config.connectors.calendar_ics,
        )
        register_watcher_tools(self.registry, self.watchers)
        register_skill_tools(self.registry, self.skills)
        self.mcp = MCPBridge(config=config.mcp)
        register_mcp_meta_tools(self.registry, self.mcp)
        try:
            self.mcp.start_and_register(self.registry)
        except Exception:
            logger.exception("Error inicializando MCPBridge; Jarvis continuará con herramientas locales.")
        self._pending_vram_unload = False
        self.registry.register(
            ToolSpec(
                name="release_vram",
                description="Libera toda la memoria de video (VRAM) de la GPU descargando el modelo de Ollama (ideal para Modo Juego).",
                parameters={"type": "object", "properties": {}, "required": []},
                handler=self._schedule_vram_release,
            )
        )
        self.registry.register(
            ToolSpec(
                name="get_vram_status",
                description="Consulta en tiempo real cuánta memoria de video (VRAM) está usando tu GPU NVIDIA RTX 5070 y Ollama.",
                parameters={"type": "object", "properties": {}, "required": []},
                handler=self._get_vram_status,
            )
        )

        # 4. Agente
        self.agent = JarvisAgent(
            config=config,
            llm=self.llm,
            tools=self.registry,
            state=self.state,
            memory=self.memory,
            skills=self.skills,
        )

        # 5. Subsistema de voz (solo cargado en modo voz)
        self.stt: Optional[LocalSTT] = None
        self.tts: Optional[LocalTTS] = None
        self.wake: Optional[WakeWordDetector] = None
        self.tray: Optional[JarvisTray] = None
        self._voice_thread: Optional[threading.Thread] = None
        self.voice_transcript_cb: Optional[Callable[[str, str], None]] = None
        self._heartbeat = ThinkingHeartbeat(
            output_device=config.voice.output_device,
            volume=config.voice.wake_word.heartbeat_volume,
        )
        self.state.subscribe(self._on_state_for_heartbeat)

    def _emit_voice_transcript(self, role: str, text: str) -> None:
        """Envía transcripciones en vivo del servicio 24/7 al panel Studio (si está unificado/abierto)."""
        cb = self.voice_transcript_cb
        if cb is not None and text:
            try:
                cb(role, text)
            except Exception:
                pass

    def _maybe_reload_live_config(self) -> None:
        """Sincroniza en vivo config.yaml (voz, nombre, wake words, modelo, tema y atajos) entre Studio y el servicio 24/7."""
        try:
            if not self.config_path.exists():
                return
            mtime = self.config_path.stat().st_mtime
            if mtime <= self._config_mtime:
                return
            self._config_mtime = mtime
            old = self.config
            fresh = load_config(self.config_path)
            self.config = fresh
            self.agent.config = fresh
            self.llm.config = fresh.llm
            self.llm.engine_config = fresh.engine
            if fresh.llm != old.llm or fresh.engine != old.engine:
                self.llm.reload_client()
            self.safety.config = fresh.safety
            if hasattr(self, "skills") and self.skills is not None:
                self.skills.config = fresh.skills
            if hasattr(self, "knowledge_base") and self.knowledge_base is not None:
                self.knowledge_base.ollama_base_url = fresh.llm.base_url
            if self.stt is not None:
                self.stt.config = fresh.voice.stt
                self.stt.assistant_name = fresh.identity.name
            tts_changed = (
                fresh.voice.tts != old.voice.tts
                or fresh.voice.output_device != old.voice.output_device
            )
            if self.tts is not None:
                self.tts.config = fresh.voice.tts
                self.tts.output_device = fresh.voice.output_device
                if tts_changed:
                    self.tts.reset_engine()
            if self.wake is not None:
                self.wake.voice_config = fresh.voice
                self.wake.cfg = fresh.voice.wake_word
            if self._heartbeat is not None:
                self._heartbeat.volume = fresh.voice.wake_word.heartbeat_volume
                self._heartbeat.output_device = fresh.voice.output_device
            tray_changed = (
                fresh.theme != old.theme
                or fresh.identity.name != old.identity.name
                or fresh.ui.mandala_mode != old.ui.mandala_mode
            )
            if self.tray is not None and tray_changed:
                self.tray.reload_theme(fresh.theme, assistant_name=fresh.identity.name, mandala_mode=fresh.ui.mandala_mode)
            old_hks = (
                old.ui.hotkey_invoke,
                old.ui.hotkey_cancel,
                getattr(old.ui, "hotkey_pause", "ctrl+alt+p"),
                getattr(old.ui, "hotkey_panel", "ctrl+alt+j"),
            )
            new_hks = (
                fresh.ui.hotkey_invoke,
                fresh.ui.hotkey_cancel,
                getattr(fresh.ui, "hotkey_pause", "ctrl+alt+p"),
                getattr(fresh.ui, "hotkey_panel", "ctrl+alt+j"),
            )
            if self.hotkeys is not None and new_hks != old_hks:
                self.hotkeys.reload(*new_hks)
            if (
                tts_changed
                or tray_changed
                or new_hks != old_hks
                or fresh.llm != old.llm
                or fresh.voice.wake_word != old.voice.wake_word
                or fresh.voice.speaker_id != old.voice.speaker_id
            ):
                logger.info(
                    "Configuración recargada en vivo: nombre=%s, motor_tts=%s, modelo=%s",
                    fresh.identity.name,
                    fresh.voice.tts.engine,
                    fresh.llm.model,
                )
        except Exception as exc:
            logger.debug("No se pudo recargar config.yaml en vivo: %s", exc)

    def _play_cue(self, cue: str) -> None:
        """Reproduce un aviso sonoro breve (start/end) respetando modo silencio y configuración de chimes."""
        if getattr(self.config.ui, "silent_mode", False) or not self.config.voice.wake_word.play_chimes:
            return
        kind = "wake" if cue in ("start", "wake") else ("done" if cue in ("end", "done") else cue)
        vol = self.config.voice.wake_word.chime_volume
        out_dev = self.config.voice.output_device
        threading.Thread(
            target=play_chime,
            args=(kind,),
            kwargs={"output_device": out_dev, "volume": vol},
            name="JarvisCueChime",
            daemon=True,
        ).start()

    def toggle_pause_listening(self) -> None:
        """Pausa o reanuda la escucha por micrófono 24/7 desde el atajo global."""
        if self.state.is_paused:
            self.state.resume()
            logger.info("Escucha 24/7 REANUDADA por atajo global.")
            self._play_cue("start")
        else:
            self.state.pause()
            if self.tts is not None:
                self.tts.stop()
            self._heartbeat.stop()
            logger.info("Escucha 24/7 PAUSADA por atajo global.")
            self._play_cue("end")

    def cancel_current_operation(self) -> None:
        """Cancela la operación activa (LLM, herramientas, TTS streaming y sonido de pensamiento)."""
        self.agent.cancel()
        ss = getattr(self, "_active_stream_speaker", None)
        if ss is not None:
            try:
                ss.abort()
            except Exception:
                pass
        if self.tts is not None:
            self.tts.stop()
        self._heartbeat.stop()
        if not self.state.should_stop and not self.state.is_paused:
            self.state.set_state(AgentState.LISTENING, "Cancelado")

    def _on_state_for_heartbeat(self, new_state: AgentState, _detail: str) -> None:
        if getattr(self.config.ui, "silent_mode", False) or not self.config.voice.wake_word.thinking_heartbeat:
            self._heartbeat.stop()
            return
        if new_state in (AgentState.THINKING, AgentState.EXECUTING):
            self._heartbeat.output_device = self.config.voice.output_device
            self._heartbeat.start()
        else:
            self._heartbeat.stop()

    def _schedule_vram_release(self) -> ToolResult:
        self._pending_vram_unload = True
        return ToolResult(ok=True, output="VRAM programada para liberarse a 0 MB al terminar esta respuesta.")

    def _get_vram_status(self) -> ToolResult:
        import subprocess

        try:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name,memory.used,memory.free,memory.total", "--format=csv,noheader"],
                text=True,
                timeout=4,
                **hidden_subprocess_kwargs(),
            ).strip()
            parts = [p.strip() for p in out.split(",")]
            return ToolResult(
                ok=True,
                output={
                    "gpu": parts[0] if len(parts) > 0 else "NVIDIA GPU",
                    "vram_used": parts[1] if len(parts) > 1 else out,
                    "vram_free": parts[2] if len(parts) > 2 else "",
                    "vram_total": parts[3] if len(parts) > 3 else "",
                    "note": "El modelo de Ollama se descarga automáticamente a 0 MB tras 90 segundos sin uso.",
                },
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude consultar nvidia-smi: {exc}")

    def release_all_vram(self) -> dict[str, str]:
        """Libera toda la VRAM/RAM de modelos activos (Ollama, RVC v2, TTS, Whisper STT)."""
        import gc

        status: dict[str, str] = {}
        try:
            self.llm.unload_all_models()
            status["ollama"] = "ok"
        except Exception as exc:
            status["ollama"] = f"error: {exc}"
        try:
            from jarvis.voice.rvc_engine import RVC_ENGINE

            RVC_ENGINE.unload()
            status["rvc"] = "ok"
        except Exception as exc:
            status["rvc"] = f"error: {exc}"
        if self.tts is not None:
            try:
                self.tts.unload()
                status["tts"] = "ok"
            except Exception as exc:
                status["tts"] = f"error: {exc}"
        if self.stt is not None:
            try:
                self.stt.unload()
                status["stt"] = "ok"
            except Exception as exc:
                status["stt"] = f"error: {exc}"
        gc.collect()
        try:
            import sys

            torch = sys.modules.get("torch")
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        logger.info("Liberación total de VRAM/RAM completada: %s", status)
        return status

    def _release_vram_now(self) -> None:
        threading.Thread(target=self.release_all_vram, name="JarvisUnloadVRAM", daemon=True).start()

    def _on_watcher_notify(self, msg: str) -> None:
        """Anuncia de forma serializada el aviso de un observador en segundo plano."""
        logger.info("Watcher: %s", msg)
        self._emit_voice_transcript("bot", f"🔔 {msg}")
        if self.tts is None or getattr(self.config.ui, "silent_mode", False) or self.state.is_paused:
            return

        def _speak() -> None:
            with self._tts_announce_lock:
                if self.tts is None or getattr(self.config.ui, "silent_mode", False) or self.state.is_paused:
                    return
                if self.config.voice.wake_word.play_chimes:
                    play_chime("confirm", output_device=self.config.voice.output_device, volume=self.config.voice.wake_word.chime_volume)
                self.echo_filter.remember_said(msg)
                self.tts.speak(msg)

        threading.Thread(target=_speak, name="JarvisWatcherTTS", daemon=True).start()

    def _reminders_only_loop(self) -> None:
        """Sondea recordatorios locales aunque el programador de tareas cron esté desactivado."""
        while not self.state.should_stop:
            try:
                self._check_due_reminders()
            except Exception as exc:
                logger.debug("Error verificando recordatorios locales: %s", exc)
            if self.state.stop_event.wait(15.0):
                break

    def _check_tool_capability(self, tool_name: str) -> tuple[bool, str]:
        """Verifica la matriz de permisos configurada por el usuario antes de ejecutar cada herramienta."""
        caps = getattr(self.config, "capabilities", None)
        if caps is None:
            return True, ""
        if tool_name in ("run_powershell", "run_python_sandbox") and not caps.allow_powershell:
            return False, "Permiso desactivado por el usuario: PowerShell / Sandbox Python (`allow_powershell=false`)."
        if tool_name in ("write_text_file", "edit_text_file", "apply_code_patch", "copy_or_move_file", "delete_file") and not caps.allow_file_write:
            return False, "Permiso desactivado por el usuario: escritura/borrado de archivos (`allow_file_write=false`)."
        if tool_name.startswith("desktop_") and not caps.allow_desktop_pilot:
            return False, "Permiso desactivado por el usuario: Modo Piloto de escritorio (`allow_desktop_pilot=false`)."
        if (tool_name.startswith("browser_") or tool_name == "open_in_my_edge") and not caps.allow_browser:
            return False, "Permiso desactivado por el usuario: control de navegador (`allow_browser=false`)."
        if tool_name in ("web_search", "fetch_url") and not caps.allow_web_access:
            return False, "Permiso desactivado por el usuario: acceso web (`allow_web_access=false`)."
        if tool_name.startswith("whatsapp_") and not caps.allow_whatsapp:
            return False, "Permiso desactivado por el usuario: WhatsApp (`allow_whatsapp=false`)."
        if tool_name == "webcam_look" and not caps.allow_webcam:
            return False, "Permiso desactivado por el usuario: cámara web (`allow_webcam=false`)."
        if tool_name in ("weather_forecast", "news_briefing", "calendar_ics_events", "morning_brief") and not caps.allow_connectors:
            return False, "Permiso desactivado por el usuario: conectores externos (`allow_connectors=false`)."
        if tool_name.startswith("mcp_") and not getattr(caps, "allow_mcp", True):
            return False, "Permiso desactivado por el usuario: servidores MCP (`allow_mcp=false`)."

        # Activar el monitor físico Esc×2 / movimiento de ratón durante pasos Pilot
        if tool_name.startswith("desktop_"):
            self.pilot_monitor.begin_desktop_step()
        return True, ""

    def _analyze_webcam_bytes(self, img_bytes: bytes, prompt: str) -> str:
        import base64

        caps = self.llm.get_capabilities()
        if not caps.vision:
            raise RuntimeError(
                f"El modelo actual ('{self.config.llm.model}') no tiene visión multimodal. "
                "Cambia a un modelo con 👁 Visión (ej. qwen3-vl:4b o gemma4:e4b) en la pestaña Modelo."
            )
        b64 = base64.b64encode(img_bytes).decode("ascii")
        resp = self.llm.chat(messages=[{"role": "user", "content": prompt, "images": [b64]}], tools=None, temperature=0.15)
        return resp.content

    def _check_due_reminders(self) -> None:
        for rem in pop_due_reminders():
            msg = f"Recordatorio: {rem.get('text', '')}"
            logger.info("Disparando %s", msg)
            if self.tts is not None and not getattr(self.config.ui, "silent_mode", False):
                if self.config.voice.wake_word.play_chimes:
                    play_chime("confirm", output_device=self.config.voice.output_device, volume=self.config.voice.wake_word.chime_volume)
                self.echo_filter.remember_said(msg)
                self.tts.speak(msg)

    def start_telegram_bridge(self) -> tuple[bool, str]:
        c = self.config.connectors
        if self.telegram_bridge is not None and self.telegram_bridge.is_running:
            return True, "Telegram ya activo"
        self.telegram_bridge = LocalTelegramBridge(
            bot_token_env=c.telegram_bot_token_env,
            allowed_chat_ids=c.telegram_allowed_chat_ids,
            on_message=lambda txt: self.agent.run(txt),
        )
        return self.telegram_bridge.start()

    def stop_telegram_bridge(self) -> None:
        if self.telegram_bridge is not None:
            self.telegram_bridge.stop()
            self.telegram_bridge = None

    def _run_scheduled_task(self, task: ScheduledTask) -> None:
        """Ejecuta una tarea del programador (rutina cero-LLM, prompt, release_vram o health_check)."""
        act = (task.action or "").strip()
        if act == "release_vram":
            self._release_vram_now()
            return
        if act == "health_check":
            from jarvis.core.doctor import run_doctor

            rep = run_doctor(self.config)
            logger.info("Chequeo programado: %d OK, %d warn, %d fail", rep.ok_count, rep.warn_count, rep.fail_count)
            return
        if act.startswith("routine:"):
            target = act.split(":", 1)[1].strip().lower()
            for r in load_routines():
                if r.id.lower() == target or r.name.lower() == target:
                    if getattr(task, "approval_mode", "restricted") != "trusted":
                        with self.safety.proactive_context():
                            execute_routine(r, self.registry, self.state, lambda _k, _p: None)
                    else:
                        execute_routine(r, self.registry, self.state, lambda _k, _p: None)
                    return
            logger.warning("Rutina programada no encontrada: %s", target)
            return
        if act.startswith("prompt:"):
            prompt_txt = act.split(":", 1)[1].strip()
            if prompt_txt:
                if getattr(task, "approval_mode", "restricted") != "trusted":
                    with self.safety.proactive_context():
                        reply = self.agent.run(prompt_txt)
                else:
                    reply = self.agent.run(prompt_txt)
                logger.info("Respuesta de tarea programada '%s': %s", task.name, reply[:200])
                if self.tts is not None and not getattr(self.config.ui, "silent_mode", False) and reply:
                    self.echo_filter.remember_said(reply)
                    with self._tts_announce_lock:
                        self.tts.speak(reply)

    def start_api_server(self) -> tuple[bool, str]:
        cfg = self.config.api_server
        if self.api_server is not None and self.api_server.is_running:
            return True, f"Ya activo en {self.api_server.base_url}"
        self.api_server = LocalOpenAIAPIServer(
            app=self,
            host=cfg.host,
            port=cfg.port,
            api_key_env=cfg.api_key_env,
            phone_link_enabled=bool(getattr(cfg, "phone_link_enabled", False)),
        )
        return self.api_server.start()

    def stop_api_server(self) -> None:
        if self.api_server is not None:
            self.api_server.stop()
            self.api_server = None

    def _init_voice_stack(self) -> None:
        self.stt = LocalSTT(
            config=self.config.voice.stt,
            language=self.config.voice.language,
            download_root=self.config.resolve_path("models/whisper"),
            assistant_name=self.config.identity.name,
        )
        self.tts = LocalTTS(
            config=self.config.voice.tts,
            model_path=self.config.resolve_path(self.config.voice.tts.voice_model),
            config_path=self.config.resolve_path(self.config.voice.tts.voice_config),
            output_device=self.config.voice.output_device,
            kokoro_model_path=self.config.resolve_path(self.config.voice.tts.kokoro_model),
            kokoro_voices_path=self.config.resolve_path(self.config.voice.tts.kokoro_voices),
        )
        self.wake = WakeWordDetector(
            voice_config=self.config.voice,
            stt=self.stt,
            state=self.state,
            oww_model_dir=self.config.resolve_path("models/openwakeword"),
        )
        self.stt.load()
        self.tts.load()
        self.wake.load()

    def _cli_confirm(self, summary: str) -> bool:
        self.state.set_state(AgentState.CONFIRMING, summary)
        print(f"\n[SEGURIDAD - CONFIRMACIÓN REQUERIDA]\n{summary}")
        try:
            ans = input("Tu respuesta ('sí, confirma' / 'cancela'): ").strip()
        except EOFError:
            return False
        verdict = evaluate_confirmation_reply(ans, self.config.safety)
        return verdict is True

    def _voice_confirm(self, summary: str) -> bool:
        """Protocolo de confirmación verbal obligatorio antes de acciones irreversibles."""
        if self.tts is None or self.stt is None:
            logger.warning("Confirmación por voz solicitada sin pila TTS/STT lista; se cancela por seguridad.")
            return False
        self.state.set_state(AgentState.CONFIRMING, "Esperando confirmación verbal...")
        chime_vol = self.config.voice.wake_word.chime_volume

        if self.config.voice.wake_word.play_chimes:
            play_chime("confirm", output_device=self.config.voice.output_device, volume=chime_vol)

        self.tts.speak(summary)

        for attempt in range(2):
            if self.config.voice.wake_word.play_chimes:
                play_chime("wake", output_device=self.config.voice.output_device, volume=chime_vol)
                time.sleep(0.08)
            audio = record_command(
                sample_rate=self.config.voice.sample_rate,
                input_device=self.config.voice.input_device,
                rms_threshold=self.wake.current_rms_threshold if self.wake else float(self.config.voice.wake_word.min_rms_threshold),
                silence_duration_sec=1.0,
                max_duration_sec=min(8.0, self.config.safety.confirmation_timeout_sec),
                initial_wait_sec=min(8.0, self.config.safety.confirmation_timeout_sec),
                stop_event=self.state.stop_event,
            )
            if self.config.voice.wake_word.play_chimes:
                play_chime("done", output_device=self.config.voice.output_device, volume=chime_vol)
            reply = self.stt.transcribe_pcm(
                audio,
                sample_rate=self.config.voice.sample_rate,
                initial_prompt="Sí, confirma. Confirmo. Cancela. No.",
            )
            logger.info("Respuesta de confirmación escuchada (intento %d): '%s'", attempt + 1, reply)
            verdict = evaluate_confirmation_reply(reply, self.config.safety)
            if verdict is True:
                self.tts.speak("Confirmado, procedo.")
                return True
            if verdict is False:
                self.tts.speak("Entendido, acción cancelada.")
                return False
            if attempt == 0:
                self.tts.speak("No te entendí con claridad. Di 'sí, confirma' para continuar o 'cancela'.")

        self.tts.speak("No recibí confirmación clara, así que cancelé la acción por seguridad.")
        return False

    def _recover_audio_subsystem(self, err: Exception) -> None:
        """Reinicializa PortAudio/sounddevice y limpia buffers tras un error de micrófono/altavoz o Bluetooth."""
        err_txt = str(err).lower()
        audio_like = any(
            tok in err_txt
            for tok in ("portaudio", "sounddevice", "invalid device", "host error", "stream", "audio", "mic", "device unavailable")
        )
        try:
            self._heartbeat.stop()
        except Exception:
            pass
        try:
            if self.tts is not None:
                self.tts.stop()
                if audio_like:
                    self.tts.reset_engine()
        except Exception:
            pass
        try:
            if self.wake is not None:
                self.wake.reset_buffer()
        except Exception:
            pass
        if audio_like:
            logger.warning("Detectado fallo de dispositivo de audio (%s); verificando dispositivos...", err)
            try:
                import sounddevice as sd

                try:
                    devs = sd.query_devices()
                except Exception:
                    sd._terminate()
                    sd._initialize()
                    devs = sd.query_devices()
                n_devs = len(devs)
                if self.config.voice.input_device is not None and (
                    self.config.voice.input_device < 0 or self.config.voice.input_device >= n_devs
                ):
                    logger.warning("Micrófono [%s] desconectado; usando predeterminado del sistema.", self.config.voice.input_device)
                    self.config.voice.input_device = None
                if self.config.voice.output_device is not None and (
                    self.config.voice.output_device < 0 or self.config.voice.output_device >= n_devs
                ):
                    logger.warning("Salida [%s] desconectada; usando predeterminada del sistema.", self.config.voice.output_device)
                    self.config.voice.output_device = None
                if self.tts is not None:
                    self.tts.output_device = self.config.voice.output_device
                if self._heartbeat is not None:
                    self._heartbeat.output_device = self.config.voice.output_device
            except Exception as exc_sd:
                logger.warning("No se pudo recuperar PortAudio: %s", exc_sd)

    def announce_phone_notification(self, sender: str, app_name: str, text: str) -> None:
        """Lee en voz alta una notificación entrante del teléfono (OpenUltron #447) respetando silencio/pausa."""
        if getattr(self.config.ui, "silent_mode", False) or self.state.is_paused:
            return
        if self.tts is None:
            return
        msg = f"Notificación de {app_name or 'tu teléfono'}: {sender or 'contacto'} dice: {text}"
        self.echo_filter.remember_said(msg)
        threading.Thread(
            target=lambda: self.tts.speak(msg) if self.tts is not None else None,
            name="JarvisPhoneNoticeTTS",
            daemon=True,
        ).start()

    def _voice_loop(self) -> None:
        """Bucle continuo 24/7 autorreparable: se recupera solo ante errores de audio, STT, TTS o red."""
        outer_err_count = 0
        while not self.state.should_stop:
            try:
                engine_mode = getattr(getattr(self.config, "engine", None), "mode", "ollama")
                if engine_mode != "openai_compat":
                    self.state.set_state(AgentState.STARTING, "Verificando Ollama...")
                    retry_n = 0
                    while not self.llm.ensure_server_running(wait_seconds=12.0):
                        if self.state.should_stop:
                            return
                        retry_n += 1
                        self.state.set_state(
                            AgentState.ERROR,
                            f"Esperando Ollama (reintento {retry_n})...",
                        )
                        logger.warning("Ollama aún no responde (reintento %d); reintentando en 4s...", retry_n)
                        time.sleep(4.0)
                else:
                    self.state.set_state(AgentState.STARTING, "Usando backend compatible con OpenAI...")

                # Precalentar solo si warmup_on_start está activo (false por defecto para dejar 0 MB VRAM en juegos)
                warmup_thread = None
                if self.config.llm.warmup_on_start:
                    warmup_thread = threading.Thread(target=self.llm.warmup, name="JarvisLLMWarmup", daemon=True)
                    warmup_thread.start()

                self._init_voice_stack()
                if warmup_thread is not None:
                    warmup_thread.join(timeout=20.0)
                assert self.wake is not None and self.stt is not None and self.tts is not None

                outer_err_count = 0
                chime_vol = self.config.voice.wake_word.chime_volume
                assistant_name = (getattr(getattr(self.config, "identity", None), "name", "") or "Jarvis").strip()
                self.state.set_state(AgentState.LISTENING, f"Esperando '{assistant_name}'...")
                logger.info("%s listo y escuchando 24/7 (modelo: %s).", assistant_name, self.config.llm.model)
                if not getattr(self.config.ui, "silent_mode", False):
                    self.tts.speak(f"{assistant_name} listo. Di mi nombre cuando me necesites.")

                consec_errs = 0
                pending_barge_in_audio: Optional[np.ndarray] = None
                while not self.state.should_stop:
                    try:
                        self._maybe_reload_live_config()
                        chime_vol = self.config.voice.wake_word.chime_volume
                        assistant_name = (getattr(getattr(self.config, "identity", None), "name", "") or "Jarvis").strip()
                        use_silero = bool(getattr(self.config.voice.wake_word, "use_silero_vad", True))
                        from jarvis.voice.turn_latency import TURN_LATENCY_STATS, TurnLatencyTracker

                        tracker = TurnLatencyTracker(source="voice")
                        tracker.mark_turn_start()

                        if pending_barge_in_audio is not None and pending_barge_in_audio.size > 0:
                            seed_audio = pending_barge_in_audio
                            pending_barge_in_audio = None
                            logger.info("Turno inmediato por interrupción Barge-in (%d muestras).", seed_audio.size)
                            self.state.set_state(AgentState.RECORDING, "Escuchando tu interrupción...")
                            audio = record_command(
                                sample_rate=self.config.voice.sample_rate,
                                input_device=self.config.voice.input_device,
                                rms_threshold=self.wake.current_rms_threshold,
                                silence_duration_sec=self.config.voice.wake_word.silence_duration_sec,
                                max_duration_sec=self.config.voice.wake_word.max_command_sec,
                                initial_wait_sec=4.0,
                                stop_event=self.state.stop_event,
                                use_silero_vad=use_silero,
                                initial_audio=seed_audio,
                            )
                            tracker.mark_speech_end()
                            if self.config.voice.wake_word.play_chimes and not getattr(self.config.ui, "silent_mode", False):
                                play_chime("done", output_device=self.config.voice.output_device, volume=chime_vol)
                            if audio.size == 0 or self.state.is_paused:
                                consec_errs = 0
                                continue
                            sp_cfg = getattr(self.config.voice, "speaker_id", None)
                            if sp_cfg and sp_cfg.enabled:
                                is_short_bi = (audio.size / float(max(1, self.config.voice.sample_rate))) < 2.2
                                use_cal_bi = bool(getattr(sp_cfg, "auto_threshold", True))
                                ok_spk, sim = verify_speaker(
                                    audio,
                                    sample_rate=self.config.voice.sample_rate,
                                    threshold=sp_cfg.threshold,
                                    short_utterance=is_short_bi,
                                    use_calibrated=use_cal_bi,
                                )
                                if not ok_spk:
                                    b_name, eff_bi = get_effective_voice_threshold_info(
                                        threshold=sp_cfg.threshold,
                                        short_utterance=is_short_bi,
                                        use_calibrated=use_cal_bi,
                                    )
                                    logger.info("Barge-in ignorado por Voice ID [%s] (similitud %.3f < %.2f)", b_name, sim, eff_bi)
                                    consec_errs = 0
                                    continue
                            self.state.set_state(AgentState.THINKING, "Transcribiendo voz...")
                            tracker.mark_stt_start()
                            command_text = self.stt.transcribe_pcm(audio, sample_rate=self.config.voice.sample_rate)
                            tracker.mark_stt_end()
                        else:
                            if not self.state.is_paused:
                                self.state.set_state(AgentState.LISTENING, f"Esperando '{assistant_name}'...")

                            event = self.wake.wait_for_wake()
                            self._maybe_reload_live_config()
                            assistant_name = (getattr(getattr(self.config, "identity", None), "name", "") or "Jarvis").strip()
                            if self.state.should_stop or not event.triggered:
                                break

                            command_text = event.inline_command.strip()

                            if not command_text:
                                self.state.set_state(AgentState.RECORDING, "Escuchando tu instrucción...")
                                if self.config.voice.wake_word.play_chimes and not getattr(self.config.ui, "silent_mode", False):
                                    play_chime("wake", output_device=self.config.voice.output_device, volume=chime_vol)
                                    time.sleep(0.08)

                                audio = record_command(
                                    sample_rate=self.config.voice.sample_rate,
                                    input_device=self.config.voice.input_device,
                                    rms_threshold=self.wake.current_rms_threshold,
                                    silence_duration_sec=self.config.voice.wake_word.silence_duration_sec,
                                    max_duration_sec=self.config.voice.wake_word.max_command_sec,
                                    initial_wait_sec=6.0,
                                    stop_event=self.state.stop_event,
                                    use_silero_vad=use_silero,
                                )
                                tracker.mark_speech_end()
                                if self.config.voice.wake_word.play_chimes and not getattr(self.config.ui, "silent_mode", False):
                                    play_chime("done", output_device=self.config.voice.output_device, volume=chime_vol)

                                if audio.size == 0 or self.state.is_paused:
                                    if self.state.is_paused:
                                        logger.info("Escucha pausada: comando descartado.")
                                    else:
                                        logger.info("No se detectó comando tras wake word.")
                                    consec_errs = 0
                                    continue

                                sp_cfg = getattr(self.config.voice, "speaker_id", None)
                                if sp_cfg and sp_cfg.enabled and event.source != "manual":
                                    is_short_cmd = (audio.size / float(max(1, self.config.voice.sample_rate))) < 2.2
                                    use_cal_cmd = bool(getattr(sp_cfg, "auto_threshold", True))
                                    b_name, cmd_eff = get_effective_voice_threshold_info(
                                        threshold=sp_cfg.threshold,
                                        short_utterance=is_short_cmd,
                                        use_calibrated=use_cal_cmd,
                                    )
                                    ok_spk, sim = verify_speaker(
                                        audio,
                                        sample_rate=self.config.voice.sample_rate,
                                        threshold=sp_cfg.threshold,
                                        short_utterance=is_short_cmd,
                                        use_calibrated=use_cal_cmd,
                                    )
                                    if not ok_spk:
                                        logger.info(
                                            "Comando ignorado por Voice ID [%s] (similitud %.3f < %.2f efectivo [base %.2f])",
                                            b_name, sim, cmd_eff, sp_cfg.threshold,
                                        )
                                        if self.config.voice.wake_word.play_chimes and not getattr(self.config.ui, "silent_mode", False):
                                            play_chime("error", output_device=self.config.voice.output_device, volume=chime_vol)
                                        consec_errs = 0
                                        continue
                                    logger.info(
                                        "Comando aceptado por Voice ID [%s] (similitud %.3f >= %.2f efectivo [base %.2f])",
                                        b_name, sim, cmd_eff, sp_cfg.threshold,
                                    )

                                self.state.set_state(AgentState.THINKING, "Transcribiendo voz...")
                                tracker.mark_stt_start()
                                command_text = self.stt.transcribe_pcm(audio, sample_rate=self.config.voice.sample_rate)
                                tracker.mark_stt_end()
                            else:
                                tracker.mark_speech_end()
                                if self.config.voice.wake_word.play_chimes and not getattr(self.config.ui, "silent_mode", False):
                                    play_chime("done", output_device=self.config.voice.output_device, volume=chime_vol)

                        if not command_text or len(command_text.strip()) < 2 or self.state.is_paused:
                            if not self.state.is_paused:
                                logger.info("Transcripción vacía tras activación.")
                            consec_errs = 0
                            continue
                        if self.echo_filter.is_own_echo(command_text):
                            logger.info("Ignorado eco de la propia voz del asistente: '%s'", command_text)
                            consec_errs = 0
                            continue

                        logger.info("Usuario dijo: %s", command_text)
                        self._emit_voice_transcript("user", command_text)
                        stream_speaker = None
                        barge_in = None
                        # Streaming frase-a-frase solo en motores de baja latencia (piper/kokoro/sapi);
                        # en RVC sobre CPU cada frase tarda 4–8s y acumula cola/colisiones con el pulso de pensamiento.
                        rvc_is_fast_gpu = False
                        if self.tts is not None and self.tts.config.engine == "rvc":
                            try:
                                import torch  # type: ignore

                                rvc_is_fast_gpu = bool(torch.cuda.is_available())
                            except Exception:
                                rvc_is_fast_gpu = False
                        can_stream_tts = (
                            not getattr(self.config.ui, "silent_mode", False)
                            and self.tts is not None
                            and (self.tts.config.engine in ("piper", "kokoro", "sapi") or rvc_is_fast_gpu)
                        )
                        if can_stream_tts:
                            from jarvis.voice.tts import StreamingSentenceSpeaker

                            def _on_stream_start() -> None:
                                self._heartbeat.stop()
                                tracker.mark_tts_start()
                                self.state.set_state(AgentState.SPEAKING, "Respondiendo...")

                            stream_speaker = StreamingSentenceSpeaker(
                                self.tts,
                                on_spoken_chunk=lambda ch: (tracker.mark_llm_first_tts(), self.echo_filter.remember_said(ch)),
                                on_speaking_start=_on_stream_start,
                                is_cancelled=lambda: (
                                    self.agent.cancel_event.is_set()
                                    or self.state.is_paused
                                    or self.state.should_stop
                                ),
                            )
                        self._active_stream_speaker = stream_speaker

                        def _barge_in_abort() -> None:
                            logger.info("⚡ Interrupción por voz (Barge-in) detectada: silenciando respuesta.")
                            if stream_speaker is not None:
                                stream_speaker.abort()
                            if self.tts is not None:
                                self.tts.stop()
                            self.agent.cancel()

                        if (
                            getattr(self.config.voice.wake_word, "barge_in_enabled", True)
                            and not getattr(self.config.ui, "silent_mode", False)
                            and not self.state.is_paused
                        ):
                            from jarvis.voice.barge_in import VoiceBargeInMonitor

                            barge_in = VoiceBargeInMonitor(
                                sample_rate=self.config.voice.sample_rate,
                                input_device=self.config.voice.input_device,
                                noise_floor=self.wake.current_rms_threshold if self.wake else float(self.config.voice.wake_word.min_rms_threshold),
                                speech_threshold=float(getattr(self.config.voice.wake_word, "barge_in_threshold", 0.72)),
                                min_speech_ms=int(getattr(self.config.voice.wake_word, "barge_in_min_speech_ms", 380)),
                                bleed_ratio=float(getattr(self.config.voice.wake_word, "barge_in_bleed_ratio", 1.65)),
                                on_interrupt=_barge_in_abort,
                            )

                        def _tracked_on_event(kind: str, payload: dict) -> None:
                            if kind == "token" and payload.get("text"):
                                tracker.mark_llm_first_token()
                            elif kind == "tool_call":
                                tracker.llm_rounds += 1
                            if stream_speaker is not None:
                                stream_speaker.on_event(kind, payload)

                        self.tts.on_first_audio_cb = tracker.mark_tts_first_audio
                        try:
                            tracker.mark_llm_start()
                            reply = self.agent.run(command_text, on_event=_tracked_on_event)
                            tracker.mark_llm_end()
                        finally:
                            self.pilot_monitor.end_desktop_run()
                        if self.agent.cancel_event.is_set() or self.state.is_paused or self.state.should_stop:
                            if stream_speaker is not None:
                                stream_speaker.abort()
                            if barge_in is not None:
                                barge_in.stop()
                                if barge_in.triggered and barge_in.captured_audio.size > 0:
                                    pending_barge_in_audio = barge_in.captured_audio
                            self.tts.on_first_audio_cb = None
                            tracker.mark_turn_end(status="cancelled")
                            TURN_LATENCY_STATS.record(tracker)
                            logger.info("%s", tracker.format_log_line())
                            logger.info("Respuesta descartada porque el usuario canceló o pausó la escucha.")
                            consec_errs = 0
                            continue
                        logger.info("%s responde: %s", assistant_name, reply)
                        try:
                            if reply:
                                self._emit_voice_transcript("bot", reply)
                                self.echo_filter.remember_said(reply)
                                self._maybe_reload_live_config()
                                if barge_in is not None and not getattr(self.config.ui, "silent_mode", False):
                                    barge_in.start()
                                already_spoken = (
                                    stream_speaker.finish(reply) if stream_speaker is not None else False
                                )
                                if (
                                    not already_spoken
                                    and not getattr(self.config.ui, "silent_mode", False)
                                    and not self.agent.cancel_event.is_set()
                                    and not self.state.is_paused
                                    and not (barge_in is not None and barge_in.triggered)
                                ):
                                    self._heartbeat.stop()
                                    tracker.mark_tts_start()
                                    self.state.set_state(AgentState.SPEAKING, "Respondiendo...")
                                    self.tts.speak(reply)
                            elif stream_speaker is not None:
                                stream_speaker.abort()
                        finally:
                            self._active_stream_speaker = None
                            self.tts.on_first_audio_cb = None
                            if barge_in is not None:
                                barge_in.stop()

                        interrupted = barge_in is not None and barge_in.triggered
                        tracker.mark_turn_end(status="interrupted" if interrupted else "completed")
                        TURN_LATENCY_STATS.record(tracker)
                        logger.info("%s", tracker.format_log_line())

                        if interrupted and barge_in is not None and barge_in.captured_audio.size > 0:
                            pending_barge_in_audio = barge_in.captured_audio
                            consec_errs = 0
                            continue

                        if self._pending_vram_unload:
                            self._pending_vram_unload = False
                            self.release_all_vram()

                        if (
                            reply
                            and "?" in reply[-90:]
                            and getattr(self.config.voice.wake_word, "continuous_followup", True)
                            and not getattr(self.config.ui, "silent_mode", False)
                            and not self.state.should_stop
                            and not self.state.is_paused
                        ):
                            fw_sec = max(2.5, min(10.0, float(getattr(self.config.voice.wake_word, "followup_window_sec", 5.0))))
                            self.state.set_state(AgentState.RECORDING, "Escuchando tu respuesta (conversación continua)...")
                            time.sleep(0.14)
                            follow_audio = record_command(
                                sample_rate=self.config.voice.sample_rate,
                                input_device=self.config.voice.input_device,
                                rms_threshold=self.wake.current_rms_threshold,
                                silence_duration_sec=min(1.4, self.config.voice.wake_word.silence_duration_sec),
                                max_duration_sec=self.config.voice.wake_word.max_command_sec,
                                initial_wait_sec=fw_sec,
                                stop_event=self.state.stop_event,
                            )
                            if follow_audio.size > 0 and not self.state.is_paused:
                                sp_cfg_fw = getattr(self.config.voice, "speaker_id", None)
                                if sp_cfg_fw and sp_cfg_fw.enabled:
                                    is_short_fw = (follow_audio.size / float(max(1, self.config.voice.sample_rate))) < 2.2
                                    use_cal_fw = bool(getattr(sp_cfg_fw, "auto_threshold", True))
                                    ok_fw, sim_fw = verify_speaker(
                                        follow_audio,
                                        sample_rate=self.config.voice.sample_rate,
                                        threshold=sp_cfg_fw.threshold,
                                        short_utterance=is_short_fw,
                                        use_calibrated=use_cal_fw,
                                    )
                                    if not ok_fw:
                                        b_fw, eff_fw = get_effective_voice_threshold_info(
                                            threshold=sp_cfg_fw.threshold,
                                            short_utterance=is_short_fw,
                                            use_calibrated=use_cal_fw,
                                        )
                                        logger.info("Seguimiento ignorado por Voice ID [%s] (TV/tercero, sim=%.3f < %.2f)", b_fw, sim_fw, eff_fw)
                                        consec_errs = 0
                                        continue
                                follow_txt = self.stt.transcribe_pcm(follow_audio, sample_rate=self.config.voice.sample_rate)
                                if follow_txt and len(follow_txt.strip()) >= 2 and not self.echo_filter.is_own_echo(follow_txt):
                                    logger.info("Seguimiento conversacional escuchado: %s", follow_txt)
                                    self._emit_voice_transcript("user", follow_txt)
                                    try:
                                        follow_reply = self.agent.run(follow_txt)
                                    finally:
                                        self.pilot_monitor.end_desktop_run()
                                    if self.agent.cancel_event.is_set() or self.state.is_paused or self.state.should_stop:
                                        logger.info("Respuesta de seguimiento descartada por cancelación/pausa.")
                                        consec_errs = 0
                                        continue
                                    if follow_reply:
                                        self._emit_voice_transcript("bot", follow_reply)
                                        self.echo_filter.remember_said(follow_reply)
                                        if not getattr(self.config.ui, "silent_mode", False):
                                            self.state.set_state(AgentState.SPEAKING, "Respondiendo...")
                                            self.tts.speak(follow_reply)

                        consec_errs = 0
                    except Exception as turn_exc:
                        consec_errs += 1
                        wait_s = min(8.0, 1.2 * consec_errs)
                        logger.warning(
                            "Auto-recuperación en loop de voz (error #%d): %s — reanudando en %.1f s...",
                            consec_errs,
                            turn_exc,
                            wait_s,
                        )
                        self._recover_audio_subsystem(turn_exc)
                        self.state.set_state(AgentState.LISTENING, "Recuperado tras error de voz...")
                        time.sleep(wait_s)
                        if consec_errs >= 4:
                            logger.warning("Varios errores seguidos de voz; reinicializando pila STT/TTS/WakeWord...")
                            self._init_voice_stack()
                            consec_errs = 0

            except Exception as outer_exc:
                if self.state.should_stop:
                    break
                outer_err_count += 1
                backoff = min(10.0, 2.5 * outer_err_count)
                logger.warning(
                    "Auto-recuperación global del servicio de voz (intento #%d): %s — reintentando en %.1f s...",
                    outer_err_count,
                    outer_exc,
                    backoff,
                )
                self._recover_audio_subsystem(outer_exc)
                self.state.set_state(AgentState.ERROR, f"Recuperando voz (#{outer_err_count})...")
                time.sleep(backoff)

    def _open_browser_for_login(self) -> None:
        threading.Thread(
            target=self.browser.open_for_manual_login,
            args=("https://mail.google.com",),
            daemon=True,
        ).start()

    def _open_control_panel(self) -> None:
        """Abre la ventana del panel de control y chat Studio desde el atajo global."""
        import subprocess
        import sys
        from jarvis.config import PROJECT_ROOT

        try:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            vbs = PROJECT_ROOT / "start_jarvis_chat.vbs"
            if vbs.exists():
                subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(PROJECT_ROOT), **hidden_subprocess_kwargs())
            else:
                exe = sys.executable.replace("python.exe", "pythonw.exe")
                if not exe.lower().endswith("pythonw.exe"):
                    exe = sys.executable
                subprocess.Popen([exe, str(PROJECT_ROOT / "run_jarvis.py"), "--chat"], cwd=str(PROJECT_ROOT), **hidden_subprocess_kwargs())
        except Exception as exc:
            logger.warning("No se pudo abrir el panel de control vía atajo: %s", exc)

    def shutdown(self) -> None:
        self.state.request_stop()
        if hasattr(self, "pilot_monitor") and self.pilot_monitor is not None:
            self.pilot_monitor.stop()
        if hasattr(self, "watchers") and self.watchers is not None:
            self.watchers.stop()
        if hasattr(self, "scheduler") and self.scheduler is not None:
            self.scheduler.stop()
        self.stop_telegram_bridge()
        self.stop_api_server()
        if self.hotkeys is not None:
            self.hotkeys.stop()
        self._heartbeat.stop()
        if self.tts:
            self.tts.stop()
        if self._voice_thread is not None and self._voice_thread.is_alive() and self._voice_thread is not threading.current_thread():
            self._voice_thread.join(timeout=2.5)
        if hasattr(self, "mcp") and self.mcp is not None:
            self.mcp.close()
        self.browser.close()
        if self.tray:
            self.tray.stop()
        # OpenJarvis #1469: esperar a que terminen escrituras pendientes de memoria para no perder hechos del último turno
        if hasattr(self, "memory") and self.memory is not None:
            self.memory.flush(timeout_sec=30.0)

    def run_voice_tray(self, use_tray: bool = True) -> None:
        log_path = setup_logging(self.config, verbose_console=not use_tray)
        self.pilot_monitor.start()
        self.watchers.start()
        self.scheduler.extra_tick = self._check_due_reminders  # type: ignore[attr-defined]
        if getattr(self.config, "scheduler", None) and self.config.scheduler.enabled:
            self.scheduler.start()
        else:
            threading.Thread(target=self._reminders_only_loop, name="JarvisRemindersLoop", daemon=True).start()
        if getattr(self.config, "api_server", None) and self.config.api_server.enabled:
            self.start_api_server()
        if getattr(self.config, "connectors", None) and self.config.connectors.telegram_enabled:
            self.start_telegram_bridge()
        self._voice_thread = threading.Thread(target=self._voice_loop, name="JarvisVoiceLoop", daemon=True)
        self._voice_thread.start()

        # Atajos globales de Windows (el servicio 24/7 los posee en exclusiva y propaga cancelación a Studio vía señal compartida)
        self.hotkeys = GlobalHotkeyManager(
            invoke_combo=self.config.ui.hotkey_invoke,
            cancel_combo=self.config.ui.hotkey_cancel,
            pause_combo=getattr(self.config.ui, "hotkey_pause", "ctrl+alt+p"),
            panel_combo=getattr(self.config.ui, "hotkey_panel", "ctrl+alt+j"),
            on_invoke=lambda: (self.state.resume() if self.state.is_paused else None, self.state.trigger_manual_listen()),
            on_cancel=lambda: (self.cancel_current_operation(), emit_global_cancel_signal()),
            on_pause=self.toggle_pause_listening,
            on_panel=self._open_control_panel,
        )
        self.hotkeys.start()

        if use_tray and self.config.ui.tray_enabled:
            self.tray = JarvisTray(
                state=self.state,
                log_file=log_path,
                on_open_browser=self._open_browser_for_login,
                on_reset_memory=self.agent.reset_memory,
                on_release_vram=self._release_vram_now,
                on_exit=self.shutdown,
                theme=self.config.theme,
                assistant_name=self.config.identity.name,
                on_cancel=self.cancel_current_operation,
                mandala_mode=self.config.ui.mandala_mode,
                config_path=self.config_path,
                on_config_changed=self._maybe_reload_live_config,
            )
            try:
                self.tray.run()
            except KeyboardInterrupt:
                self.shutdown()
        else:
            print("Jarvis escuchando en consola (Ctrl+C para salir)...")
            try:
                while not self.state.should_stop and self._voice_thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                self.shutdown()

    def run_cli(self) -> None:
        setup_logging(self.config, verbose_console=False)
        if not self.llm.ensure_server_running():
            print("ERROR: Ollama no está ejecutándose. Ábrelo e intenta de nuevo.")
            return
        print(f"Jarvis CLI listo (modelo local: {self.config.llm.model}, contexto: {self.config.llm.num_ctx}).")
        print("Escribe tu instrucción en español (o 'salir' para terminar, 'reset' para limpiar memoria).\n")
        try:
            while True:
                user_text = input("Tú > ").strip()
                if not user_text:
                    continue
                if user_text.lower() in ("salir", "exit", "quit"):
                    break
                if user_text.lower() == "reset":
                    self.agent.reset_memory()
                    print("Jarvis > Memoria reiniciada.\n")
                    continue
                reply = self.agent.run(user_text)
                print(f"Jarvis > {reply}\n")
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self.shutdown()

    def run_chat_gui(self, config_path: str | Path | None = None) -> None:
        setup_logging(self.config, verbose_console=False)
        from jarvis.ui.chat_window import JarvisChatWindow

        win = JarvisChatWindow(app=self, config_path=config_path)
        win.run()

    def run_unified_gui(self, config_path: str | Path | None = None) -> None:
        """Ejecuta Voz 24/7 + Bandeja con aro de colores + Panel Studio en UN SOLO proceso Python (ahorra ~700-1,000 MB RAM)."""
        log_path = setup_logging(self.config, verbose_console=False)
        from jarvis.ui.chat_window import JarvisChatWindow

        win = JarvisChatWindow(app=self, config_path=config_path, unified_mode=True)

        self.pilot_monitor.start()
        self.watchers.start()
        self.scheduler.extra_tick = self._check_due_reminders  # type: ignore[attr-defined]
        if getattr(self.config, "scheduler", None) and self.config.scheduler.enabled:
            self.scheduler.start()
        else:
            threading.Thread(target=self._reminders_only_loop, name="JarvisRemindersLoop", daemon=True).start()
        if getattr(self.config, "api_server", None) and self.config.api_server.enabled:
            self.start_api_server()
        if getattr(self.config, "connectors", None) and self.config.connectors.telegram_enabled:
            self.start_telegram_bridge()

        self._voice_thread = threading.Thread(target=self._voice_loop, name="JarvisVoiceLoop", daemon=True)
        self._voice_thread.start()

        self.hotkeys = GlobalHotkeyManager(
            invoke_combo=self.config.ui.hotkey_invoke,
            cancel_combo=self.config.ui.hotkey_cancel,
            pause_combo=getattr(self.config.ui, "hotkey_pause", "ctrl+alt+p"),
            panel_combo=getattr(self.config.ui, "hotkey_panel", "ctrl+alt+j"),
            on_invoke=lambda: (self.state.resume() if self.state.is_paused else None, self.state.trigger_manual_listen()),
            on_cancel=lambda: (self.cancel_current_operation(), win.request_cancel()),
            on_pause=self.toggle_pause_listening,
            on_panel=win.show_window,
        )
        self.hotkeys.start()

        if self.config.ui.tray_enabled:
            self.tray = JarvisTray(
                state=self.state,
                log_file=log_path,
                on_open_browser=self._open_browser_for_login,
                on_reset_memory=self.agent.reset_memory,
                on_release_vram=self._release_vram_now,
                on_exit=win.force_quit,
                theme=self.config.theme,
                assistant_name=self.config.identity.name,
                on_cancel=lambda: (self.cancel_current_operation(), win.request_cancel()),
                mandala_mode=self.config.ui.mandala_mode,
                on_open_chat=win.show_window,
                config_path=self.config_path,
                on_config_changed=self._maybe_reload_live_config,
            )
            threading.Thread(target=self.tray.run, name="JarvisTrayUnified", daemon=True).start()

        win.run()

    def run_setup_browser(self) -> None:
        setup_logging(self.config, verbose_console=True)
        print("Abriendo Microsoft Edge con el perfil persistente de Jarvis...")
        print("Inicia sesión en tu correo (Gmail/Outlook) y tus tiendas (Amazon, Mercado Libre, etc.).")
        print("Cuando termines, cierra la ventana de Edge o pulsa Ctrl+C aquí.\n")
        self.browser.open_for_manual_login("https://mail.google.com")
        try:
            input("Pulsa ENTER aquí cuando hayas terminado de iniciar sesión para guardar el perfil y cerrar Edge...")
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self.browser.close()
