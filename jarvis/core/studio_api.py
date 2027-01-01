"""Rutas HTTP + SSE loopback (127.0.0.1) para la interfaz gráfica 100% nativa en Rust (eframe/egui).

Reutiliza 100% los motores Python existentes (Ollama, Whisper, Kokoro, Piper, RVC v2, FAISS,
Skills, MCP, RAG, Rutinas, Doctor, Updater) sin mover ni reescribir ninguna lógica de IA/voz.
Seguridad: estrictamente loopback (127.0.0.1 / ::1), 0% telemetría externa y CORS solo local.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from jarvis.config import PROJECT_ROOT, save_config
from jarvis.core.attachments import IMAGE_EXTS, VIDEO_EXTS
from jarvis.core.benchmark import mine_routine_suggestions, run_local_benchmark
from jarvis.core.command_history import clear_command_history, load_command_history
from jarvis.core.doctor import run_doctor
from jarvis.core.engine import detect_hardware_profile
from jarvis.core.model_catalog import ALL_PROVIDERS, MODEL_CATALOG, TIER_LABELS, recommend_for_vram
from jarvis.core.phone_link import (
    create_or_rotate_phone_key,
    detect_lan_ips,
    get_phone_pairing_key,
    unpair_all_phones,
)
from jarvis.core.recipes import AgentRecipe, load_recipes, save_recipes
from jarvis.core.redact import redact_secrets
from jarvis.core.routines import VoiceRoutine, load_routines, save_routines
from jarvis.core.scheduler import ScheduledTask, load_schedules, save_schedules
from jarvis.core.telemetry import clear_traces, get_telemetry_summary
from jarvis.core.updater import (
    apply_update,
    check_for_updates,
    get_local_version_label,
    restart_updated_application,
)
from jarvis.ui.audio_reactive import AUDIO_BUS
from jarvis.ui.autostart import is_autostart_enabled, set_autostart
from jarvis.ui.help_center import QA_CATALOG, QA_CATEGORIES
from jarvis.ui.hotkeys import CANCEL_SIGNAL_FILE
from jarvis.ui.logo_theme import ensure_themed_icon_file, recolor_logo_image
from jarvis.ui.neural_mandala import MANDALA_MODES
from jarvis.voice.audio import list_audio_devices, record_command
from jarvis.voice.character_voices import (
    CHARACTER_PRESETS,
    enroll_custom_kokoro_voice,
    is_kokoro_tuner_installed,
    list_all_kokoro_voice_options,
)
from jarvis.voice.rvc_engine import (
    CHARACTER_RVC_PROFILES,
    import_rvc_voice_package,
    is_character_rvc_ready,
    list_installed_rvc_voices,
)
from jarvis.voice.speaker_verify import clear_owner_voiceprint, enroll_owner_voiceprint, load_owner_voiceprint
from jarvis.voice.tts import is_xtts_installed, list_cloned_voices
from jarvis.voice.tts_installer import (
    EDGE_SPANISH_VOICES,
    RVC_RELEASE_MANIFEST,
    VOICE_CATALOG,
    install_voice_item,
    is_item_installed,
    is_rvc_asset_up_to_date,
    list_installed_piper_voices,
    list_sapi_voices,
    load_local_rvc_manifest,
    prune_obsolete_rvc_files,
    uninstall_voice_item,
)

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)

# Theme presets espejo 1:1 de jarvis/ui/chat_window.py
THEME_PRESETS: dict[str, dict[str, str]] = {
    "Ámbar Mandala": {
        "accent": "#f59e0b", "bg_main": "#090b10", "bg_surface": "#0e1118", "bg_card": "#141822",
        "state_listening": "#22c55e", "state_recording": "#0ea5e9", "state_thinking": "#a855f7",
        "state_executing": "#f59e0b", "state_speaking": "#14b8a6", "state_confirming": "#eab308",
        "state_paused": "#71717a", "state_error": "#ef4444",
    },
    "Antigravity Cian": {
        "accent": "#38bdf8", "bg_main": "#070b12", "bg_surface": "#0d131f", "bg_card": "#131b2b",
        "state_listening": "#22c55e", "state_recording": "#38bdf8", "state_thinking": "#818cf8",
        "state_executing": "#f59e0b", "state_speaking": "#2dd4bf", "state_confirming": "#facc15",
        "state_paused": "#64748b", "state_error": "#f43f5e",
    },
    "Esmeralda Matrix": {
        "accent": "#10b981", "bg_main": "#060c0a", "bg_surface": "#0b1411", "bg_card": "#111f1a",
        "state_listening": "#10b981", "state_recording": "#34d399", "state_thinking": "#a78bfa",
        "state_executing": "#f59e0b", "state_speaking": "#2dd4bf", "state_confirming": "#eab308",
        "state_paused": "#6b7280", "state_error": "#ef4444",
    },
    "Púrpura Neón": {
        "accent": "#a855f7", "bg_main": "#0a0812", "bg_surface": "#110d1c", "bg_card": "#191329",
        "state_listening": "#22c55e", "state_recording": "#38bdf8", "state_thinking": "#c084fc",
        "state_executing": "#f59e0b", "state_speaking": "#2dd4bf", "state_confirming": "#facc15",
        "state_paused": "#71717a", "state_error": "#f43f5e",
    },
    "Carmesí Ultron": {
        "accent": "#ef4444", "bg_main": "#0f080a", "bg_surface": "#180d10", "bg_card": "#231317",
        "state_listening": "#22c55e", "state_recording": "#f97316", "state_thinking": "#c084fc",
        "state_executing": "#ef4444", "state_speaking": "#38bdf8", "state_confirming": "#eab308",
        "state_paused": "#71717a", "state_error": "#dc2626",
    },
    "Obsidiana Plata": {
        "accent": "#cbd5e1", "bg_main": "#090a0d", "bg_surface": "#101218", "bg_card": "#171b24",
        "state_listening": "#22c55e", "state_recording": "#38bdf8", "state_thinking": "#a78bfa",
        "state_executing": "#f59e0b", "state_speaking": "#2dd4bf", "state_confirming": "#eab308",
        "state_paused": "#71717a", "state_error": "#ef4444",
    },
}


class StudioEventHub:
    """Broadcast thread-safe de eventos JSON hacia clientes SSE de la UI Tauri."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: list[queue.Queue[str]] = []

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=256)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        msg = f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        with self._lock:
            dead: list[queue.Queue[str]] = []
            for q in self._clients:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(msg)
                    except Exception:
                        dead.append(q)
            for q in dead:
                if q in self._clients:
                    self._clients.remove(q)

    def has_clients(self) -> bool:
        with self._lock:
            return len(self._clients) > 0


