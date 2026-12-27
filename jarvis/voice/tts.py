"""Motor TTS (Texto a voz) multi-motor para Asistente de IA Local (0 MB VRAM).

Motores soportados desde config.yaml:
- 'kokoro'     (100% offline, CPU, 24 kHz, calidad rival de Edge): Kokoro-82M ONNX + 5 Voces Clonadas de Personajes
               ('char_ultron', 'char_jarvis', 'char_viernes', 'char_cortana', 'char_circ'), clones ONNX propios y 54 voces base.
- 'piper'      (100% offline, CPU, ligero): Piper TTS ONNX (Cortana Halo Latino 19669 épocas, Darkred, Veritasium, Claude, etc.).
- 'sapi'       (100% offline, nativo Win11): Voces integradas de Windows (SAPI5, sin descargas).
- 'edge'       (opcional, requiere internet): Microsoft Edge Neural TTS >= 7.4.3 con respaldo automático offline.
- 'elevenlabs' (opcional opt-in vía variable JARVIS_ELEVENLABS_API_KEY, 0% telemetría, respaldo offline).
- 'openai_tts' (opcional opt-in compatible con OpenAI TTS, Fish Audio proxy, Kokoro-FastAPI o AllTalk local).
- 'clone'      (100% offline, GPU opcional): Coqui XTTS-v2 sobre muestras en models/voices_custom/.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd

from jarvis.config import PROJECT_ROOT, TTSConfig
from jarvis.ui.audio_reactive import AUDIO_BUS
from jarvis.voice.character_voices import (
    apply_character_mastering,
    infer_active_character_key,
    resolve_kokoro_voice,
)

logger = logging.getLogger(__name__)


def _ensure_ascii_espeak_dir(src_dir: str | Path, tag: str = "espeak-ng-data") -> str:
    """Garantiza una ruta 100% ASCII para espeak-ng C++ cuando el usuario de Windows contiene tildes (ej. 'C:\\Users\\Tomás')."""
    src = Path(src_dir)
    s = str(src)
    if all(ord(c) < 128 for c in s):
        return s
    import shutil

    public_base = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / ".jarvis_espeak"
    dst = public_base / tag
    if not (dst / "phontab").exists() and src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst, dirs_exist_ok=True)
    return str(dst)


def clean_text_for_speech(text: str) -> str:
    """Limpia formato markdown y símbolos para que suene natural al hablar."""
    if not text:
        return ""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "el enlace", text)
    text = re.sub(r"[*_`#>~|]", " ", text)
    text = re.sub(r"\n+", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_sentences(text: str) -> list[str]:
    """Divide un texto en frases cortas para hablar con baja latencia."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    result = [p.strip() for p in parts if p.strip()]
    return result or ([text] if text else [])


def list_cloned_voices() -> list[str]:
    """Lista las muestras de voz (.wav/.mp3/.m4a/.ogg/.flac) guardadas localmente en models/voices_custom/."""
    custom_dir = PROJECT_ROOT / "models" / "voices_custom"
    if not custom_dir.exists():
        return []
    exts = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
    return sorted(
        f"models/voices_custom/{p.name}"
        for p in custom_dir.iterdir()
        if p.is_file() and p.suffix.lower() in exts
    )


def is_xtts_installed() -> bool:
    """Comprueba si el motor local de clonación Coqui XTTS-v2 está completo (TTS + torch + torchaudio)."""
    try:
        import importlib.util

        return (
            importlib.util.find_spec("TTS") is not None
            and importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("torchaudio") is not None
        )
    except Exception:
        return False


def _decode_compressed_audio_to_pcm24k(audio_file: str | Path) -> np.ndarray:
    """Decodifica MP3/WAV/OGG a PCM float32 mono 24 kHz en [-1, 1] usando PyAV."""
    import av

    container = av.open(str(audio_file))
    stream = container.streams.audio[0]
    resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
    chunks = []
    for frame in container.decode(stream):
        for rf in resampler.resample(frame):
            chunks.append(rf.to_ndarray().reshape(-1))
    container.close()
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


