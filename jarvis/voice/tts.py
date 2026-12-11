"""Motor TTS (Texto a voz) 100% local en español (0 MB VRAM, corre en CPU).

Soporta dos motores offline intercambiables desde config.yaml:
- 'kokoro' (predeterminado): Kokoro-82M v1.0 ONNX (24 kHz, voz 'em_alex' / 'ef_dora', mucho más humana).
- 'piper' (respaldo automático): Piper TTS ONNX ('es_MX-claude-high').
"""

from __future__ import annotations

import logging
import re
import threading
import wave
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd

from jarvis.config import PROJECT_ROOT, TTSConfig

logger = logging.getLogger(__name__)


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


class LocalTTS:
    """Sintetiza voz humana en español offline (Kokoro ONNX o Piper TTS) sin usar VRAM."""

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
        self._kokoro = None
        self._piper_voice = None
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()

    def load(self) -> None:
        if self._active_engine is not None:
            return

        desired = (self.config.engine or "kokoro").strip().lower()
        if desired == "kokoro" and self.kokoro_model_path.exists() and self.kokoro_voices_path.exists():
            try:
                from kokoro_onnx import Kokoro

                logger.info(
                    "Cargando voz humana Kokoro ONNX (CPU): %s (voz=%s)",
                    self.kokoro_model_path.name,
                    self.config.kokoro_voice,
                )
                self._kokoro = Kokoro(str(self.kokoro_model_path), str(self.kokoro_voices_path))
                self._active_engine = "kokoro"
                return
            except Exception as exc:
                logger.warning("No se pudo cargar Kokoro ONNX (%s); usando respaldo Piper TTS.", exc)

        if not self.model_path.exists():
            raise FileNotFoundError(
                f"No se encontró modelo TTS (ni Kokoro en {self.kokoro_model_path} ni Piper en {self.model_path})."
            )
        from piper_tts import PiperVoice

        logger.info("Cargando voz Piper TTS local: %s", self.model_path.name)
        self._piper_voice = PiperVoice.load(str(self.model_path), config_path=str(self.config_path))
        self._active_engine = "piper"

    @property
    def engine_name(self) -> str:
        self.load()
        return self._active_engine or "unknown"

    def synthesize_pcm(self, text: str) -> tuple[np.ndarray, int]:
        """Sintetiza texto a PCM int16 + sample_rate sin reproducir."""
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

        assert self._piper_voice is not None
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

    def synthesize_to_wav(self, text: str, wav_path: str | Path) -> Path:
        """Guarda la síntesis de voz en un archivo WAV (útil para pruebas)."""
        pcm, sr = self.synthesize_pcm(text)
        out = Path(wav_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return out

    def stop(self) -> None:
        self._stop_flag.set()
        try:
            sd.stop()
        except Exception:
            pass

    def speak(self, text: str) -> None:
        """Habla el texto frase por frase localmente (con pre-activación suave para auriculares inalámbricos)."""
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return
        self.load()

        with self._lock:
            self._stop_flag.clear()
            sentences = split_sentences(cleaned)
            for idx, sentence in enumerate(sentences):
                if self._stop_flag.is_set():
                    break
                pcm, sr = self.synthesize_pcm(sentence)
                if pcm.size == 0 or self._stop_flag.is_set():
                    continue
                if idx == 0:
                    # 90 ms de silencio inicial para evitar recortes en auriculares inalámbricos
                    pcm = np.concatenate([np.zeros(int(sr * 0.09), dtype=np.int16), pcm])
                try:
                    sd.play(pcm, samplerate=sr, device=self.output_device, blocking=True)
                except Exception as exc:
                    logger.error("Error reproduciendo voz TTS: %s", exc)
                    break