class StudioController:
    """Controlador compartido entre el API Server local y la ventana Tauri v2."""

    def __init__(self, app: "JarvisApplication", config_path: Optional[str | Path] = None) -> None:
        self.app = app
        self.config_path = Path(config_path) if config_path else PROJECT_ROOT / "config.yaml"
        self.hub = StudioEventHub()
        self._busy = False
        self._cancel_ev = threading.Event()
        self._tts = None
        self._stt = None
        self._audio_thread: Optional[threading.Thread] = None
        self._audio_stop = threading.Event()
        self._last_state_key = ""
        self._chat_history: list[dict[str, Any]] = []
        self._pull_cancel_ev: Optional[threading.Event] = None
        self._pull_active_tag: str = ""
        self._start_state_audio_pump()

    def _start_state_audio_pump(self) -> None:
        if self._audio_thread is not None and self._audio_thread.is_alive():
            return
        self._audio_stop.clear()

        def _pump() -> None:
            last_vram = 0.0
            last_audio_idle = True
            while not self._audio_stop.is_set():
                if not self.hub.has_clients():
                    time.sleep(0.20)
                    continue
                # Estado del agente
                st_obj = getattr(self.app, "state", None)
                st_name = st_obj.state.name.lower() if st_obj is not None else "listening"
                st_detail = getattr(st_obj, "detail", "") if st_obj is not None else ""
                key = f"{st_name}|{st_detail}"
                if key != self._last_state_key:
                    self._last_state_key = key
                    self.hub.publish("state", {"state": st_name, "detail": st_detail})

                # Bus reactivo de audio (30 Hz cuando activo, silencio cuando idle)
                try:
                    rms, bands, src = AUDIO_BUS.sample_now()
                    is_active = rms > 0.015 or src != "idle"
                    if is_active or not last_audio_idle:
                        self.hub.publish(
                            "audio",
                            {
                                "rms": round(float(rms), 4),
                                "source": str(src),
                                "bands": [round(float(x), 3) for x in bands[:24]],
                            },
                        )
                        last_audio_idle = not is_active
                except Exception:
                    pass

                # Estado ligero de VRAM/Ollama cada 4s
                now = time.monotonic()
                if now - last_vram > 4.0:
                    last_vram = now
                    try:
                        running = self.app.llm.get_running_models()
                        self.hub.publish(
                            "vram",
                            {
                                "running": running,
                                "vram_mb": self._query_vram_mb(),
                            },
                        )
                    except Exception:
                        pass

                time.sleep(0.05 if not last_audio_idle else 0.16)

        self._audio_thread = threading.Thread(target=_pump, name="StudioSSEPump", daemon=True)
        self._audio_thread.start()

    def stop(self) -> None:
        self._audio_stop.set()

    def log_console(self, text: str, level: str = "info") -> None:
        self.hub.publish("console", {"text": redact_secrets(str(text)), "level": level, "ts": time.strftime("%H:%M:%S")})

    def _query_vram_mb(self) -> Optional[dict[str, int]]:
        import shutil

        if not getattr(self, "_nvidia_smi_checked", False):
            self._nvidia_smi_checked = True
            self._nvidia_smi_path = shutil.which("nvidia-smi")
        if not getattr(self, "_nvidia_smi_path", None):
            return None
        try:
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            r = subprocess.run(
                [self._nvidia_smi_path, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2.0, **hidden_subprocess_kwargs(),
            )
            if r.returncode == 0 and r.stdout.strip():
                used, total = [int(x.strip()) for x in r.stdout.strip().splitlines()[0].split(",")[:2]]
                return {"used_mb": used, "total_mb": total}
        except Exception:
            pass
        return None

    def _ensure_tts(self):
        if getattr(self.app, "tts", None) is not None:
            self.app.tts.config = self.app.config.voice.tts
            self.app.tts.output_device = self.app.config.voice.output_device
            return self.app.tts
        if self._tts is None:
            from jarvis.voice.tts import LocalTTS

            cfg = self.app.config
            self._tts = LocalTTS(
                cfg.voice.tts,
                model_path=cfg.resolve_path(cfg.voice.tts.voice_model),
                config_path=cfg.resolve_path(cfg.voice.tts.voice_config),
                output_device=cfg.voice.output_device,
                kokoro_model_path=cfg.resolve_path(cfg.voice.tts.kokoro_model),
                kokoro_voices_path=cfg.resolve_path(cfg.voice.tts.kokoro_voices),
            )
            self._tts.load()
        else:
            self._tts.config = self.app.config.voice.tts
            self._tts.output_device = self.app.config.voice.output_device
        return self._tts

    def _ensure_stt(self):
        if getattr(self.app, "stt", None) is not None:
            return self.app.stt
        if self._stt is None:
            from jarvis.voice.stt import LocalSTT

            cfg = self.app.config
            self._stt = LocalSTT(
                cfg.voice.stt,
                language=cfg.voice.language,
                download_root=cfg.resolve_path("models/whisper"),
                assistant_name=cfg.identity.name,
            )
            self._stt.load()
        return self._stt

    def _model_caps_dict(self, model_name: Optional[str] = None) -> dict[str, Any]:
        target = model_name or self.app.config.llm.model
        try:
            caps = self.app.llm.get_capabilities(target)
            return {
                "model": target,
                "tools": bool(caps.tools),
                "vision": bool(caps.vision),
                "thinking": bool(caps.thinking),
                "raw": list(getattr(caps, "raw", []) or []),
            }
        except Exception:
            return {"model": target, "tools": True, "vision": True, "thinking": False, "raw": []}

    def _list_skills(self) -> list[dict[str, Any]]:
        try:
            active_set = {str(x).lower() for x in (getattr(self.app.skills, "active_skills", None) or [])}
            all_fn = getattr(self.app.skills, "all_skills", None)
            items = all_fn() if callable(all_fn) else list(getattr(self.app.skills, "_skills", {}).values())
            out = []
            for s in items:
                name = getattr(s, "name", "")
                sid = getattr(s, "skill_id", name)
                p = getattr(s, "skill_md_path", None) or getattr(s, "path", "")
                out.append({
                    "id": sid,
                    "name": name,
                    "description": getattr(s, "description", ""),
                    "path": str(p),
                    "active": (sid.lower() in active_set) or (name.lower() in active_set),
                    "source": getattr(s, "source", "local"),
                })
            return out
        except Exception as exc:
            logger.warning("Error listando skills para Studio API: %s", exc)
            return []

    def _list_gems(self) -> list[dict[str, Any]]:
        gems_dir = PROJECT_ROOT / "data" / "memory" / "gems"
        out: list[dict[str, Any]] = []
        try:
            mem = getattr(self.app, "memory", None)
            if mem is not None and hasattr(mem, "list_gems"):
                res = mem.list_gems()
                items = res.output.get("gems", []) if hasattr(res, "output") and isinstance(res.output, dict) else (res if isinstance(res, list) else [])
                for g in items:
                    if isinstance(g, dict):
                        gid = str(g.get("id") or g.get("name") or "")
                        content = ""
                        if hasattr(mem, "get_gem_content") and gid:
                            try:
                                content = str(mem.get_gem_content(gid) or "")
                            except Exception:
                                content = ""
                        out.append({
                            "id": gid,
                            "name": str(g.get("name") or gid),
                            "description": str(g.get("description") or ""),
                            "instructions": content or str(g.get("instructions") or ""),
                        })
                if out:
                    return out
        except Exception:
            pass
        if gems_dir.exists():
            for fp in sorted(gems_dir.glob("*.md")):
                out.append({"id": fp.stem, "name": fp.stem, "description": "", "instructions": fp.read_text(encoding="utf-8", errors="replace")})
        return out

    def _voice_catalog_payload(self) -> list[dict[str, Any]]:
        lm = load_local_rvc_manifest()
        out = []
        for it in VOICE_CATALOG:
            installed = is_item_installed(it)
            up_to_date = installed
            if installed and it.engine == "rvc" and it.id.startswith("rvc_actor_"):
                up_to_date = all(is_rvc_asset_up_to_date(PROJECT_ROOT / rel, lm) for _, rel in it.files)
            out.append({
                "id": it.id,
                "engine": it.engine,
                "label": it.label,
                "lang": it.lang,
                "size_mb": it.size_mb,
                "offline": it.offline,
                "voice_key": it.voice_key,
                "region": it.region,
                "quality": it.quality,
                "installed": installed,
                "up_to_date": up_to_date,
            })
        return out

    def get_bootstrap(self) -> dict[str, Any]:
        installed_models = []
        try:
            installed_models = self.app.llm.list_models()
        except Exception:
            pass
        running_models = []
        try:
            running_models = self.app.llm.get_running_models()
        except Exception:
            pass
        hw = {}
        try:
            hp = detect_hardware_profile()
            hw = asdict(hp) if hasattr(hp, "__dataclass_fields__") else dict(hp)
        except Exception:
            pass
        audio_devs = {"inputs": [], "outputs": []}
        try:
            audio_devs = list_audio_devices()
        except Exception:
            pass
        mcp_status: dict[str, Any] = {}
        try:
            if hasattr(self.app, "mcp") and self.app.mcp:
                mcp_status = dict(self.app.mcp.get_status() or {})
        except Exception:
            pass

        catalog = [
            {
                "tag": m.tag,
                "name": m.tag,
                "provider": m.provider,
                "size_gb": m.size_gb,
                "size_label": m.size_label,
                "vram_min_gb": m.min_vram_gb,
                "hw_label": m.hw_label,
                "tier": m.tier,
                "tier_label": TIER_LABELS.get(m.tier, m.tier),
                "tools": m.tools,
                "vision": m.vision,
                "thinking": m.reasoning,
                "coding": m.coding,
                "description": m.best_for,
                "recommended_for": m.audience,
            }
            for m in MODEL_CATALOG
        ]

        chars = [
            {
                "key": k,
                "display_name": p.display_name,
                "character_name": p.character_name,
                "actor_credit": p.actor_credit,
                "wake_words": list(p.wake_words),
                "default_speed": p.default_speed,
                "edge_voice": p.edge_voice,
                "piper_model": p.piper_model,
                "theme_accent": p.theme_accent,
                "mandala_mode": p.mandala_mode,
                "sample_quote": p.sample_quote,
                "rvc_ready": is_character_rvc_ready(k),
            }
            for k, p in CHARACTER_PRESETS.items()
        ]

        help_qa = [
            {
                "category": q.category,
                "question": q.question,
                "answer": q.answer,
                "action_key": q.action_key,
                "action_label": q.action_label,
            }
            for q in QA_CATALOG
        ]

        st_obj = getattr(self.app, "state", None)
        return {
            "version": get_local_version_label(),
            "project_root": str(PROJECT_ROOT),
            "config": self.app.config.model_dump(mode="python"),
            "state": {
                "state": st_obj.state.name.lower() if st_obj is not None else "listening",
                "detail": getattr(st_obj, "detail", "") if st_obj is not None else "",
            },
            "capabilities": self._model_caps_dict(),
            "installed_models": installed_models,
            "running_models": running_models,
            "vram": self._query_vram_mb(),
            "hardware": hw,
            "model_catalog": catalog,
            "providers": list(ALL_PROVIDERS),
            "tier_labels": dict(TIER_LABELS),
            "mandala_modes": dict(MANDALA_MODES),
            "theme_presets": THEME_PRESETS,
            "characters": chars,
            "voice_catalog": self._voice_catalog_payload(),
            "voices": {
                "rvc": [str(v) for v in list_installed_rvc_voices()],
                "kokoro": list_all_kokoro_voice_options(),
                "piper": [str(p) for p in list_installed_piper_voices()],
                "edge": list(EDGE_SPANISH_VOICES),
                "sapi": list(list_sapi_voices()),
                "cloned": [str(c) for c in list_cloned_voices()],
                "xtts_installed": is_xtts_installed(),
                "kokoro_tuner_installed": is_kokoro_tuner_installed(),
            },
            "audio_devices": audio_devs,
            "voiceprint_ready": load_owner_voiceprint() is not None,
            "voice_id_info": __import__("jarvis.voice.speaker_verify", fromlist=["get_voiceprint_info"]).get_voiceprint_info(),
            "wake_templates_info": __import__("jarvis.voice.wake_templates", fromlist=["get_wake_templates_info"]).get_wake_templates_info(),
            "skills": self._list_skills(),
            "skills_count": self.app.skills.count() if hasattr(self.app, "skills") else 0,
            "tools": self.app.registry.list_names() if hasattr(self.app, "registry") else [],
            "mcp_servers": mcp_status,
            "gems": self._list_gems(),
            "autostart": is_autostart_enabled(),
            "telemetry": get_telemetry_summary(),
            "turn_latency": __import__("jarvis.voice.turn_latency", fromlist=["TURN_LATENCY_STATS"]).TURN_LATENCY_STATS.summary(),
            "help_categories": list(QA_CATEGORIES),
            "help_qa": help_qa,
            "chat_history": self._chat_history[-100:],
            "api_server_running": bool(getattr(self.app, "api_server", None) and self.app.api_server.is_running),
            "external_telemetry_enabled": False,
        }

    def render_logo_png(self) -> bytes:
        import io
        from PIL import Image

        mode = str(getattr(self.app.config.ui, "mandala_mode", "jarvis_ultron") or "jarvis_ultron")
        accent = str(getattr(self.app.config.theme, "accent", "#f59e0b") or "#f59e0b")
        img = recolor_logo_image(size=64, accent_hex=accent, mode=mode)
        if img is None:
            img = Image.new("RGBA", (64, 64), (15, 20, 30, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def save_clipboard_image(self, data_url: str, filename: str = "clipboard.png") -> str:
        raw_b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
        data = base64.b64decode(raw_b64)
        ext = Path(filename).suffix or ".png"
        tmp_dir = Path(tempfile.gettempdir()) / "jarvis_studio_uploads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        out = tmp_dir / f"{uuid.uuid4().hex[:10]}{ext}"
        out.write_bytes(data)
        return str(out)

    def send_chat(self, text: str, attachments: Optional[list[str]] = None) -> dict[str, Any]:
        if self._busy:
            return {"ok": False, "error": "Ya hay una tarea en curso. Pulsa Cancelar primero."}
        clean = (text or "").strip()
        atts = [a for a in (attachments or []) if a and Path(a).exists()]
        if not clean and not atts:
            return {"ok": False, "error": "Mensaje vacío."}

        self._cancel_ev.clear()
        self._busy = True
        msg_id = uuid.uuid4().hex[:10]
        user_entry = {
            "id": msg_id,
            "role": "user",
            "text": clean,
            "attachments": [Path(a).name for a in atts],
            "ts": time.strftime("%H:%M"),
        }
        self._chat_history.append(user_entry)
        self.hub.publish("chat", {"type": "user", "message": user_entry})

        def _worker() -> None:
            reply_id = uuid.uuid4().hex[:10]
            self.hub.publish("chat", {"type": "assistant_start", "id": reply_id, "ts": time.strftime("%H:%M")})
            self.hub.publish("state", {"state": "thinking", "detail": "Procesando..."})
            chunks: list[str] = []

            def _on_evt(kind: str, payload: dict[str, Any]) -> None:
                if self._cancel_ev.is_set():
                    return
                if kind == "token" and payload.get("text"):
                    chunks.append(payload["text"])
                    self.hub.publish("chat", {"type": "token", "id": reply_id, "text": payload["text"]})
                elif kind == "thinking" and payload.get("text"):
                    self.log_console(payload["text"], "think")
                elif kind == "tool_call":
                    args_val = payload.get("arguments", payload.get("args", ""))
                    self.log_console(f"🛠 {payload.get('name', 'tool')}({args_val})", "tool")
                    self.hub.publish("state", {"state": "executing", "detail": str(payload.get("name", ""))})
                elif kind == "tool_result":
                    prev_val = payload.get("preview", payload.get("result", ""))
                    icon = "✓" if payload.get("ok", True) else "✗"
                    self.log_console(f"{icon} {payload.get('name', 'tool')}: {str(prev_val)[:240]}", "ok" if payload.get("ok", True) else "warn")

            try:
                reply = self.app.agent.run(clean, attachments=atts or None, on_event=_on_evt)
            except TypeError:
                reply = self.app.agent.run(clean, on_event=_on_evt)
            except Exception as exc:
                reply = f"Error ejecutando el agente: {redact_secrets(str(exc))}"
                self.log_console(reply, "err")
            finally:
                self._busy = False
                self.hub.publish("state", {"state": "listening", "detail": "Listo"})

            final_text = reply or "".join(chunks)
            entry = {"id": reply_id, "role": "assistant", "text": final_text, "ts": time.strftime("%H:%M")}
            self._chat_history.append(entry)
            self.hub.publish("chat", {"type": "assistant_end", "message": entry})

            if (
                not self._cancel_ev.is_set()
                and final_text
                and getattr(self.app.config.ui, "chat_speak_replies", False)
                and not getattr(self.app.config.ui, "silent_mode", False)
            ):
                try:
                    self.hub.publish("state", {"state": "speaking", "detail": "Hablando..."})
                    self._ensure_tts().speak(final_text)
                except Exception as exc:
                    self.log_console(f"Aviso TTS: {exc}", "warn")
                finally:
                    self.hub.publish("state", {"state": "listening", "detail": "Listo"})

        threading.Thread(target=_worker, name="StudioAgentRun", daemon=True).start()
        return {"ok": True, "id": msg_id}

    def cancel_active(self) -> dict[str, Any]:
        self._cancel_ev.set()
        try:
            CANCEL_SIGNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
            CANCEL_SIGNAL_FILE.write_text(str(time.time()), encoding="utf-8")
        except Exception:
            pass
        for tts_obj in (getattr(self.app, "tts", None), self._tts):
            if tts_obj is not None:
                try:
                    tts_obj.stop()
                except Exception:
                    pass
        try:
            if hasattr(self.app, "agent") and hasattr(self.app.agent, "cancel"):
                self.app.agent.cancel()
        except Exception:
            pass
        self._busy = False
        self.log_console("⏹ Operación cancelada por el usuario.", "warn")
        self.hub.publish("state", {"state": "listening", "detail": "Cancelado"})
        return {"ok": True}

    @staticmethod
    def _merge_pydantic_dict(target: Any, updates: dict[str, Any]) -> None:
        from pydantic import BaseModel

        for k, v in updates.items():
            if not hasattr(target, k):
                continue
            cur = getattr(target, k)
            if isinstance(cur, BaseModel) and isinstance(v, dict):
                StudioController._merge_pydantic_dict(cur, v)
            else:
                try:
                    setattr(target, k, v)
                except Exception:
                    pass

    def update_config_section(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = self.app.config
        for section, vals in payload.items():
            if not isinstance(vals, dict):
                continue
            target = getattr(cfg, section, None)
            if target is None:
                continue
            self._merge_pydantic_dict(target, vals)
        save_config(cfg, self.config_path)
        if "llm" in payload and hasattr(self.app, "llm"):
            try:
                self.app.llm.config = cfg.llm
                self.app.llm.reload_client()
            except Exception:
                pass
        if "theme" in payload or ("ui" in payload and "mandala_mode" in payload["ui"]):
            try:
                ensure_themed_icon_file(cfg.theme.accent, mode=cfg.ui.mandala_mode)
            except Exception:
                pass
        if "voice" in payload or "identity" in payload:
            tts_obj = getattr(self.app, "tts", None) or self._tts
            if tts_obj is not None:
                tts_obj.config = cfg.voice.tts
                tts_obj.output_device = cfg.voice.output_device
                if hasattr(tts_obj, "reset_engine"):
                    tts_obj.reset_engine()
            if getattr(self.app, "wake", None) is not None:
                self.app.wake.voice_config = cfg.voice
                self.app.wake.cfg = cfg.voice.wake_word
            if getattr(self.app, "stt", None) is not None:
                self.app.stt.config = cfg.voice.stt
                self.app.stt.assistant_name = cfg.identity.name
        self.hub.publish("config_updated", {"config": cfg.model_dump(mode="python")})
        self.log_console("Configuración guardada en config.yaml.", "ok")
        return {"ok": True, "config": cfg.model_dump(mode="python"), "capabilities": self._model_caps_dict()}

    def run_action(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "warmup_vram":
            def _w() -> None:
                self.log_console(f"Precalentando {self.app.config.llm.model} en VRAM...", "info")
                ok = self.app.llm.warmup()
                self.log_console("VRAM precalentada ✓" if ok else "No se pudo precalentar VRAM.", "ok" if ok else "warn")
            threading.Thread(target=_w, daemon=True).start()
            return {"ok": True}

        if action == "release_vram":
            def _w() -> None:
                self.log_console("Liberando VRAM (Modo Juego)...", "info")
                if hasattr(self.app, "release_all_vram"):
                    self.app.release_all_vram()
                    ok = True
                elif hasattr(self.app.llm, "unload_all_models"):
                    ok = self.app.llm.unload_all_models() > 0
                elif hasattr(self.app.llm, "unload_vram"):
                    ok = bool(self.app.llm.unload_vram())
                else:
                    ok = False
                self.log_console("VRAM liberada (0 MB) ✓" if ok else "Intento de liberación completado.", "ok")
                self.hub.publish("vram", {"running": [], "vram_mb": self._query_vram_mb()})
            threading.Thread(target=_w, daemon=True).start()
            return {"ok": True}

        if action == "pause_toggle":
            if hasattr(self.app, "toggle_pause_listening"):
                self.app.toggle_pause_listening()
            return {"ok": True, "paused": bool(self.app.state.is_paused)}

        if action == "test_ollama":
            try:
                ok = bool(self.app.llm.list_models() is not None)
                return {"ok": ok, "models": self.app.llm.list_models()}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        if action == "refresh_models":
            return {"ok": True, "models": self.app.llm.list_models(), "capabilities": self._model_caps_dict()}

        if action == "test_voice":
            phrase = str(params.get("text") or f"Hola, soy {self.app.config.identity.name}. Todos los sistemas están listos.")
            def _speak() -> None:
                try:
                    self.hub.publish("state", {"state": "speaking", "detail": "Probando voz..."})
                    self._ensure_tts().speak(phrase)
                except Exception as exc:
                    self.log_console(f"Error probando voz: {exc}", "err")
                finally:
                    self.hub.publish("state", {"state": "listening", "detail": "Listo"})
            threading.Thread(target=_speak, daemon=True).start()
            return {"ok": True}

        if action == "stop_tts":
            for tts_obj in (getattr(self.app, "tts", None), self._tts):
                if tts_obj is not None:
                    try:
                        tts_obj.stop()
                    except Exception:
                        pass
            return {"ok": True}

        if action == "install_voice":
            vid = str(params.get("id") or "")
            item = next((x for x in VOICE_CATALOG if x.id == vid), None)
            if item is None:
                return {"ok": False, "error": f"Voz no encontrada: {vid}"}
            if not hasattr(self, "_voice_install_lock"):
                self._voice_install_lock = threading.Lock()
            def _inst() -> None:
                with self._voice_install_lock:
                    self.log_console(f"Instalando/actualizando {item.label}...", "info")
                    ok = install_voice_item(
                        item,
                        progress_cb=lambda m, p: self.hub.publish("voice_progress", {"id": vid, "msg": m, "pct": p}),
                    )
                    self.hub.publish("voice_progress", {"id": vid, "msg": "Listo" if ok else "Error", "pct": 100 if ok else 0, "done": True, "ok": ok})
                    self.hub.publish("voices_changed", {"voice_catalog": self._voice_catalog_payload()})
            threading.Thread(target=_inst, name=f"StudioVoiceInst-{vid}", daemon=True).start()
            return {"ok": True}

        if action == "uninstall_voice":
            vid = str(params.get("id") or "")
            item = next((x for x in VOICE_CATALOG if x.id == vid), None)
            if item is None:
                return {"ok": False, "error": f"Voz no encontrada: {vid}"}
            ok, mb = uninstall_voice_item(item)
            return {"ok": ok, "freed_mb": mb, "voice_catalog": self._voice_catalog_payload()}

        if action == "prune_models":
            removed = prune_obsolete_rvc_files()
            return {"ok": True, "removed": [p.name for p in removed]}

        if action == "dictate":
            def _dict() -> None:
                try:
                    v = self.app.config.voice
                    self.hub.publish("state", {"state": "recording", "detail": "Escuchando dictado..."})
                    audio = record_command(
                        sample_rate=v.sample_rate,
                        input_device=v.input_device,
                        rms_threshold=float(v.wake_word.min_rms_threshold),
                        silence_duration_sec=v.wake_word.silence_duration_sec,
                        max_duration_sec=v.wake_word.max_command_sec,
                        initial_wait_sec=8.0,
                        stop_event=self._cancel_ev,
                    )
                    self.hub.publish("state", {"state": "thinking", "detail": "Transcribiendo..."})
                    txt = (
                        self._ensure_stt().transcribe_pcm(audio, sample_rate=v.sample_rate)
                        if audio is not None and len(audio) > 0
                        else ""
                    )
                    self.hub.publish("dictation", {"text": (txt or "").strip()})
                except Exception as exc:
                    self.log_console(f"Error en dictado: {exc}", "err")
                    self.hub.publish("dictation", {"text": "", "error": str(exc)})
                finally:
                    self.hub.publish("state", {"state": "listening", "detail": "Listo"})
            threading.Thread(target=_dict, name="StudioDictate", daemon=True).start()
            return {"ok": True}

        if action == "check_updates":
            info = check_for_updates()
            return {"ok": info.ok, "info": asdict(info)}

        if action == "apply_update":
            def _upd() -> None:
                ok, msg = apply_update(progress_cb=lambda m, p: self.hub.publish("update_progress", {"msg": m, "pct": p}))
                self.hub.publish("update_progress", {"msg": msg, "pct": 100 if ok else 0, "done": True, "ok": ok})
            threading.Thread(target=_upd, daemon=True).start()
            return {"ok": True}

        if action == "switch_to_tkinter":
            self.app.config.ui.engine = "tkinter"
            save_config(self.app.config, self.config_path)
            restart_updated_application(wait_pid=os.getpid())
            return {"ok": True, "engine": "tkinter"}

        if action == "restart_app":
            restart_updated_application(wait_pid=os.getpid())
            return {"ok": True}

        if action == "toggle_autostart":
            en = bool(params.get("enabled", False))
            set_autostart(en)
            return {"ok": True, "enabled": is_autostart_enabled()}

        if action == "run_doctor":
            rep = run_doctor(self.app.config)
            return {"ok": True, "report": rep.format_text()}

        if action == "toggle_skill":
            name = str(params.get("name") or "").strip()
            if name:
                active_set = {str(x).lower() for x in (getattr(self.app.skills, "active_skills", None) or [])}
                if name.lower() in active_set and hasattr(self.app.skills, "deactivate_skill"):
                    self.app.skills.deactivate_skill(name)
                elif hasattr(self.app.skills, "activate_skill"):
                    self.app.skills.activate_skill(name)
            return {"ok": True, "skills": self._list_skills()}

        if action == "view_skill":
            from jarvis.core.redact import is_sensitive_file

            raw_p = str(params.get("path") or "").strip()
            if not raw_p:
                return {"ok": False, "error": "Ruta vacía."}
            path = Path(raw_p).expanduser().resolve()
            allowed_roots = [
                (PROJECT_ROOT / "data" / "skills").resolve(),
                *(Path(r).expanduser().resolve() for r in (getattr(self.app.config.skills, "roots", None) or [])),
            ]
            allowed = any(
                path == root or path.is_relative_to(root)
                for root in allowed_roots
            )
            if not allowed or is_sensitive_file(path) or path.name.lower() != "skill.md":
                return {"ok": False, "error": "Acceso denegado: solo se permiten archivos SKILL.md dentro de las raíces configuradas."}
            if path.exists() and path.is_file():
                return {"ok": True, "content": path.read_text(encoding="utf-8", errors="replace")}
            return {"ok": False, "error": "SKILL.md no encontrado."}

        if action == "open_folder":
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            rel = str(params.get("rel") or "")
            root_res = PROJECT_ROOT.resolve()
            target = root_res if not rel else (root_res / rel).resolve()
            if target != root_res and not target.is_relative_to(root_res):
                return {"ok": False, "error": "Ruta fuera del directorio del proyecto."}
            if target.exists():
                subprocess.Popen(["explorer.exe", str(target)], **hidden_subprocess_kwargs())
                return {"ok": True}
            return {"ok": False, "error": "Ruta no encontrada."}

        if action == "open_logs":
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            log_file = PROJECT_ROOT / self.app.config.logging.file
            if log_file.exists():
                subprocess.Popen(["notepad.exe", str(log_file)], **hidden_subprocess_kwargs())
                return {"ok": True}
            return {"ok": False, "error": "Archivo de log no encontrado."}

        if action == "clear_traces":
            clear_traces()
            return {"ok": True, "telemetry": get_telemetry_summary()}

        if action == "command_history":
            return {"ok": True, "items": load_command_history()[-100:]}

        if action == "clear_command_history":
            clear_command_history()
            return {"ok": True}

        if action == "clear_chat":
            self._chat_history.clear()
            if hasattr(self.app, "agent") and hasattr(self.app.agent, "reset_memory"):
                try:
                    self.app.agent.reset_memory()
                except Exception:
                    pass
            return {"ok": True}

        if action == "routines_list":
            return {"ok": True, "items": [asdict(r) for r in load_routines()]}

        if action == "recipes_list":
            return {"ok": True, "items": [asdict(r) for r in load_recipes()]}

        if action == "schedules_list":
            return {"ok": True, "items": [asdict(s) for s in load_schedules()]}

        if action == "phone_link_info":
            port = int(self.app.config.api_server.port or 8765)
            return {
                "ok": True,
                "key": get_phone_pairing_key(port=port) or "",
                "ips": detect_lan_ips(),
                "port": port,
            }

        if action == "phone_pair_rotate":
            port = int(self.app.config.api_server.port or 8765)
            key = create_or_rotate_phone_key(port=port)
            return {"ok": True, "key": key, "ips": detect_lan_ips(), "port": port}

        if action == "phone_unpair_all":
            port = int(self.app.config.api_server.port or 8765)
            unpair_all_phones(port=port)
            return {"ok": True}

        if action == "clear_voice_id":
            clear_owner_voiceprint()
            return {"ok": True, "voiceprint_ready": False}

        if action == "activate_character":
            ckey = str(params.get("key") or "char_jarvis")
            sync_id = bool(params.get("sync_id", True))
            p = CHARACTER_PRESETS.get(ckey)
            if p is None:
                return {"ok": False, "error": f"Personaje inválido: {ckey}"}
            use_rvc = is_character_rvc_ready(ckey)
            self.app.config.voice.tts.engine = "rvc" if use_rvc else "kokoro"
            self.app.config.voice.tts.rvc_voice = ckey
            self.app.config.voice.tts.kokoro_voice = ckey
            self.app.config.voice.tts.kokoro_speed = p.default_speed
            self.app.config.voice.tts.edge_voice = p.edge_voice
            self.app.config.voice.tts.rvc_pitch_shift = 0
            if sync_id:
                all_preset_kws = {
                    w.strip().lower()
                    for pr in CHARACTER_PRESETS.values()
                    for w in (pr.wake_words or ())
                }
                cur_kws = [str(k).strip().lower() for k in (self.app.config.voice.wake_word.keywords or []) if str(k).strip()]
                custom_extra = [k for k in cur_kws if k not in all_preset_kws]
                merged_kws = list(dict.fromkeys([w.strip().lower() for w in p.wake_words] + custom_extra))
                self.app.config.identity.name = p.character_name
                self.app.config.voice.wake_word.keywords = merged_kws
                if getattr(self.app, "wake", None) is not None:
                    self.app.wake.voice_config = self.app.config.voice
                    self.app.wake.cfg = self.app.config.voice.wake_word
                if getattr(self.app, "stt", None) is not None:
                    self.app.stt.assistant_name = p.character_name
            save_config(self.app.config, self.config_path)
            tts_obj = getattr(self.app, "tts", None) or self._tts
            if tts_obj is not None:
                tts_obj.config = self.app.config.voice.tts
                if hasattr(tts_obj, "reset_engine"):
                    tts_obj.reset_engine()
            return {"ok": True, "engine": self.app.config.voice.tts.engine, "config": self.app.config.model_dump(mode="python")}

        if action == "recommend_vram":
            vram_gb = float(params.get("vram_gb", 8.0))
            rec_item, rec_msg = recommend_for_vram(vram_gb)
            return {
                "ok": True,
                "tag": rec_item.tag if rec_item is not None else "",
                "tags": [rec_item.tag] if rec_item is not None else [],
                "message": rec_msg,
                "reason": rec_msg,
            }

        if action == "pull_model":
            tag = str(params.get("tag") or "").strip()
            if not tag:
                return {"ok": False, "error": "Tag vacío."}
            if self._pull_active_tag:
                return {"ok": False, "error": f"Ya se está descargando '{self._pull_active_tag}'."}
            cancel_ev = threading.Event()
            self._pull_cancel_ev = cancel_ev
            self._pull_active_tag = tag

            def _pull() -> None:
                self.log_console(f"Descargando modelo Ollama: {tag}...", "info")

                def _cb(msg: str, pct: Optional[int]) -> None:
                    self.hub.publish(
                        "pull_progress",
                        {"tag": tag, "msg": msg, "pct": pct, "done": False, "ok": False, "cancelled": False},
                    )

                try:
                    ok = bool(self.app.llm.pull_model(tag, progress_cb=_cb, cancel_event=cancel_ev))
                    cancelled = cancel_ev.is_set()
                    if cancelled:
                        self.log_console(f"Descarga de {tag} cancelada.", "warn")
                    elif ok:
                        self.log_console(f"Modelo {tag} listo ✓", "ok")
                    else:
                        self.log_console(f"Error descargando {tag}.", "err")
                    self.hub.publish(
                        "pull_progress",
                        {
                            "tag": tag,
                            "msg": "Cancelada" if cancelled else ("Listo" if ok else "Error"),
                            "pct": 100 if (ok and not cancelled) else 0,
                            "done": True,
                            "ok": ok and not cancelled,
                            "cancelled": cancelled,
                        },
                    )
                finally:
                    self._pull_active_tag = ""
                    self._pull_cancel_ev = None
                    self.hub.publish("models_changed", {"models": self.app.llm.list_models()})

            threading.Thread(target=_pull, name=f"StudioPull-{tag}", daemon=True).start()
            return {"ok": True, "tag": tag}

        if action == "cancel_pull_model":
            ev = self._pull_cancel_ev
            tag = self._pull_active_tag
            if ev is not None and tag:
                ev.set()
                return {"ok": True, "cancelled": True, "tag": tag}
            return {"ok": True, "cancelled": False, "tag": ""}

        if action == "download_campplus":
            from jarvis.voice.speaker_verify import download_campplus_model

            def _dl_cp() -> None:
                ok_cp, msg_cp = download_campplus_model(
                    progress_cb=lambda m, p: self.hub.publish("campplus_progress", {"msg": m, "pct": p})
                )
                self.log_console(msg_cp, "ok" if ok_cp else "err")

            threading.Thread(target=_dl_cp, name="StudioCAMPP", daemon=True).start()
            return {"ok": True}

        if action == "delete_model":
            tag = str(params.get("tag") or "").strip()
            if not tag:
                return {"ok": False, "error": "Tag vacío."}
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            proc = subprocess.run(["ollama", "rm", tag], capture_output=True, text=True, **hidden_subprocess_kwargs())
            return {"ok": proc.returncode == 0, "error": proc.stderr, "models": self.app.llm.list_models()}

        return {"ok": False, "error": f"Acción no reconocida: {action}"}