class LocalTTS:
    """Sintetiza voz natural usando Kokoro (+ 5 Personajes), Piper, SAPI5, Edge Neural, ElevenLabs, OpenAI-TTS o XTTS-v2."""

    def __init__(
        self,
        config: TTSConfig,
        model_path: Path,
        config_path: Optional[Path] = None,
        output_device: Optional[int] = None,
        kokoro_model_path: Optional[Path] = None,
        kokoro_voices_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.model_path = Path(model_path)
        self.config_path = Path(config_path) if config_path else Path(f"{model_path}.json")
        self.kokoro_model_path = (
            Path(kokoro_model_path)
            if kokoro_model_path
            else (PROJECT_ROOT / config.kokoro_model).resolve()
        )
        self.kokoro_voices_path = (
            Path(kokoro_voices_path)
            if kokoro_voices_path
            else (PROJECT_ROOT / config.kokoro_voices).resolve()
        )
        self.output_device = output_device
        self._active_engine: Optional[str] = None
        self._loaded_piper_path: Optional[str] = None
        self._kokoro = None
        self._piper_voice = None
        self._xtts_model = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()

    def reset_engine(self) -> None:
        """Fuerza recargar el motor de voz tras cambiar de engine o archivo de modelo."""
        self._active_engine = None
        self._loaded_piper_path = None

    def _apply_fx_and_gain(self, arr_f32: np.ndarray, sr: int, voice_hint: str = "") -> np.ndarray:
        """Aplica masterización acústica de personaje (si está activa) y volumen final a int16."""
        out = np.asarray(arr_f32, dtype=np.float32)
        if getattr(self.config, "character_fx", True):
            ckey = infer_active_character_key(voice_hint)
            if ckey:
                out = apply_character_mastering(out, sr, ckey)
        out = np.clip(out * float(self.config.volume), -1.0, 1.0)
        return (out * 32767.0).astype(np.int16)

    def load(self) -> None:
        desired = (self.config.engine or "kokoro").strip().lower()

        if desired in ("sapi", "edge", "elevenlabs", "openai_tts"):
            self._active_engine = desired
            return

        if desired == "clone":
            if not is_xtts_installed():
                raise RuntimeError(
                    "Coqui XTTS-v2 requiere PyTorch + Torchaudio. Si usas un portátil CPU, usa la pestaña "
                    "'⚡ Clonar en Kokoro ONNX (1 seg · Sin PyTorch)' dentro de '🎙 Clonar / Importar mi voz...'."
                )
            ref_raw = (self.config.clone_ref_wav or "").strip()
            ref_path = (PROJECT_ROOT / ref_raw).resolve() if ref_raw and not Path(ref_raw).is_absolute() else Path(ref_raw)
            if not ref_raw or not ref_path.exists():
                avail = list_cloned_voices()
                if avail:
                    self.config.clone_ref_wav = avail[0]
                    ref_path = (PROJECT_ROOT / avail[0]).resolve()
                else:
                    raise FileNotFoundError(
                        "No hay ninguna muestra de voz guardada en models/voices_custom/. "
                        "Graba o importa un clip WAV de 10–20 s desde '🎙 Clonar / Importar mi voz...'."
                    )
            if self._xtts_model is None:
                from TTS.api import TTS as CoquiTTS  # type: ignore

                logger.info("Cargando modelo local de clonación XTTS-v2...")
                device = "cpu"
                try:
                    import torch  # type: ignore

                    if torch.cuda.is_available():
                        device = "cuda"
                except Exception:
                    pass
                self._xtts_model = CoquiTTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
            self._active_engine = "clone"
            return

        if desired == "piper":
            p_path = (PROJECT_ROOT / self.config.voice_model).resolve() if not Path(self.config.voice_model).is_absolute() else Path(self.config.voice_model)
            c_path = Path(f"{p_path}.json")
            if self._active_engine == "piper" and self._piper_voice is not None and self._loaded_piper_path == str(p_path):
                return
            if not p_path.exists():
                raise FileNotFoundError(
                    f"No se encontró la voz Piper en {p_path}. Instálala desde el Gestor de Voces (1 clic)."
                )
            from piper_tts import PiperVoice
            from piper_tts.voice import ESPEAK_DATA_DIR

            logger.info("Cargando voz Piper TTS local: %s", p_path.name)
            self._piper_voice = PiperVoice.load(
                str(p_path),
                config_path=str(c_path if c_path.exists() else self.config_path),
                espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
            )
            self._loaded_piper_path = str(p_path)
            self._active_engine = "piper"
            return

        if self._active_engine == "kokoro" and self._kokoro is not None:
            return

        if desired == "kokoro" and self.kokoro_model_path.exists() and self.kokoro_voices_path.exists():
            try:
                import espeakng_loader
                from kokoro_onnx import EspeakConfig, Kokoro

                logger.info(
                    "Cargando motor neural Kokoro ONNX (CPU): %s (voz=%s)",
                    self.kokoro_model_path.name,
                    self.config.kokoro_voice,
                )
                espeak_cfg = EspeakConfig(
                    lib_path=str(espeakng_loader.get_library_path()),
                    data_path=_ensure_ascii_espeak_dir(espeakng_loader.get_data_path(), "kokoro-espeak-ng-data"),
                )
                self._kokoro = Kokoro(
                    str(self.kokoro_model_path),
                    str(self.kokoro_voices_path),
                    espeak_config=espeak_cfg,
                )
                self._active_engine = "kokoro"
                return
            except Exception as exc:
                logger.warning("No se pudo cargar Kokoro ONNX (%s); usando respaldo Piper TTS.", exc)

        if self.model_path.exists():
            from piper_tts import PiperVoice
            from piper_tts.voice import ESPEAK_DATA_DIR

            logger.info("Cargando voz Piper TTS de respaldo: %s", self.model_path.name)
            self._piper_voice = PiperVoice.load(
                str(self.model_path),
                config_path=str(self.config_path),
                espeak_data_dir=_ensure_ascii_espeak_dir(ESPEAK_DATA_DIR, "piper-espeak-ng-data"),
            )
            self._loaded_piper_path = str(self.model_path)
            self._active_engine = "piper"
            return

        logger.warning("Ni Kokoro ni Piper están disponibles; usando Windows SAPI5 integrado.")
        self._active_engine = "sapi"

    @property
    def engine_name(self) -> str:
        self.load()
        return self._active_engine or "unknown"

    def synthesize_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Sintetiza texto a PCM int16 + sample_rate sin reproducir (Kokoro/Piper)."""
        self.load()
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return np.zeros(0, dtype=np.int16), 24000

        if self._active_engine == "kokoro" and self._kokoro is not None:
            resolved_voice = resolve_kokoro_voice(self.config.kokoro_voice)
            try:
                samples, sr = self._kokoro.create(
                    cleaned,
                    voice=resolved_voice,
                    speed=float(self.config.kokoro_speed),
                    lang="es",
                )
            except Exception as exc:
                logger.warning("Voz Kokoro '%s' no disponible (%s); usando 'em_alex'.", self.config.kokoro_voice, exc)
                samples, sr = self._kokoro.create(
                    cleaned,
                    voice="em_alex",
                    speed=float(self.config.kokoro_speed),
                    lang="es",
                )
            pcm = self._apply_fx_and_gain(np.asarray(samples, dtype=np.float32), int(sr), self.config.kokoro_voice)
            return pcm, int(sr)

        if self._active_engine == "piper" and self._piper_voice is not None:
            from piper_tts import SynthesisConfig

            syn_cfg = SynthesisConfig(
                length_scale=self.config.length_scale,
                volume=1.0,
            )
            chunks: list[np.ndarray] = []
            sample_rate = self._piper_voice.config.sample_rate
            for audio_chunk in self._piper_voice.synthesize(cleaned, syn_config=syn_cfg):
                sample_rate = audio_chunk.sample_rate
                pcm_chunk = np.frombuffer(audio_chunk.audio_int16_bytes, dtype=np.int16)
                chunks.append(pcm_chunk)
            if not chunks:
                return np.zeros(0, dtype=np.int16), sample_rate
            raw_f32 = np.concatenate(chunks).astype(np.float32) / 32768.0
            pcm = self._apply_fx_and_gain(raw_f32, int(sample_rate), self.config.voice_model)
            return pcm, int(sample_rate)

        return np.zeros(0, dtype=np.int16), 24000

    def synthesize_to_wav(self, text: str, wav_path: str | Path) -> Path:
        """Guarda la síntesis de voz en un archivo WAV."""
        pcm, sr = self.synthesize_pcm(text)
        out = Path(wav_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return out

    def _play_pcm24k(self, pcm: np.ndarray, sr: int = 24000) -> None:
        if not self._stop_flag.is_set() and pcm.size > 0:
            AUDIO_BUS.schedule_playback_envelope(pcm, sr, source="tts")
            try:
                sd.play(pcm, samplerate=sr, device=self.output_device, blocking=True)
            finally:
                AUDIO_BUS.clear_playback()

    def _speak_sapi(self, text: str) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        speaker.Volume = max(0, min(100, int(self.config.volume * 85)))
        target = (self.config.sapi_voice or "").strip().lower()
        if target:
            voices = speaker.GetVoices()
            for i in range(voices.Count):
                v = voices.Item(i)
                if target in str(v.GetDescription()).lower():
                    speaker.Voice = v
                    break
        speaker.Speak(text)

    def _speak_clone(self, text: str) -> None:
        if self._xtts_model is None:
            return
        ref_raw = (self.config.clone_ref_wav or "").strip()
        ref_path = (PROJECT_ROOT / ref_raw).resolve() if ref_raw and not Path(ref_raw).is_absolute() else Path(ref_raw)
        if not ref_path.exists():
            logger.error("No existe la muestra WAV de referencia: %s", ref_path)
            return
        wav = self._xtts_model.tts(
            text=text,
            speaker_wav=str(ref_path),
            language=self.config.clone_language or "es",
        )
        pcm = self._apply_fx_and_gain(np.asarray(wav, dtype=np.float32), 24000, ref_path.stem)
        self._play_pcm24k(pcm, 24000)

    def _speak_edge(self, text: str) -> None:
        import edge_tts

        voice_id = (self.config.edge_voice or "es-MX-JorgeNeural").strip()
        if " — " in voice_id:
            voice_id = voice_id.split(" — ", 1)[0].strip()

        rate_pct = int(round((float(self.config.kokoro_speed) - 1.0) * 100))
        rate_str = f"{rate_pct:+d}%"

        async def _gen(out_path: str) -> None:
            comm = edge_tts.Communicate(text, voice_id, rate=rate_str)
            await comm.save(out_path)

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            asyncio.run(asyncio.wait_for(_gen(tmp_mp3), timeout=7.0))
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                pcm = self._apply_fx_and_gain(f32, 24000, voice_id)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            logger.warning("Edge TTS falló (%s). Usando respaldo local offline (Kokoro/Piper/SAPI5)...", repr(exc))
            try:
                self._speak_offline_fallback(text)
            except Exception as exc2:
                logger.error("También falló el respaldo local TTS: %s", exc2)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_elevenlabs(self, text: str) -> None:
        """Síntesis opt-in con ElevenLabs Multilingual v2 (usa variable de entorno; cae a Kokoro local si no hay clave o internet)."""
        import httpx

        key_env = (getattr(self.config, "elevenlabs_api_key_env", "JARVIS_ELEVENLABS_API_KEY") or "JARVIS_ELEVENLABS_API_KEY").strip()
        api_key = os.environ.get(key_env, "").strip()
        voice_id = (getattr(self.config, "elevenlabs_voice_id", "") or "JBFqnCBsd6RMkjVDRZzb").strip()
        model_id = (getattr(self.config, "elevenlabs_model_id", "") or "eleven_multilingual_v2").strip()
        if not api_key:
            logger.warning("ElevenLabs seleccionado pero la variable '%s' está vacía; usando voz local Kokoro.", key_env)
            self._speak_offline_fallback(text)
            return

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            resp = httpx.post(
                url,
                headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                json={
                    "text": text,
                    "model_id": model_id,
                    "voice_settings": {"stability": 0.48, "similarity_boost": 0.82},
                },
                timeout=10.0,
            )
            resp.raise_for_status()
            Path(tmp_mp3).write_bytes(resp.content)
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                pcm = self._apply_fx_and_gain(f32, 24000, voice_id)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            logger.warning("ElevenLabs falló (%s); usando respaldo local Kokoro.", exc)
            self._speak_offline_fallback(text)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_openai_tts(self, text: str) -> None:
        """Síntesis opt-in compatible con OpenAI /audio/speech (OpenAI, Fish Audio proxy, Kokoro-FastAPI o AllTalk local)."""
        import httpx
        from jarvis.core.engine import is_local_url

        base_url = (getattr(self.config, "openai_tts_base_url", "") or "https://api.openai.com/v1").strip().rstrip("/")
        model = (getattr(self.config, "openai_tts_model", "") or "gpt-4o-mini-tts").strip()
        voice = (getattr(self.config, "openai_tts_voice", "") or "onyx").strip()
        key_env = (getattr(self.config, "openai_tts_api_key_env", "") or "JARVIS_OPENAI_API_KEY").strip()
        api_key = os.environ.get(key_env, "").strip()

        if not api_key and not is_local_url(base_url):
            logger.warning("OpenAI-TTS remoto sin variable '%s'; usando respaldo local Kokoro.", key_env)
            self._speak_offline_fallback(text)
            return

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            resp = httpx.post(
                f"{base_url}/audio/speech",
                headers=headers,
                json={"model": model, "voice": voice, "input": text, "response_format": "mp3", "speed": float(self.config.kokoro_speed)},
                timeout=10.0,
            )
            resp.raise_for_status()
            Path(tmp_mp3).write_bytes(resp.content)
            f32 = _decode_compressed_audio_to_pcm24k(tmp_mp3)
            if f32.size > 0 and not self._stop_flag.is_set():
                pcm = self._apply_fx_and_gain(f32, 24000, voice)
                self._play_pcm24k(pcm, 24000)
        except Exception as exc:
            logger.warning("OpenAI-TTS falló (%s); usando respaldo local Kokoro.", exc)
            self._speak_offline_fallback(text)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_offline_fallback(self, text: str) -> None:
        """Respaldo inmediato sin internet cuando un motor online falla (usa self.load(): Kokoro → Piper → SAPI5)."""
        prev_cfg_eng = self.config.engine
        prev_active = self._active_engine
        try:
            self.config.engine = "kokoro"
            self._active_engine = None
            self.load()
            if self._active_engine == "sapi":
                self._speak_sapi(text)
                return

            sentences = split_sentences(text)
            for idx, sentence in enumerate(sentences):
                if self._stop_flag.is_set():
                    break
                pcm, sr = self.synthesize_pcm(sentence)
                if pcm.size == 0 or self._stop_flag.is_set():
                    continue
                if idx == 0:
                    pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                self._play_pcm24k(pcm, sr)
        finally:
            self.config.engine = prev_cfg_eng
            self._active_engine = prev_active

    def stop(self) -> None:
        self._stop_flag.set()
        AUDIO_BUS.clear_playback()
        try:
            sd.stop()
        except Exception:
            pass

    def speak(self, text: str) -> None:
        """Habla el texto usando el motor TTS configurado."""
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return
        self.load()

        with self._lock:
            self._stop_flag.clear()
            if self._active_engine == "sapi":
                self._speak_sapi(cleaned)
                return
            if self._active_engine == "edge":
                self._speak_edge(cleaned)
                return
            if self._active_engine == "elevenlabs":
                self._speak_elevenlabs(cleaned)
                return
            if self._active_engine == "openai_tts":
                self._speak_openai_tts(cleaned)
                return
            if self._active_engine == "clone":
                self._speak_clone(cleaned)
                return

            sentences = split_sentences(cleaned)
            for idx, sentence in enumerate(sentences):
                if self._stop_flag.is_set():
                    break
                pcm, sr = self.synthesize_pcm(sentence)
                if pcm.size == 0 or self._stop_flag.is_set():
                    continue
                if idx == 0:
                    pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                try:
                    self._play_pcm24k(pcm, sr)
                except Exception as exc:
                    logger.error("Error reproduciendo voz TTS: %s", exc)
                    break
