"""Monitor de interrupción por voz en tiempo real (Barge-in) con protección contra falsas interrupciones.

Inspirado en `huggingface/speech-to-speech/api/openai_realtime/false_interruption.py`:
- Escucha el micrófono en paralelo mientras el asistente habla (`AgentState.SPEAKING`).
- Combina Silero VAD v6 ONNX + compuerta adaptativa contra el sangrado de altavoces
  (usando el RMS instantáneo de `AUDIO_BUS.current_playback_rms()`).
- Exige voz sostenida (`min_speech_ms`, por defecto 380 ms) tolerando a lo sumo 1 frame
  breve de caída: toses, golpes o respiraciones NO interrumpen al asistente.
- Al dispararse, guarda el pre-roll (`~700 ms`) en `captured_audio` para no perder las
  primeras palabras de la interrupción.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections import deque
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

from jarvis.ui.audio_reactive import AUDIO_BUS
from jarvis.voice.audio import compute_rms
from jarvis.voice.vad import SileroVADStream

logger = logging.getLogger(__name__)


class VoiceBargeInMonitor:
    """Detecta voz real del usuario durante la reproducción TTS y dispara interrupción limpia."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        input_device: Optional[int] = None,
        noise_floor: float = 280.0,
        speech_threshold: float = 0.72,
        min_speech_ms: int = 380,
        bleed_ratio: float = 1.65,
        frame_ms: int = 80,
        on_interrupt: Optional[Callable[[], None]] = None,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.input_device = input_device
        self.noise_floor = max(80.0, float(noise_floor))
        self.speech_threshold = max(0.35, min(0.98, float(speech_threshold)))
        self.min_speech_ms = max(160, int(min_speech_ms))
        self.bleed_ratio = max(1.0, float(bleed_ratio))
        self.frame_ms = max(20, int(frame_ms))
        self.on_interrupt = on_interrupt

        self._vad = SileroVADStream()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._pre_roll: deque[np.ndarray] = deque(maxlen=max(4, int(720 / self.frame_ms)))
        self._speech_ms = 0
        self._dip_frames = 0
        self.triggered = False
        self.captured_audio = np.zeros(0, dtype=np.int16)

    def reset(self) -> None:
        self._vad.reset()
        self._pre_roll.clear()
        self._speech_ms = 0
        self._dip_frames = 0
        self.triggered = False
        self.captured_audio = np.zeros(0, dtype=np.int16)

    def _dynamic_min_rms(self, playback_rms: float) -> float:
        pb_norm = max(0.0, min(1.0, float(playback_rms)))
        bleed_floor = pb_norm * 32768.0 * 0.14 * self.bleed_ratio
        return max(self.noise_floor * 1.9, 420.0, bleed_floor)

    def feed_frame(self, frame_int16: np.ndarray, playback_rms: Optional[float] = None) -> bool:
        """Evalúa un frame PCM16 de `frame_ms`. Retorna True una sola vez al confirmar barge-in."""
        if self.triggered:
            return False
        arr = np.asarray(frame_int16, dtype=np.int16).reshape(-1)
        if arr.size == 0:
            return False

        self._pre_roll.append(arr.copy())
        rms = compute_rms(arr)
        pb_rms = AUDIO_BUS.current_playback_rms() if playback_rms is None else float(playback_rms)
        min_rms = self._dynamic_min_rms(pb_rms)

        prob = self._vad.process_pcm16(arr, sample_rate=self.sample_rate)
        if prob >= 0.0:
            is_speech = (prob >= self.speech_threshold) and (rms >= min_rms)
        else:
            is_speech = rms >= max(min_rms * 1.35, 950.0)

        if is_speech:
            self._speech_ms += self.frame_ms
            self._dip_frames = 0
        else:
            # Tolera 1 breve frame de caída (ej. consonante sorda), resetea ante silencios reales
            if self._speech_ms > 0 and self._dip_frames == 0:
                self._dip_frames = 1
            else:
                self._speech_ms = 0
                self._dip_frames = 0

        if self._speech_ms >= self.min_speech_ms:
            self.triggered = True
            self.captured_audio = (
                np.concatenate(list(self._pre_roll)).astype(np.int16)
                if self._pre_roll
                else arr.copy()
            )
            if self.on_interrupt is not None:
                try:
                    self.on_interrupt()
                except Exception as exc:
                    logger.debug("Error en callback on_interrupt: %s", exc)
            return True
        return False

    def _run_loop(self) -> None:
        blocksize = max(160, int(self.sample_rate * self.frame_ms / 1000))
        audio_q: "queue.Queue[np.ndarray]" = queue.Queue()

        def _cb(indata, _frames, _time_info, _status) -> None:
            if not self._stop_ev.is_set():
                audio_q.put(indata[:, 0].copy())

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=blocksize,
                device=self.input_device,
                callback=_cb,
            ):
                while not self._stop_ev.is_set() and not self.triggered:
                    try:
                        frame = audio_q.get(timeout=0.12)
                    except queue.Empty:
                        continue
                    if self.feed_frame(frame):
                        break
        except Exception as exc:
            logger.debug("Monitor de barge-in no disponible: %s", exc)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self.reset()
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._run_loop, name="JarvisBargeIn", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_ev.set()
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.45)
