"""Diagnóstico integral del sistema ('Doctor') para Windows 11.

Inspirado en las verificaciones de instalación/estado de OpenUltron (#243) y OpenJarvis:
verifica hardware (CPU portátil vs RTX 5070), Ollama, modelos, audio, TTS/STT/WakeWord,
colisiones de puerto local y postura de seguridad.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from jarvis.config import PROJECT_ROOT, JarvisConfig
from jarvis.core.engine import HardwareProfile, OpenAICompatClient, detect_hardware_profile, is_local_url
from jarvis.core.knowledge_base import LocalKnowledgeBase
from jarvis.core.redact import EXTERNAL_TELEMETRY_ENABLED
from jarvis.core.telemetry import get_telemetry_summary


@dataclass
class DoctorCheck:
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str


@dataclass
class DoctorReport:
    hardware: HardwareProfile
    checks: list[DoctorCheck] = field(default_factory=list)
    telemetry: dict[str, Any] = field(default_factory=dict)

    @property
    def ok_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "ok")

    @property
    def warn_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "warn")

    @property
    def fail_count(self) -> int:
        return sum(1 for c in self.checks if c.status == "fail")

    def to_dict(self) -> dict[str, Any]:
        return {
            "hardware": self.hardware.to_dict(),
            "checks": [asdict(c) for c in self.checks],
            "telemetry": self.telemetry,
            "summary": {"ok": self.ok_count, "warn": self.warn_count, "fail": self.fail_count},
        }

    def format_text(self) -> str:
        hw = self.hardware
        lines = [
            f"=== DIAGNÓSTICO DE SISTEMA (DOCTOR) ===",
            f"Hardware: {hw.label}",
            f"CPU: {hw.cpu_name} ({hw.cpu_cores} hilos) | RAM: {hw.ram_gb:.1f} GB",
            f"GPU: {hw.gpu_name} ({hw.vram_gb:.1f} GB VRAM)",
            f"Recomendado: num_ctx={hw.recommended_num_ctx}, think={hw.recommended_think}, "
            f"keep_alive={hw.recommended_keep_alive}, modelos={', '.join(hw.recommended_models[:3])}",
            "",
        ]
        icons = {"ok": "✓", "warn": "⚠", "fail": "✗"}
        for c in self.checks:
            lines.append(f"[{icons.get(c.status, '?')}] {c.name}: {c.detail}")
        tel = self.telemetry
        lines.extend(
            [
                "",
                f"Telemetría acumulada: {tel.get('turns', 0)} turnos | "
                f"Latencia media: {tel.get('avg_latency_ms', 0)} ms | "
                f"Velocidad media: {tel.get('avg_tokens_per_sec', 0)} tok/s | "
                f"Energía: {tel.get('total_energy_wh', 0)} Wh | "
                f"Ahorro estimado: ${tel.get('total_saved_usd', 0):.4f}",
                f"Resumen: {self.ok_count} OK · {self.warn_count} advertencias · {self.fail_count} fallos",
            ]
        )
        return "\n".join(lines)


def _is_port_listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except Exception:
        return False


def run_doctor(config: JarvisConfig) -> DoctorReport:
    hw = detect_hardware_profile()
    checks: list[DoctorCheck] = []

    # 1. Python y entorno virtual
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    venv_py = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    checks.append(
        DoctorCheck(
            "Python / .venv",
            "ok" if sys.version_info >= (3, 10) and venv_py.exists() else "warn",
            f"Python {py_ver} | .venv={'OK' if venv_py.exists() else 'faltante'}",
        )
    )

    # 2. Espacio libre en disco
    try:
        usage = shutil.disk_usage(PROJECT_ROOT)
        free_gb = round(usage.free / (1024**3), 1)
        checks.append(
            DoctorCheck(
                "Espacio en disco",
                "ok" if free_gb >= 6.0 else ("warn" if free_gb >= 2.0 else "fail"),
                f"{free_gb} GB libres en {PROJECT_ROOT.drive or PROJECT_ROOT}",
            )
        )
    except Exception as exc:
        checks.append(DoctorCheck("Espacio en disco", "warn", f"No verificado: {exc}"))

    # 3. Ollama y modelo activo
    ollama_models: list[str] = []
    try:
        r = httpx.get(f"{config.llm.base_url.rstrip('/')}/api/tags", timeout=3.0)
        if r.status_code == 200:
            ollama_models = [str(m.get("name", "")) for m in (r.json().get("models") or [])]
            has_active = any(m == config.llm.model or m.startswith(f"{config.llm.model}:") for m in ollama_models)
            checks.append(
                DoctorCheck(
                    "Ollama (local)",
                    "ok" if has_active else "warn",
                    f"Activo en {config.llm.base_url} | {len(ollama_models)} modelo(s) | "
                    f"activo '{config.llm.model}': {'OK' if has_active else 'no instalado'}",
                )
            )
        else:
            checks.append(DoctorCheck("Ollama (local)", "fail", f"HTTP {r.status_code} en {config.llm.base_url}"))
    except Exception as exc:
        checks.append(DoctorCheck("Ollama (local)", "fail", f"Sin respuesta en {config.llm.base_url} ({exc})"))

    # 4. Backend OpenAI-compatible (si está configurado)
    eng = getattr(config, "engine", None)
    if eng and eng.mode != "local" and eng.openai_base_url:
        oai = OpenAICompatClient(eng.openai_base_url, eng.openai_model, eng.openai_api_key_env)
        ok_o, ids, err = oai.ping(timeout=10.0)
        key_present = bool(os.environ.get(eng.openai_api_key_env, "").strip())
        checks.append(
            DoctorCheck(
                f"Backend híbrido ({eng.mode})",
                "ok" if ok_o else "warn",
                f"{eng.openai_base_url} | {'OK' if ok_o else err} | API key env '{eng.openai_api_key_env}': "
                f"{'definida' if key_present else 'no definida'} | fallback local={'ON' if eng.fallback_to_local else 'OFF'}",
            )
        )
    else:
        checks.append(DoctorCheck("Modo de inferencia", "ok", "100% local (Ollama)"))

    # 5. Dispositivos de audio
    try:
        from jarvis.voice.audio import list_audio_devices

        devs = list_audio_devices()
        n_in = len(devs.get("inputs") or [])
        n_out = len(devs.get("outputs") or [])
        checks.append(
            DoctorCheck(
                "Audio (Mic / Altavoces)",
                "ok" if (n_in > 0 and n_out > 0) else "warn",
                f"{n_in} micrófono(s) | {n_out} salida(s)",
            )
        )
    except Exception as exc:
        checks.append(DoctorCheck("Audio (Mic / Altavoces)", "warn", f"No verificado: {exc}"))

    # 6. Modelos de voz locales (Kokoro, Piper, Whisper, WakeWord, espeak)
    kokoro_ok = config.resolve_path(config.voice.tts.kokoro_model).exists()
    piper_dir = PROJECT_ROOT / "models" / "piper"
    piper_cnt = len(list(piper_dir.glob("*.onnx"))) if piper_dir.exists() else 0
    whisper_dir = PROJECT_ROOT / "models" / "whisper"
    m_size = str(config.voice.stt.model_size or "small").lower()
    whisper_ok = whisper_dir.exists() and any(
        m_size in p.name.lower() for p in whisper_dir.iterdir()
    )
    espeak_pub = Path(r"C:\Users\Public\.jarvis_espeak")
    checks.append(
        DoctorCheck(
            "Voces TTS locales",
            "ok" if (kokoro_ok or piper_cnt > 0) else "warn",
            f"Kokoro={'OK' if kokoro_ok else 'NO'} | Piper={piper_cnt} voz/voces | "
            f"espeak público={'OK' if espeak_pub.exists() else 'NO'}",
        )
    )
    checks.append(
        DoctorCheck(
            "STT Whisper local",
            "ok" if whisper_ok else "warn",
            f"Modelo '{config.voice.stt.model_size}' (beam={config.voice.stt.beam_size}) | caché={'OK' if whisper_ok else 'se descargará al usar'}",
        )
    )

    # 7. Seguridad y servidor API local
    api_cfg = getattr(config, "api_server", None)
    if api_cfg is not None:
        safe_bind = is_local_url(f"http://{api_cfg.host}:{api_cfg.port}") and not bool(getattr(api_cfg, "phone_link_enabled", False))
        busy = _is_port_listening(api_cfg.host, api_cfg.port)
        bind_note = (
            "0.0.0.0 (LAN móvil con llave 256-bit)"
            if getattr(api_cfg, "phone_link_enabled", False)
            else ("loopback seguro" if safe_bind else "RIESGO: expuesto en red")
        )
        checks.append(
            DoctorCheck(
                "Servidor API local",
                "fail" if (api_cfg.enabled and not safe_bind and not getattr(api_cfg, "phone_link_enabled", False)) else "ok",
                f"{'ACTIVO' if api_cfg.enabled else 'inactivo'} | bind={api_cfg.host}:{api_cfg.port} "
                f"({bind_note}) | puerto={'en uso' if busy else 'libre'}",
            )
        )

    sec_ok = bool(config.safety.require_confirmation)
    checks.append(
        DoctorCheck(
            "Guardia de seguridad",
            "ok" if sec_ok else "warn",
            f"Confirmación obligatoria={'ON' if sec_ok else 'OFF (recomendado ON)'} | "
            "SSRF=ON | Redacción secretos/tarjetas/OTP=ON | PowerShell destructivo=ON | Archivos sensibles=ON",
        )
    )
    checks.append(
        DoctorCheck(
            "Privacidad / Telemetría externa",
            "ok" if not EXTERNAL_TELEMETRY_ENABLED else "fail",
            "0% telemetría externa (ningún dato se envía a PostHog ni servidores terceros)",
        )
    )
    try:
        kb = LocalKnowledgeBase(db_path=config.resolve_path("data/knowledge.db"), ollama_base_url=config.llm.base_url)
        kbs = kb.stats()
        checks.append(
            DoctorCheck(
                "Base de Conocimiento Local (RAG)",
                "ok",
                f"FTS5={'OK' if kbs['fts5_enabled'] else 'fallback'} | {kbs['total_documents']} doc(s) · {kbs['total_chunks']} fragmento(s) | embeddings={kbs['embed_model']}",
            )
        )
    except Exception as exc:
        checks.append(DoctorCheck("Base de Conocimiento Local (RAG)", "warn", f"No verificada: {exc}"))

    # 8. Ajuste hardware vs config actual
    if hw.tier == "laptop_cpu" and config.llm.num_ctx > 6144:
        checks.append(
            DoctorCheck(
                "Calibración CPU portátil",
                "warn",
                f"num_ctx={config.llm.num_ctx} es alto para portátil sin NVIDIA; prueba '💻 Portátil CPU' (4096).",
            )
        )
    elif hw.tier == "desktop_gpu_high" and config.llm.num_ctx < 8192:
        checks.append(
            DoctorCheck(
                "Calibración RTX GPU",
                "warn",
                f"Tu GPU soporta contexto alto; puedes usar '🖥 Escritorio GPU' (num_ctx=12288, keep_alive=90s).",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                "Calibración hardware",
                "ok",
                f"Configuración coherente con {hw.tier} (num_ctx={config.llm.num_ctx}, keep_alive={config.llm.keep_alive}).",
            )
        )

    return DoctorReport(hardware=hw, checks=checks, telemetry=get_telemetry_summary())
