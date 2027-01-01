"""Nivelador streaming de volumen RMS para voz TTS con limitador de pico real (-1 dBFS).

Inspirado en `huggingface/speech-to-speech/TTS/leveler.py`, adaptado a cualquier tasa
de muestreo (22.05 / 24 / 40 / 48 kHz) en NumPy puro para unificar la sonoridad entre
RVC v2, Kokoro, Piper, Edge y XTTS sin clipping ni amplificación de ruido de fondo.
"""

from __future__ import annotations

import math

import numpy as np


def _db_to_lin(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def _soft_peak_limit(wav: np.ndarray, ceiling: float, knee_start: float = 0.80) -> np.ndarray:
    """Limitador soft-knee transparente que evita saturación digital garantizando |x| <= ceiling."""
    out = np.asarray(wav, dtype=np.float32)
    abs_x = np.abs(out)
    if float(np.max(abs_x)) <= knee_start:
        return out
    headroom = max(1e-4, ceiling - knee_start)
    over = np.maximum(0.0, abs_x - knee_start)
    compressed = knee_start + headroom * np.tanh(over / headroom)
    return np.where(abs_x > knee_start, np.sign(out) * compressed, out).astype(np.float32)


class SpeechLeveler:
    """Mantiene una sonoridad RMS consistente entre frases de un mismo turno."""

    def __init__(
        self,
        target_dbfs: float = -16.0,
        *,
        max_gain_db: float = 9.0,
        min_gain_db: float = -9.0,
        ceiling_dbfs: float = -1.0,
        active_floor_dbfs: float = -45.0,
        smoothing: float = 0.35,
    ) -> None:
        self.target_lin = _db_to_lin(float(target_dbfs))
        self.max_gain = _db_to_lin(float(max_gain_db))
        self.min_gain = _db_to_lin(float(min_gain_db))
        self.ceiling = _db_to_lin(float(ceiling_dbfs))
        self.active_floor = _db_to_lin(float(active_floor_dbfs))
        self.smoothing = max(0.05, min(1.0, float(smoothing)))
        self._current_gain = 1.0

    def reset(self) -> None:
        self._current_gain = 1.0

    def process(self, wav_f32: np.ndarray, sr: int) -> np.ndarray:
        """Nivela un bloque de voz float32 mono y garantiza |out| <= ceiling sin NaN/Inf."""
        x = np.asarray(wav_f32, dtype=np.float32)
        if x.size == 0:
            return x
        if not np.all(np.isfinite(x)):
            x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)

        # Medir RMS SOLO en frames activos (evita que silencios iniciales/finales inflen la ganancia)
        hop = max(64, int(sr * 0.02))  # 20 ms
        n_frames = x.size // hop
        if n_frames >= 2:
            framed = x[: n_frames * hop].reshape(n_frames, hop)
            frame_rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
            active = frame_rms >= self.active_floor
            if np.any(active):
                active_rms = float(np.sqrt(np.mean(frame_rms[active] ** 2) + 1e-12))
            else:
                return _soft_peak_limit(x, self.ceiling, knee_start=min(0.80, self.ceiling * 0.88))
        else:
            active_rms = float(np.sqrt(np.mean(x * x) + 1e-12))
            if active_rms < self.active_floor:
                return _soft_peak_limit(x, self.ceiling, knee_start=min(0.80, self.ceiling * 0.88))

        raw_gain = self.target_lin / max(active_rms, 1e-6)
        target_gain = max(self.min_gain, min(self.max_gain, raw_gain))
        prev_gain = self._current_gain
        blended_gain = prev_gain + self.smoothing * (target_gain - prev_gain)
        self._current_gain = blended_gain

        # Rampa suave en los primeros 15 ms para evitar clics si cambia la ganancia entre frases
        ramp_n = min(x.size, max(32, int(sr * 0.015)))
        if abs(blended_gain - prev_gain) > 1e-3 and ramp_n > 1:
            out = x.copy()
            ramp = np.linspace(prev_gain, blended_gain, ramp_n, dtype=np.float32)
            out[:ramp_n] *= ramp
            out[ramp_n:] *= blended_gain
        else:
            out = x * blended_gain

        knee = min(0.80, self.ceiling * 0.88)
        out = _soft_peak_limit(out, self.ceiling, knee_start=knee)
        return np.clip(out, -self.ceiling, self.ceiling).astype(np.float32)


def level_speech_f32(
    wav_f32: np.ndarray,
    sr: int,
    target_dbfs: float = -16.0,
    *,
    max_gain_db: float = 9.0,
    min_gain_db: float = -9.0,
    ceiling_dbfs: float = -1.0,
) -> np.ndarray:
    """Helper sin estado para nivelar un clip completo de voz TTS."""
    if wav_f32.size == 0 or not math.isfinite(target_dbfs):
        return np.asarray(wav_f32, dtype=np.float32)
    lv = SpeechLeveler(
        target_dbfs=target_dbfs,
        max_gain_db=max_gain_db,
        min_gain_db=min_gain_db,
        ceiling_dbfs=ceiling_dbfs,
        smoothing=1.0,
    )
    return lv.process(wav_f32, sr)
