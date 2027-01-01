"""Bus reactivo de audio en tiempo real (RMS + espectro FFT de 24 bandas + memoria compartida entre procesos).

Permite que el Mandala / Caleidoscopio Neural de Studio baile en sincronía exacta con:
- La voz TTS del asistente (Kokoro, Piper, Clonación, Edge) programada cuadro a cuadro a 30 Hz.
- El pulso sci-fi `ThinkingHeartbeat` mientras el modelo razona.
- Los tonos `play_chime` de activación/confirmación.
- La voz del usuario capturada por el micrófono (`record_command` y servicio 24/7).

Usa `multiprocessing.shared_memory` (stdlib, ~160 bytes en RAM, 0 disco) para sincronizar también
el proceso de voz 24/7 en segundo plano con la ventana gráfica de Studio.
"""

from __future__ import annotations

import atexit
import logging
import struct
import threading
import time
from multiprocessing import shared_memory
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

NUM_BANDS = 24
FPS_ENVELOPE = 30.0
SHM_NAME = "JarvisNeuralAudioBusV1"
# Layout binario compacto: double timestamp (8B) + float rms (4B) + byte source_id (1B) + 3B pad + 24 floats (96B) = 112 bytes
_SHM_FMT = "<dfB3x24f"
_SHM_SIZE = struct.calcsize(_SHM_FMT)
_FFT_SIZE = 512
_HANN_WIN = np.hanning(_FFT_SIZE).astype(np.float32)
_BIN_EDGES_CACHE: dict[int, np.ndarray] = {}

SOURCE_IDLE = 0
SOURCE_TTS = 1
SOURCE_MIC = 2
SOURCE_HEARTBEAT = 3
SOURCE_CHIME = 4

_SOURCE_NAMES = {
    SOURCE_IDLE: "idle",
    SOURCE_TTS: "tts",
    SOURCE_MIC: "mic",
    SOURCE_HEARTBEAT: "heartbeat",
    SOURCE_CHIME: "chime",
}
_NAME_TO_SOURCE = {v: k for k, v in _SOURCE_NAMES.items()}


def compute_spectrum_24(samples_f32: np.ndarray, sample_rate: int) -> tuple[float, np.ndarray]:
    """Extrae nivel RMS normalizado (0..1) y 24 bandas logarítmicas (70 Hz – 7500 Hz) con NumPy FFT."""
    if samples_f32.size < 32:
        return 0.0, np.zeros(NUM_BANDS, dtype=np.float32)

    seg = samples_f32.astype(np.float32, copy=False)
    rms = float(np.sqrt(np.mean(seg * seg)))
    # Ganancia suave tipo compresor para voz humana y pulsos sci-fi
    norm_rms = min(1.0, (rms * 4.2) ** 0.72)

    n_fft = _FFT_SIZE
    if seg.size >= n_fft:
        frame = seg[:n_fft]
    else:
        frame = np.pad(seg, (0, n_fft - seg.size))
    mag = np.abs(np.fft.rfft(frame * _HANN_WIN)) / (n_fft * 0.25)

    sr_key = max(4000, int(sample_rate))
    edges = _BIN_EDGES_CACHE.get(sr_key)
    if edges is None:
        n_bins = mag.size
        lo_bin = max(1, int(65.0 * n_fft / sr_key))
        hi_bin = min(n_bins - 1, int(7200.0 * n_fft / sr_key))
        if hi_bin <= lo_bin + 4:
            hi_bin = n_bins - 1
            lo_bin = 1
        edges = np.geomspace(lo_bin, hi_bin, NUM_BANDS + 1).astype(int)
        _BIN_EDGES_CACHE[sr_key] = edges
    bands = np.zeros(NUM_BANDS, dtype=np.float32)
    for b in range(NUM_BANDS):
        i0 = edges[b]
        i1 = max(i0 + 1, edges[b + 1])
        val = float(np.mean(mag[i0:i1]))
        # Realce perceptual de agudos suaves para que el ecualizador circular sea equilibrado
        tilt = 1.0 + 0.045 * b
        bands[b] = min(1.0, (val * 5.8 * tilt) ** 0.68)

    return norm_rms, bands


