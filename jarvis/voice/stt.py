"""Motor STT (Voz a texto) 100% local en español basado en faster-whisper (CTranslate2)."""

from __future__ import annotations

import logging
import os
import time
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np

from jarvis.config import STTConfig

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


class LocalSTT:
    """Transcribe audio PCM a texto en español sin ninguna llamada a la nube."""

    def __init__(
        self,
        config: STTConfig,
        language: str = "es",
        download_root: Optional[Path] = None,
        assistant_name: str = "Jarvis",
    ) -> None:
        self.config = config
        self.language = language
        self.download_root = str(download_root) if download_root else None
        self.assistant_name = (assistant_name or "Jarvis").strip()
        self._model: Optional[Any] = None

    def load(self) -> None:
        if self._model is not None:
            return
        t0 = time.monotonic()
        from faster_whisper import WhisperModel  # Importación diferida: ahorra ~800-950 MB de RAM privada en reposo
        logger.info(
            "Cargando faster-whisper (%s, device=%s, compute=%s)...",
            self.config.model_size,
            self.config.device,
            self.config.compute_type,
        )
        cpu_threads = min(8, os.cpu_count() or 4)
        try:
            self._model = WhisperModel(
                self.config.model_size,
                device=self.config.device,
                compute_type=self.config.compute_type,
                cpu_threads=cpu_threads,
                download_root=self.download_root,
                local_files_only=True,
            )
        except Exception:
            self._model = WhisperModel(
                self.config.model_size,
                device=self.config.device,
                compute_type=self.config.compute_type,
                cpu_threads=cpu_threads,
                download_root=self.download_root,
                local_files_only=False,
            )
        logger.info("faster-whisper cargado en %.2fs", time.monotonic() - t0)

    def transcribe_pcm(
        self,
        audio_int16: np.ndarray,
        sample_rate: int = 16000,
        fast: bool = False,
        initial_prompt: Optional[str] = None,
    ) -> str:
        """Transcribe un array numpy int16 mono a 16 kHz."""
        if audio_int16.size < int(sample_rate * 0.25):
            return ""
        self.load()
        assert self._model is not None

        audio_f32 = audio_int16.astype(np.float32) / 32768.0
        # Prompt mínimo y dinámico con el nombre real del asistente (evita alucinaciones tipo OpenUltron #111)
        prompt = initial_prompt
        if prompt is None:
            name = (self.assistant_name or "Jarvis").strip()
            prompt = f"{name}. Comandos en español para Windows."

        # En clips cortos (<3.8 s, ej. wake words de 1 palabra como 'Cortana', 'CIRC', 'Ultrón') NO activar Silero VAD,
        # porque Silero recorta o borra por completo palabras aisladas de ~1.0 s.
        duration_sec = audio_int16.size / float(max(1, sample_rate))
        use_vad = bool(fast and duration_sec > 3.8)
        segments, _info = self._model.transcribe(
            audio_f32,
            language=self.language,
            beam_size=1 if fast else self.config.beam_size,
            vad_filter=use_vad,
            vad_parameters={"min_silence_duration_ms": 350, "speech_pad_ms": 400} if use_vad else None,
            initial_prompt=prompt,
            condition_on_previous_text=False,
        )
        text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        # Filtrar alucinaciones típicas de Whisper cuando solo hubo silencio o ruido leve
        low = text.lower().strip(" .!¡¿?,")
        hallucinations = (
            "subtítulos por la comunidad de amara",
            "subtitulos por la comunidad de amara",
            "subtítulos realizados por la comunidad de amara",
            "gracias por ver el video",
            "gracias por ver este video",
            "suscríbete al canal",
            "suscribete al canal",
            "suscríbase al canal",
            "amara.org",
        )
        if any(h in low for h in hallucinations):
            logger.debug("Descartada alucinación de silencio Whisper: '%s'", text)
            return ""
        return text

    def transcribe_wav(self, wav_path: str | Path) -> str:
        """Transcribe un archivo WAV local sin depender de PyAV/ffmpeg."""
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            channels = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())
        audio = np.frombuffer(raw, dtype=np.int16)
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1).astype(np.int16)
        if sr != 16000:
            from scipy.signal import resample_poly
            audio = resample_poly(audio.astype(np.float32), 16000, sr).astype(np.int16)
        return self.transcribe_pcm(audio, sample_rate=16000)
