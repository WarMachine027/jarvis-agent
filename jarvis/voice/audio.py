"""Utilidades de captura de micrófono, detección de silencio (VAD por energía) y reproducción de audio."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Optional

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)


def list_audio_devices() -> dict[str, list[dict]]:
    """Lista los dispositivos de entrada y salida de audio disponibles en Windows."""
    devices = sd.query_devices()
    default_in, default_out = sd.default.device
    inputs = []
    outputs = []
    for idx, dev in enumerate(devices):
        info = {
            "index": idx,
            "name": dev["name"],
            "default_samplerate": dev["default_samplerate"],
            "max_input_channels": dev["max_input_channels"],
            "max_output_channels": dev["max_output_channels"],
        }
        if dev["max_input_channels"] > 0:
            info["is_default"] = idx == default_in
            inputs.append(info)
        if dev["max_output_channels"] > 0:
            info["is_default"] = idx == default_out
            outputs.append(info)
    return {"inputs": inputs, "outputs": outputs}


def compute_rms(samples_int16: np.ndarray) -> float:
    """Calcula la energía RMS de un bloque PCM int16."""
    if samples_int16.size == 0:
        return 0.0
    arr = samples_int16.astype(np.float32)
    return float(np.sqrt(np.mean(arr * arr)))


def play_chime(kind: str = "wake", output_device: Optional[int] = None, volume: float = 0.55) -> None:
    """Reproduce un tono claro y agradable para indicar inicio/fin de escucha o confirmación.

    Incluye un breve silencio inicial de 120 ms para despertar auriculares inalámbricos/Bluetooth
    antes de la primera nota y evitar que el inicio del tono se recorte.
    """
    sr = 22050
    vol = max(0.1, min(1.0, float(volume)))
    try:
        if kind == "wake":
            # Ascendente brillante: "Ya te escucho, puedes hablar" (C5 -> G5)
            tones = [(523.25, 0.11), (783.99, 0.17)]
        elif kind == "done":
            # Descendente suave: "Terminé de escucharte, procesando" (G5 -> D5)
            tones = [(783.99, 0.09), (587.33, 0.15)]
        elif kind == "confirm":
            # Doble alerta clara: "Confirma o cancela" (A5 x2)
            tones = [(880.0, 0.11), (880.0, 0.13)]
        elif kind == "error":
            tones = [(311.13, 0.14), (233.08, 0.20)]
        else:
            tones = [(660.0, 0.11)]

        # 120 ms de activación previa para auriculares inalámbricos (ej. Corsair Wireless)
        chunks = [np.zeros(int(sr * 0.12), dtype=np.float32)]
        for freq, dur in tones:
            t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
            # Fundamental + 2do armónico suave para sonar como timbre agradable y nítido
            wave = 0.82 * np.sin(2.0 * np.pi * freq * t) + 0.18 * np.sin(2.0 * np.pi * (freq * 2.0) * t)
            fade_in = min(int(sr * 0.012), len(wave) // 4)
            fade_out = min(int(sr * 0.035), len(wave) // 2)
            if fade_in > 0:
                wave[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
            if fade_out > 0:
                wave[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
            chunks.append(wave * vol)
            chunks.append(np.zeros(int(sr * 0.025), dtype=np.float32))
        # Cola breve para que Windows no corte la nota final
        chunks.append(np.zeros(int(sr * 0.05), dtype=np.float32))

        audio = np.concatenate(chunks)
        sd.play(audio, samplerate=sr, device=output_device, blocking=True)
    except Exception as exc:
        logger.debug("No se pudo reproducir tono %s: %s", kind, exc)


class ThinkingHeartbeat:
    """Reproduce en bucle un sonido ambiental grave mientras el agente piensa o ejecuta una tarea.

    Usa `jarvis/voice/assets/thinking_loop.wav` (segmento grave del pulso sci-fi 100% local);
    si el archivo no existe, usa un latido grave sintetizado como respaldo.
    """

    def __init__(
        self,
        output_device: Optional[int] = None,
        volume: float = 0.32,
        interval_sec: float = 1.25,
        sound_path: Optional[str] = None,
    ) -> None:
        from pathlib import Path

        self.output_device = output_device
        self.volume = max(0.05, min(0.95, float(volume)))
        self.interval_sec = max(0.7, float(interval_sec))
        self.sound_path = Path(sound_path) if sound_path else (Path(__file__).resolve().parent / "assets" / "thinking_loop.wav")
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._sr = 22050
        self._pulse = self._load_loop_buffer()

    def _load_loop_buffer(self) -> np.ndarray:
        """Carga el loop WAV local si existe; si no, genera el latido sintetizado."""
        import wave

        if self.sound_path and self.sound_path.exists():
            try:
                with wave.open(str(self.sound_path), "rb") as wf:
                    sr = wf.getframerate()
                    ch = wf.getnchannels()
                    sw = wf.getsampwidth()
                    raw = wf.readframes(wf.getnframes())
                if sw == 2:
                    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                elif sw == 1:
                    data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                else:
                    raise ValueError(f"Ancho de muestra no soportado: {sw}")
                if ch > 1:
                    data = data.reshape(-1, ch).mean(axis=1)
                if data.size > 0:
                    self._sr = sr
                    return (data * self.volume).astype(np.float32)
            except Exception as exc:
                logger.warning("No se pudo cargar %s (%s); usando latido sintetizado.", self.sound_path, exc)
        return self._build_heartbeat_buffer()

    def _build_heartbeat_buffer(self) -> np.ndarray:
        """Respaldo sintetizado: doble pulso grave tipo 'lub-dub' (~54-62 Hz) suave y sin chasquidos."""
        sr = self._sr

        def _thump(freq_start: float, freq_end: float, dur_sec: float, gain: float) -> np.ndarray:
            n = int(sr * dur_sec)
            t = np.linspace(0.0, dur_sec, n, endpoint=False, dtype=np.float32)
            freqs = np.linspace(freq_start, freq_end, n, dtype=np.float32)
            phase = 2.0 * np.pi * np.cumsum(freqs) / sr
            wave = 0.78 * np.sin(phase) + 0.22 * np.sin(phase * 0.5)
            attack = max(1, int(sr * 0.018))
            env = np.exp(-t * 14.0).astype(np.float32)
            env[:attack] *= np.linspace(0.0, 1.0, attack, dtype=np.float32)
            fade_out = max(1, int(sr * 0.025))
            env[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
            return wave * env * gain

        lub = _thump(68.0, 44.0, 0.20, gain=1.0)
        gap_inner = np.zeros(int(sr * 0.14), dtype=np.float32)
        dub = _thump(58.0, 38.0, 0.17, gain=0.68)
        tail = np.zeros(max(1, int(sr * max(0.25, self.interval_sec - 0.51))), dtype=np.float32)
        buf = np.concatenate([lub, gap_inner, dub, tail])
        return (buf * self.volume).astype(np.float32)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, name="JarvisThinkingHeartbeat", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop_evt.set()
            t = self._thread
            self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=0.35)

    def _loop(self) -> None:
        sr = self._sr
        block = 1024
        fade_samples = int(sr * 0.10)
        written = 0
        try:
            with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", device=self.output_device) as stream:
                buf = self._pulse
                idx = 0
                n = len(buf)
                while not self._stop_evt.is_set():
                    end = idx + block
                    if end <= n:
                        chunk = buf[idx:end].copy()
                        idx = end if end < n else 0
                    else:
                        part1 = buf[idx:]
                        rem = block - len(part1)
                        chunk = np.concatenate([part1, buf[:rem]]).copy()
                        idx = rem % n
                    if written < fade_samples:
                        ramp = np.clip((np.arange(len(chunk)) + written) / float(fade_samples), 0.0, 1.0).astype(np.float32)
                        chunk *= ramp
                    written += len(chunk)
                    stream.write(chunk.reshape(-1, 1))
        except Exception as exc:
            logger.debug("Heartbeat de pensamiento no disponible: %s", exc)


def record_command(
    sample_rate: int = 16000,
    input_device: Optional[int] = None,
    rms_threshold: float = 320.0,
    silence_duration_sec: float = 1.4,
    max_duration_sec: float = 18.0,
    initial_wait_sec: float = 6.0,
    stop_event: Optional[threading.Event] = None,
) -> np.ndarray:
    """Graba un comando de voz desde el micrófono hasta detectar silencio sostenido.

    Retorna un array numpy int16 mono a 16 kHz.
    """
    frame_ms = 80
    frame_samples = int(sample_rate * frame_ms / 1000)
    audio_q: queue.Queue[np.ndarray] = queue.Queue()

    def _cb(indata, frames, time_info, status):
        if status:
            logger.debug("Audio input status: %s", status)
        audio_q.put(indata[:, 0].copy())

    collected: list[np.ndarray] = []
    pre_roll: list[np.ndarray] = []
    pre_roll_max = 6  # ~480 ms previos al inicio de la voz para no cortar la primera sílaba

    speech_started = False
    silence_frames = 0
    silence_frames_needed = max(1, int(silence_duration_sec * 1000 / frame_ms))
    start_time = time.monotonic()

    with sd.InputStream(
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
        blocksize=frame_samples,
        device=input_device,
        callback=_cb,
    ):
        while True:
            if stop_event and stop_event.is_set():
                break

            elapsed = time.monotonic() - start_time
            if elapsed >= max_duration_sec:
                break
            if not speech_started and elapsed >= initial_wait_sec:
                break

            try:
                frame = audio_q.get(timeout=0.25)
            except queue.Empty:
                continue

            rms = compute_rms(frame)
            if not speech_started:
                pre_roll.append(frame)
                if len(pre_roll) > pre_roll_max:
                    pre_roll.pop(0)
                if rms >= rms_threshold:
                    speech_started = True
                    collected.extend(pre_roll)
                    silence_frames = 0
            else:
                collected.append(frame)
                if rms < rms_threshold * 0.85:
                    silence_frames += 1
                    if silence_frames >= silence_frames_needed:
                        break
                else:
                    silence_frames = 0

    if not collected:
        return np.zeros(0, dtype=np.int16)
    return np.concatenate(collected).astype(np.int16)