class AudioReactiveBus:
    """ Mantiene la envolvente y espectro en vivo para el renderizador a 30-60 FPS."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sched_start: float = 0.0
        self._sched_fps: float = FPS_ENVELOPE
        self._sched_rms: Optional[np.ndarray] = None
        self._sched_bands: Optional[np.ndarray] = None
        self._sched_source: int = SOURCE_TTS

        self._live_ts: float = 0.0
        self._live_rms: float = 0.0
        self._live_bands: np.ndarray = np.zeros(NUM_BANDS, dtype=np.float32)
        self._live_source: int = SOURCE_IDLE

        self._smooth_rms: float = 0.0
        self._smooth_bands: np.ndarray = np.zeros(NUM_BANDS, dtype=np.float32)
        self._shm: Optional[shared_memory.SharedMemory] = None
        self._shm_owner: bool = False
        self._shm_lock = threading.Lock()
        self._shm_init_tried = False
        self._pub_gen: int = 0
        atexit.register(self.close)

    def close(self) -> None:
        with self._shm_lock:
            shm = self._shm
            owner = self._shm_owner
            self._shm = None
            self._shm_owner = False
        if shm is not None:
            try:
                shm.close()
            except Exception:
                pass
            if owner:
                try:
                    shm.unlink()
                except Exception:
                    pass

    def _get_shm(self) -> Optional[shared_memory.SharedMemory]:
        with self._shm_lock:
            if self._shm is not None:
                return self._shm
            if self._shm_init_tried:
                return None
            self._shm_init_tried = True
            try:
                self._shm = shared_memory.SharedMemory(name=SHM_NAME, create=True, size=_SHM_SIZE)
                self._shm_owner = True
            except FileExistsError:
                try:
                    self._shm = shared_memory.SharedMemory(name=SHM_NAME, create=False, size=_SHM_SIZE)
                    self._shm_owner = False
                except Exception:
                    self._shm = None
            except Exception:
                self._shm = None
            return self._shm

    def _write_shm(self, ts: float, rms: float, src_id: int, bands: np.ndarray) -> None:
        shm = self._get_shm()
        if shm is None:
            return
        try:
            b_list = [float(x) for x in bands[:NUM_BANDS]]
            struct.pack_into(_SHM_FMT, shm.buf, 0, float(ts), float(rms), int(src_id), *b_list)
        except Exception:
            pass

    def _read_shm(self) -> Optional[tuple[float, float, int, np.ndarray]]:
        shm = self._get_shm()
        if shm is None:
            return None
        try:
            unpacked = struct.unpack_from(_SHM_FMT, shm.buf, 0)
            ts = float(unpacked[0])
            rms = float(unpacked[1])
            src_id = int(unpacked[2])
            bands = np.array(unpacked[3:], dtype=np.float32)
            return ts, rms, src_id, bands
        except Exception:
            return None

    def schedule_playback_envelope(self, pcm: np.ndarray, sample_rate: int, source: str = "tts") -> None:
        """Precalcula los cuadros de 33ms de un bloque PCM justo antes de `sd.play(..., blocking=True)`."""
        if pcm is None or pcm.size < 64 or sample_rate <= 0:
            return
        arr = pcm.astype(np.float32)
        if pcm.dtype == np.int16 or float(np.max(np.abs(arr))) > 2.0:
            arr = arr / 32768.0

        hop = max(64, int(sample_rate / FPS_ENVELOPE))
        n_frames = max(1, (arr.size + hop - 1) // hop)
        rms_arr = np.zeros(n_frames, dtype=np.float32)
        bands_arr = np.zeros((n_frames, NUM_BANDS), dtype=np.float32)
        for i in range(n_frames):
            seg = arr[i * hop : (i + 1) * hop]
            r, b = compute_spectrum_24(seg, sample_rate)
            rms_arr[i] = r
            bands_arr[i] = b

        src_id = _NAME_TO_SOURCE.get(source, SOURCE_TTS)
        now = time.time()
        with self._lock:
            self._pub_gen += 1
            my_gen = self._pub_gen
            self._sched_start = now
            self._sched_fps = FPS_ENVELOPE
            self._sched_rms = rms_arr
            self._sched_bands = bands_arr
            self._sched_source = src_id
        # Publicar en tiempo real cada cuadro (30 Hz) en memoria compartida para que Studio mueva el Mandala
        # aunque la voz provenga del proceso 24/7 en segundo plano
        self._write_shm(now, float(rms_arr[0]), src_id, bands_arr[0])
        if n_frames > 1:
            def _shm_pump() -> None:
                step_sec = 1.0 / FPS_ENVELOPE
                for i in range(1, n_frames):
                    target_t = now + i * step_sec
                    rem = target_t - time.time()
                    if rem > 0:
                        time.sleep(rem)
                    with self._lock:
                        if self._pub_gen != my_gen or self._sched_rms is None:
                            return
                    self._write_shm(time.time(), float(rms_arr[i]), src_id, bands_arr[i])

            threading.Thread(target=_shm_pump, daemon=True, name="JarvisAudioSHMPump").start()

    def clear_playback(self) -> None:
        with self._lock:
            self._pub_gen += 1
            self._sched_rms = None
            self._sched_bands = None
        self._write_shm(0.0, 0.0, SOURCE_IDLE, np.zeros(NUM_BANDS, dtype=np.float32))

    def feed_live_chunk(self, chunk: np.ndarray, sample_rate: int, source: str = "mic") -> None:
        """Alimenta un fragmento corto en tiempo real (micrófono o pulso ThinkingHeartbeat)."""
        if chunk is None or chunk.size < 32:
            return
        arr = chunk.reshape(-1).astype(np.float32)
        if chunk.dtype == np.int16 or float(np.max(np.abs(arr))) > 2.0:
            arr = arr / 32768.0
        r, b = compute_spectrum_24(arr, sample_rate)
        src_id = _NAME_TO_SOURCE.get(source, SOURCE_MIC)
        now = time.time()
        with self._lock:
            self._live_ts = now
            self._live_rms = r
            self._live_bands = b
            self._live_source = src_id
        self._write_shm(now, r, src_id, b)

    def current_playback_rms(self) -> float:
        """Retorna el RMS instantáneo normalizado [0.0..1.0] del audio en reproducción (TTS/chime/heartbeat), o 0.0 si está en silencio."""
        now = time.time()
        with self._lock:
            if self._sched_rms is not None and self._sched_source in (SOURCE_TTS, SOURCE_CHIME, SOURCE_HEARTBEAT):
                idx = int((now - self._sched_start) * self._sched_fps)
                if 0 <= idx < len(self._sched_rms):
                    return float(self._sched_rms[idx])
            if (now - self._live_ts) < 0.22 and self._live_source in (SOURCE_TTS, SOURCE_CHIME, SOURCE_HEARTBEAT):
                return float(self._live_rms)
        return 0.0

    def sample_now(self) -> tuple[float, np.ndarray, str]:
        """Devuelve `(rms_suavizado, bandas_24_suavizadas, fuente)` para el frame actual de animación."""
        now = time.time()
        target_rms = 0.0
        target_bands = np.zeros(NUM_BANDS, dtype=np.float32)
        src_id = SOURCE_IDLE

        with self._lock:
            if self._sched_rms is not None and self._sched_bands is not None:
                idx = int((now - self._sched_start) * self._sched_fps)
                if 0 <= idx < len(self._sched_rms):
                    target_rms = float(self._sched_rms[idx])
                    target_bands = self._sched_bands[idx].copy()
                    src_id = self._sched_source
                    # Sincronizar también en SHM para procesos hermanos
                    self._write_shm(now, target_rms, src_id, target_bands)
                else:
                    self._sched_rms = None
                    self._sched_bands = None

            if src_id == SOURCE_IDLE and (now - self._live_ts) < 0.22:
                target_rms = self._live_rms
                target_bands = self._live_bands.copy()
                src_id = self._live_source

        # Si este proceso (Studio) está en silencio, revisar si el servicio de voz 24/7 está hablando/escuchando
        if src_id == SOURCE_IDLE:
            shm_data = self._read_shm()
            if shm_data is not None:
                ts, s_rms, s_src, s_bands = shm_data
                if (now - ts) < 0.24 and s_rms > 0.005:
                    target_rms = s_rms
                    target_bands = s_bands
                    src_id = s_src

        # Ataque rápido (0.52) y caída musical suave (0.20) como los visualizadores de Wallpaper Engine
        alpha_r = 0.54 if target_rms > self._smooth_rms else 0.20
        self._smooth_rms = self._smooth_rms + (target_rms - self._smooth_rms) * alpha_r

        higher = target_bands > self._smooth_bands
        self._smooth_bands = np.where(
            higher,
            self._smooth_bands + (target_bands - self._smooth_bands) * 0.55,
            self._smooth_bands * 0.80,
        ).astype(np.float32)

        return float(self._smooth_rms), self._smooth_bands.copy(), _SOURCE_NAMES.get(src_id, "idle")


AUDIO_BUS = AudioReactiveBus()
