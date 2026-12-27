"""Motor TTS (Texto a voz) multi-motor para Jarvis (0 MB VRAM).

Motores soportados desde config.yaml:
- 'kokoro' (100% offline, CPU, 24 kHz): Kokoro-82M v1.0 ONNX ('em_alex', 'ef_dora', 'em_santa').
- 'piper'  (100% offline, CPU, ligero): Piper TTS ONNX (cualquier voz .onnx en models/piper/).
- 'sapi'   (100% offline, nativo Win11): Voces integradas de Windows (SAPI5, sin descargas).
- 'edge'   (opcional, requiere internet): Microsoft Edge Neural TTS (es-CO-GonzaloNeural, es-MX-JorgeNeural, etc.).
"""

from __future__ import annotations

import asyncio
import logging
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

logger = logging.getLogger(__name__)


def _ensure_ascii_espeak_dir(src_dir: str | Path, tag: str = "espeak-ng-data") -> str:
    """Garantiza una ruta 100% ASCII para espeak-ng C++ cuando el usuario de Windows contiene tildes (ej. 'C:\\Users\\Tomás')."""
    src = Path(src_dir)
    s = str(src)
    if all(ord(c) < 128 for c in s):
        return s
    import os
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
    """Lista las muestras de voz (.wav) guardadas localmente para clonación XTTS-v2."""
    custom_dir = PROJECT_ROOT / "models" / "voices_custom"
    if not custom_dir.exists():
        return []
    return sorted(f"models/voices_custom/{p.name}" for p in custom_dir.glob("*.wav"))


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


class LocalTTS:
    """Sintetiza voz en español usando Kokoro, Piper, Windows SAPI5, Edge TTS o Clonación local (XTTS-v2)."""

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

    def load(self) -> None:
        desired = (self.config.engine or "kokoro").strip().lower()

        if desired == "sapi":
            self._active_engine = "sapi"
            return

        if desired == "edge":
            self._active_engine = "edge"
            return

        if desired == "clone":
            if not is_xtts_installed():
                raise RuntimeError(
                    "El motor de clonación local XTTS-v2 aún no está instalado. "
                    "Ábrelo desde la pestaña Voz -> '🎙 Clonar / Importar mi voz...' para instalarlo en 1 clic."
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
                    "Cargando voz humana Kokoro ONNX (CPU): %s (voz=%s)",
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
            samples, sr = self._kokoro.create(
                cleaned,
                voice=self.config.kokoro_voice,
                speed=float(self.config.kokoro_speed),
                lang="es",
            )
            arr = np.asarray(samples, dtype=np.float32) * float(self.config.volume)
            arr = np.clip(arr, -1.0, 1.0)
            return (arr * 32767.0).astype(np.int16), int(sr)

        if self._active_engine == "piper" and self._piper_voice is not None:
            from piper_tts import SynthesisConfig

            syn_cfg = SynthesisConfig(
                length_scale=self.config.length_scale,
                volume=self.config.volume,
            )
            chunks: list[np.ndarray] = []
            sample_rate = self._piper_voice.config.sample_rate
            for audio_chunk in self._piper_voice.synthesize(cleaned, syn_config=syn_cfg):
                sample_rate = audio_chunk.sample_rate
                pcm = np.frombuffer(audio_chunk.audio_int16_bytes, dtype=np.int16)
                chunks.append(pcm)
            if not chunks:
                return np.zeros(0, dtype=np.int16), sample_rate
            return np.concatenate(chunks), sample_rate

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
        arr = np.asarray(wav, dtype=np.float32) * float(self.config.volume)
        arr = np.clip(arr, -1.0, 1.0)
        pcm = (arr * 32767.0).astype(np.int16)
        if not self._stop_flag.is_set() and pcm.size > 0:
            AUDIO_BUS.schedule_playback_envelope(pcm, 24000, source="tts")
            sd.play(pcm, samplerate=24000, device=self.output_device, blocking=True)
            AUDIO_BUS.clear_playback()

    def _speak_edge(self, text: str) -> None:
        import edge_tts

        async def _gen(out_path: str) -> None:
            comm = edge_tts.Communicate(text, self.config.edge_voice or "es-MX-JorgeNeural")
            await comm.save(out_path)

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tmp_mp3 = tf.name
        try:
            asyncio.run(asyncio.wait_for(_gen(tmp_mp3), timeout=9.0))
            # Reproducir con Windows Media (av) ya instalado en .venv
            import av

            container = av.open(tmp_mp3)
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
            chunks = []
            for frame in container.decode(stream):
                for rf in resampler.resample(frame):
                    chunks.append(rf.to_ndarray().reshape(-1))
            container.close()
            if chunks and not self._stop_flag.is_set():
                pcm = np.concatenate(chunks).astype(np.float32) * float(self.config.volume)
                pcm = np.clip(pcm, -32768, 32767).astype(np.int16)
                AUDIO_BUS.schedule_playback_envelope(pcm, 24000, source="tts")
                sd.play(pcm, samplerate=24000, device=self.output_device, blocking=True)
                AUDIO_BUS.clear_playback()
        except Exception as exc:
            logger.warning("Edge TTS falló (%s). Usando respaldo local offline (Kokoro/Piper/SAPI5)...", exc)
            try:
                self._speak_offline_fallback(text)
            except Exception as exc2:
                logger.error("También falló el respaldo local TTS: %s", exc2)
        finally:
            try:
                Path(tmp_mp3).unlink(missing_ok=True)
            except Exception:
                pass

    def _speak_offline_fallback(self, text: str) -> None:
        """Respaldo inmediato sin internet cuando Edge TTS falla o da timeout."""
        prev_eng = self._active_engine
        try:
            if self.kokoro_model_path and self.kokoro_model_path.exists() and self.kokoro_voices_path and self.kokoro_voices_path.exists():
                self._active_engine = "kokoro"
                self._kokoro = None
                self._load_kokoro()
            elif self.model_path.exists() and self.config_path.exists():
                self._active_engine = "piper"
                self._piper = None
                self._load_piper()
            else:
                self._active_engine = "sapi"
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
                try:
                    AUDIO_BUS.schedule_playback_envelope(pcm, sr, source="tts")
                    sd.play(pcm, samplerate=sr, device=self.output_device, blocking=True)
                finally:
                    AUDIO_BUS.clear_playback()
        finally:
            self._active_engine = prev_eng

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
                    AUDIO_BUS.schedule_playback_envelope(pcm, sr, source="tts")
                    sd.play(pcm, samplerate=sr, device=self.output_device, blocking=True)
                except Exception as exc:
                    logger.error("Error reproduciendo voz TTS: %s", exc)
                    break
                finally:
                    AUDIO_BUS.clear_playback()
