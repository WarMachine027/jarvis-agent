"""Configuración tipada para Jarvis cargada desde config.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class LLMConfig(BaseModel):
    base_url: str = "http://127.0.0.1:11434"
    model: str = "gemma4:e4b"
    num_ctx: int = 12288
    temperature: float = 0.15
    top_p: Optional[float] = 0.90
    top_k: Optional[int] = 40
    min_p: Optional[float] = None
    repeat_penalty: Optional[float] = 1.12
    stop: list[str] = Field(default_factory=list)
    think: bool = True
    num_predict: int = 1024
    max_agent_steps: int = 10
    timeout_seconds: int = 90
    keep_alive: int | str = "90s"
    warmup_on_start: bool = False


class WakeWordConfig(BaseModel):
    mode: str = "hybrid"  # "hybrid" | "openwakeword"
    keywords: list[str] = Field(
        default_factory=lambda: [
            "jarvis",
            "yarvis",
            "harvis",
            "charvis",
            "hey jarvis",
            "oye jarvis",
        ]
    )
    oww_threshold: float = 0.45
    energy_multiplier: float = 2.2
    min_rms_threshold: int = 280
    silence_duration_sec: float = 2.2
    max_command_sec: float = 30.0
    play_chimes: bool = True
    chime_volume: float = 0.55
    thinking_heartbeat: bool = True
    heartbeat_volume: float = 0.65
    continuous_followup: bool = True
    followup_window_sec: float = 5.0
    use_silero_vad: bool = True
    use_acoustic_templates: bool = True
    barge_in_enabled: bool = True
    barge_in_threshold: float = 0.72
    barge_in_min_speech_ms: int = 380
    barge_in_bleed_ratio: float = 1.65


class STTConfig(BaseModel):
    model_size: str = "small"  # "small" | "base" | "medium" | "large-v3-turbo" | "parakeet-tdt-v3" | "tiny"
    wake_model_size: str = "base"  # 'base' (~700 ms CPU, mucho más fiable en español que 'tiny'); también 'small' o 'tiny'
    device: str = "cpu"
    compute_type: str = "int8"
    beam_size: int = 3
    audio_precondition: bool = True
    custom_hotwords: list[str] = Field(
        default_factory=lambda: [
            "SolidWorks",
            "Spotify",
            "WhatsApp",
            "AliExpress",
            "Discord",
            "Edge",
            "GitHub",
        ]
    )


class TTSConfig(BaseModel):
    engine: str = "rvc"  # "rvc" | "kokoro" | "piper" | "sapi" | "edge" | "clone" | "elevenlabs" | "openai_tts"
    rvc_voice: str = "char_jarvis"
    rvc_pitch_shift: int = 0
    rvc_index_rate: Optional[float] = None  # None = usar index_rate calibrado de cada personaje
    rvc_donor: str = "piper"  # "piper" (100% offline es_MX) | "edge" (neural Microsoft -> RVC local)
    kokoro_model: str = "models/kokoro/kokoro-v1.0.int8.onnx"
    kokoro_voices: str = "models/kokoro/voices-v1.0.bin"
    kokoro_voice: str = "char_jarvis"
    kokoro_speed: float = 1.03
    character_fx: bool = True  # Masterización acústica sutil de personaje (Ultrón / Jarvis / Viernes / Cortana / CIRC)
    voice_model: str = "models/piper/es_MX-claude-high.onnx"
    voice_config: str = "models/piper/es_MX-claude-high.onnx.json"
    sapi_voice: str = ""  # Vacío = voz predeterminada de Windows
    edge_voice: str = "es-MX-JorgeNeural"
    clone_ref_wav: str = ""  # Ruta relativa a muestra WAV en models/voices_custom/
    clone_language: str = "es"
    elevenlabs_voice_id: str = "JBFqnCBsd6RMkjVDRZzb"
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    elevenlabs_api_key_env: str = "JARVIS_ELEVENLABS_API_KEY"
    openai_tts_base_url: str = "https://api.openai.com/v1"
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "onyx"
    openai_tts_api_key_env: str = "JARVIS_OPENAI_API_KEY"
    online_timeout_sec: float = 30.0
    length_scale: float = 0.96
    volume: float = 1.0
    auto_level_loudness: bool = True
    target_loudness_dbfs: float = -16.0


class SpeakerIDConfig(BaseModel):
    enabled: bool = False
    threshold: float = 0.78
    short_margin: float = 0.08  # Margen honesto y estricto para wake words cortos (<2.4 s); comandos usan threshold exacto
    backend: str = "auto"  # "auto" (CAM++ neural ONNX si está instalado, si no MFCC) | "campplus" | "mfcc"
    model_path: str = "models/speaker_id/wespeaker_en_voxceleb_CAM++_LM.onnx"
    auto_threshold: bool = True


class VoiceConfig(BaseModel):
    language: str = "es"
    input_device: Optional[int] = None
    output_device: Optional[int] = None
    sample_rate: int = 16000
    wake_word: WakeWordConfig = Field(default_factory=WakeWordConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    speaker_id: SpeakerIDConfig = Field(default_factory=SpeakerIDConfig)


class EngineConfig(BaseModel):
    mode: str = "local"  # "local" | "hybrid" | "openai_compat"
    provider: str = "ollama"  # "ollama" | "openai_compat"
    openai_base_url: str = ""
    openai_model: str = ""
    openai_api_key_env: str = "JARVIS_OPENAI_API_KEY"
    fallback_to_local: bool = True
    smart_routing: bool = False
    fast_model: str = ""
    heavy_model: str = ""
    vision_model: str = ""


class CapabilitiesConfig(BaseModel):
    """Control soberano del usuario sobre qué dominios de herramientas puede usar la IA."""

    allow_powershell: bool = True
    allow_file_write: bool = True
    allow_desktop_pilot: bool = True
    allow_browser: bool = True
    allow_web_access: bool = True
    allow_whatsapp: bool = True
    allow_webcam: bool = True
    allow_connectors: bool = True
    allow_mcp: bool = True
    protect_sensitive_files: bool = True


class ConnectorsConfig(BaseModel):
    home_city: str = "Bogotá"
    calendar_ics: str = ""
    telegram_enabled: bool = False
    telegram_bot_token_env: str = "JARVIS_TELEGRAM_BOT_TOKEN"
    telegram_allowed_chat_ids: list[str] = Field(default_factory=list)


class APIServerConfig(BaseModel):
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 8765
    api_key_env: str = "JARVIS_API_KEY"
    phone_link_enabled: bool = False


class SchedulerConfig(BaseModel):
    enabled: bool = True


class TelemetryConfig(BaseModel):
    enabled: bool = True


class BrowserConfig(BaseModel):
    channel: str = "msedge"
    cdp_url: str = "http://127.0.0.1:9222"
    user_data_dir: str = "data/browser_profile"
    headless: bool = False
    default_search_engine: str = "https://duckduckgo.com/?q="
    timeout_ms: int = 20000


class SafetyConfig(BaseModel):
    require_confirmation: bool = True
    confirmation_timeout_sec: float = 15.0
    confirm_phrases: list[str] = Field(
        default_factory=lambda: [
            "sí, confirma",
            "si, confirma",
            "sí confirma",
            "si confirma",
            "confirma",
            "confirmo",
            "sí confirmo",
            "si confirmo",
            "adelante",
            "autorizo",
        ]
    )
    cancel_phrases: list[str] = Field(
        default_factory=lambda: [
            "cancela",
            "cancelar",
            "no",
            "detente",
            "para",
            "olvídalo",
            "olvidalo",
            "abortar",
        ]
    )


class SkillsConfig(BaseModel):
    enabled: bool = True
    roots: list[str] = Field(
        default_factory=lambda: [
            "~/.gemini/antigravity/builtin/skills",
            "~/.gemini/config/plugins",
            "data/skills",
        ]
    )
    active_skills: list[str] = Field(default_factory=list)


class MCPConfig(BaseModel):
    enabled: bool = True
    config_file: str = "mcp_config.json"
    inherit_global_config: bool = True
    extra_configs: list[str] = Field(default_factory=list)
    connect_timeout_sec: float = 12.0


class IdentityConfig(BaseModel):
    name: str = "Jarvis"


class ThemeConfig(BaseModel):
    preset: str = "Ámbar Mandala"
    accent: str = "#f59e0b"
    bg_main: str = "#090b10"
    bg_surface: str = "#0e1118"
    bg_card: str = "#141822"
    state_listening: str = "#22c55e"
    state_recording: str = "#0ea5e9"
    state_thinking: str = "#a855f7"
    state_executing: str = "#f59e0b"
    state_speaking: str = "#14b8a6"
    state_confirming: str = "#eab308"
    state_paused: str = "#71717a"
    state_error: str = "#ef4444"


class UIConfig(BaseModel):
    engine: str = "tkinter"  # "tkinter" (completa, por defecto) | "native" (Rust egui GPU 60 fps, experimental)
    tray_enabled: bool = True
    notifications_enabled: bool = True
    chat_speak_replies: bool = False
    chat_show_thinking: bool = False
    chat_layout: str = "stacked"  # "stacked" | "user_right" | "ai_right"
    hotkey_invoke: str = "ctrl+space"
    hotkey_cancel: str = "ctrl+alt+c"
    hotkey_pause: str = "ctrl+alt+p"
    hotkey_panel: str = "ctrl+alt+j"
    silent_mode: bool = False
    show_orb: bool = False
    pilot_hud_enabled: bool = True
    remember_session_summaries: bool = False
    mandala_mode: str = "jarvis_ultron"  # Ver MANDALA_MODES en jarvis/ui/neural_mandala.py
    mandala_intensity: float = 0.60
    chat_bubbles_visible: bool = True
    keep_chat_hidden_on_send: bool = True
    smooth_animations: bool = True
    adhd_focus_mode: bool = False
    first_run_hw_checked: bool = False
    # Persistencia automática de ventana y paneles deslizables
    window_width: int = 0
    window_height: int = 0
    window_x: Optional[int] = None
    window_y: Optional[int] = None
    window_state: str = "normal"  # "normal" | "zoomed"
    panel_width: int = 404
    panel_visible: bool = True
    console_height: int = 138
    console_visible: bool = True


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file: str = "logs/jarvis.log"
    max_bytes: int = 5242880
    backup_count: int = 3


class JarvisConfig(BaseModel):
    identity: IdentityConfig = Field(default_factory=IdentityConfig)
    theme: ThemeConfig = Field(default_factory=ThemeConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    engine: EngineConfig = Field(default_factory=EngineConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    capabilities: CapabilitiesConfig = Field(default_factory=CapabilitiesConfig)
    connectors: ConnectorsConfig = Field(default_factory=ConnectorsConfig)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    api_server: APIServerConfig = Field(default_factory=APIServerConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    def resolve_path(self, rel_or_abs: str | Path) -> Path:
        p = Path(rel_or_abs).expanduser()
        if p.is_absolute():
            return p
        return (PROJECT_ROOT / p).resolve()


def load_config(config_path: str | Path | None = None) -> JarvisConfig:
    path = Path(config_path) if config_path else PROJECT_ROOT / "config.yaml"
    if not path.exists():
        return JarvisConfig()
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return JarvisConfig.model_validate(raw)


def save_config(config: JarvisConfig, config_path: str | Path | None = None) -> Path:
    """Guarda la configuración actual en config.yaml de forma atómica (.tmp -> os.replace)."""
    import os
    import threading

    path = Path(config_path) if config_path else PROJECT_ROOT / "config.yaml"
    data = config.model_dump(mode="python")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return path
