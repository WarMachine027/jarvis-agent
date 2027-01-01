"""Detector neural de actividad de voz (Silero VAD v6 ONNX) en streaming para CPU.

Reutiliza el modelo `silero_vad_v6.onnx` ya incluido dentro de `faster-whisper`
(0 descargas adicionales, 0 dependencias extra, 0 MB VRAM, ~1 ms por chunk de 32 ms).
Inspirado en la arquitectura de `huggingface/speech-to-speech`.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import numpy as np

logger = logging.getLogger(__name__)

_SHARED_LOCK = threading.Lock()
_SHARED_SESSION: Any = None
_SHARED_LOAD_FAILED = False


def _load_silero_session() -> Any:
    """Carga una sola vez la sesión ONNX compartida de Silero VAD v6."""
    global _SHARED_SESSION, _SHARED_LOAD_FAILED
    with _SHARED_LOCK:
        if _SHARED_SESSION is not None:
            return _SHARED_SESSION
        if _SHARED_LOAD_FAILED:
            return None
        try:
            from faster_whisper.vad import get_vad_model

            vad_wrapper = get_vad_model()
            sess = getattr(vad_wrapper, "session", None)
            if sess is None:
                raise RuntimeError("SileroVADModel no expone 'session' ONNX.")
            _SHARED_SESSION = sess
            logger.debug("Silero VAD v6 ONNX cargado desde faster-whisper (0 MB VRAM).")
            return _SHARED_SESSION
        except Exception as exc:
            _SHARED_LOAD_FAILED = True
            logger.debug("Silero VAD ONNX no disponible (%s); usando respaldo por RMS.", exc)
            return None


def _resample_to_16k(audio_f32: np.ndarray, sample_rate: int) -> np.ndarray:
    """Remuestrea de forma ligera a 16 kHz mono usando interpolación lineal si hace falta."""
    if sample_rate == 16000 or audio_f32.size == 0:
        return audio_f32
    new_len = max(1, int(round(audio_f32.size * 16000.0 / float(sample_rate))))
    x_old = np.linspace(0.0, 1.0, audio_f32.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, audio_f32).astype(np.float32)


class SileroVADStream:
    """Estado streaming por sesión para Silero VAD v6 ONNX (ventanas de 512 muestras / 32 ms @ 16 kHz)."""

    WINDOW_SAMPLES = 512
    CONTEXT_SAMPLES = 64

    def __init__(self) -> None:
        self._session = _load_silero_session()
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self.CONTEXT_SAMPLES), dtype=np.float32)
        self._residual = np.zeros(0, dtype=np.float32)

    @property
    def available(self) -> bool:
        return self._session is not None

    def reset(self) -> None:
        """Reinicia el estado LSTM y buffers entre turnos."""
        self._h.fill(0.0)
        self._c.fill(0.0)
        self._context.fill(0.0)
        self._residual = np.zeros(0, dtype=np.float32)

    def _run_window(self, window_512: np.ndarray) -> float:
        w = window_512.reshape(1, self.WINDOW_SAMPLES).astype(np.float32, copy=False)
        inp = np.concatenate([self._context, w], axis=1)  # (1, 576)
        with _SHARED_LOCK:
            out, hn, cn = self._session.run(
                None,
                {"input": inp, "h": self._h, "c": self._c},
            )
        self._h = hn
        self._c = cn
        self._context = w[:, -self.CONTEXT_SAMPLES:].copy()
        prob = float(np.asarray(out).reshape(-1)[0])
        return max(0.0, min(1.0, prob))

    def process_pcm16(self, frame_int16: np.ndarray, sample_rate: int = 16000) -> float:
        """Procesa un chunk PCM16 mono y retorna la probabilidad máxima de voz [0.0, 1.0].

        Retorna `-1.0` si Silero VAD no está disponible para que el llamador use respaldo RMS.
        """
        if self._session is None:
            return -1.0
        arr = np.asarray(frame_int16)
        if arr.size == 0:
            return 0.0
        f32 = arr.reshape(-1).astype(np.float32) / 32768.0
        if sample_rate != 16000:
            f32 = _resample_to_16k(f32, sample_rate)
        if self._residual.size > 0:
            buf = np.concatenate([self._residual, f32])
        else:
            buf = f32
        n_wins = buf.size // self.WINDOW_SAMPLES
        if n_wins <= 0:
            self._residual = buf
            return 0.0
        max_prob = 0.0
        for i in range(n_wins):
            start = i * self.WINDOW_SAMPLES
            p = self._run_window(buf[start : start + self.WINDOW_SAMPLES])
            if p > max_prob:
                max_prob = p
        self._residual = buf[n_wins * self.WINDOW_SAMPLES :]
        return max_prob

    def has_speech(
        self,
        audio_int16: np.ndarray,
        sample_rate: int = 16000,
        threshold: float = 0.45,
    ) -> Optional[bool]:
        """Comprobación rápida sin afectar el estado previo (útil para clips completos)."""
        if self._session is None:
            return None
        tmp = SileroVADStream()
        p = tmp.process_pcm16(audio_int16, sample_rate=sample_rate)
        if p < 0.0:
            return None
        return p >= float(threshold)
