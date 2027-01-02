"""Utilidades de captura de micrófono, detección de silencio (VAD por energía) y reproducción de audio."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Optional

import numpy as np
import sounddevice as sd

from jarvis.ui.audio_reactive import AUDIO_BUS

logger = logging.getLogger(__name__)

# Lock compartido entre play_chime() y LocalTTS._play_pcm24k() para evitar colisiones en PortAudio
PLAYBACK_LOCK = threading.RLock()


def list_audio_devices() -> dict[str, list[dict]]:
    """Lista los dispositivos de entrada y salida de audio disponibles en Windows."""
    try:
        devices = sd.query_devices()
        default_in, default_out = sd.default.device
    except Exception as exc:
        logger.debug("No se pudieron consultar los dispositivos de audio: %s", exc)
        return {"inputs": [], "outputs": []}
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

        audio = np.concatenate(chunks).astype(np.float32, copy=False)
        with PLAYBACK_LOCK:
            AUDIO_BUS.schedule_playback_envelope(audio, sr, source="chime")
            try:
                with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", device=output_device) as stream:
                    stream.write(audio.reshape(-1, 1))
            finally:
                AUDIO_BUS.clear_playback()
    except Exception as exc:
        logger.debug("No se pudo reproducir tono %s: %s", kind, exc)


class ThinkingHeartbeat:
    """Reproduce en bucle un pulso sci-fi algorítmico 100% procedural (0 KB en disco, mínima RAM).

    Inspirado en un sonar/interfaz futurista, ligeramente menos grave y a velocidad 1.25×,
    sintetizado con NumPy al vuelo (~130 KB en memoria, sin archivos de audio externos).
    """

    def __init__(
        self,
        output_device: Optional[int] = None,
        volume: float = 0.32,
        speed: float = 1.25,
    ) -> None:
        self.output_device = output_device
        self.volume = max(0.05, min(0.95, float(volume)))
        self.speed = max(0.5, min(2.5, float(speed)))
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._sr = 22050
        self._pulse = self._build_scifi_pulse_buffer()

    def _build_scifi_pulse_buffer(self) -> np.ndarray:
        """Sintetiza un pulso ambiental futurista (cálido-grave, velocidad 1.25×) con eco suave."""
        sr = self._sr
        # Duración de un ciclo completo escalada por velocidad (a 1.25x ≈ 1.48 s por pulso)
        cycle_sec = 1.85 / self.speed
        n_total = max(1, int(sr * cycle_sec))
        t = np.linspace(0.0, cycle_sec, n_total, endpoint=False, dtype=np.float32)

        def _synth_ping(offset_sec: float, f0: float, f1: float, dur: float, amp: float) -> np.ndarray:
            out = np.zeros(n_total, dtype=np.float32)
            s_idx = int(offset_sec * sr)
            length = min(int(dur * sr), n_total - s_idx)
            if length <= 0:
                return out
            lt = np.linspace(0.0, dur, length, endpoint=False, dtype=np.float32)
            # Deslizamiento suave descendente (un poco menos grave: ~165-115 Hz + sub armónico ~82 Hz)
            freq_curve = f0 * ((f1 / f0) ** (lt / max(dur, 1e-4)))
            phase = 2.0 * np.pi * np.cumsum(freq_curve) / sr
            # Fundamental + sub suave + toque armónico vítreo sutil (textura UI sci-fi)
            sig = (
                0.62 * np.sin(phase)
                + 0.28 * np.sin(phase * 0.5)
                + 0.14 * np.sin(phase * 2.0 + 0.3) * np.exp(-lt * 9.0)
                + 0.06 * np.sin(phase * 3.01) * np.exp(-lt * 14.0)
            )
            # Envolvente de ataque blando + caída exponencial musical
            attack = max(1, int(sr * 0.028))
            env = np.exp(-lt * (5.2 * self.speed)).astype(np.float32)
            env[:attack] *= np.linspace(0.0, 1.0, attack, dtype=np.float32) ** 1.4
            fade_out = max(1, int(sr * 0.06))
            env[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
            out[s_idx : s_idx + length] = sig * env * amp
            return out

        # Doble pulso tipo eco resonante sci-fi
        buf = (
            _synth_ping(0.02, 168.0, 112.0, 0.68 / self.speed, amp=0.92)
            + _synth_ping(0.28 / self.speed, 134.0, 96.0, 0.72 / self.speed, amp=0.44)
            + _synth_ping(0.62 / self.speed, 198.0, 146.0, 0.55 / self.speed, amp=0.22)
        )
        # Cama sub-armónica muy sutil ajustada a un número entero de ciclos (evita salto de fase en el bucle)
        sub_hz = round(78.0 * cycle_sec) / cycle_sec
        sub_bed = 0.08 * np.sin(2.0 * np.pi * sub_hz * t) * (0.6 + 0.4 * np.sin(2.0 * np.pi * (t / cycle_sec)))
        buf = buf + sub_bed.astype(np.float32)

        # Normalización suave (el volumen se aplica dinámicamente en _loop para responder en vivo)
        peak = float(np.max(np.abs(buf)))
        if peak > 1e-5:
            buf = buf * (0.72 / peak)

        # Micro-crossfade de cierre truncando la cola superpuesta (elimina doble eco de 40 ms)
        xf = min(int(sr * 0.04), n_total // 8)
        if xf > 0 and n_total > xf * 2:
            ramp = np.linspace(0.0, 1.0, xf, dtype=np.float32)
            buf[:xf] = buf[:xf] * ramp + buf[-xf:] * (1.0 - ramp)
            buf = buf[:-xf]

        return buf.astype(np.float32)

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
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=0.8)

    def _loop(self) -> None:
        sr = self._sr
        block = 1024
        fade_samples = int(sr * 0.08)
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
                    # Aplicar volumen en vivo (sin necesidad de recrear el buffer)
                    chunk = chunk * max(0.05, min(0.95, float(self.volume)))
                    written += len(chunk)
                    AUDIO_BUS.feed_live_chunk(chunk, sr, source="heartbeat")
                    stream.write(chunk.reshape(-1, 1))
                # Fade-out de 25 ms al detener para eliminar el clic/pop abrupto
                fo = min(int(sr * 0.025), block)
                if fo > 0:
                    tail = buf[idx : idx + fo]
                    if len(tail) < fo:
                        tail = np.concatenate([tail, buf[: fo - len(tail)]])
                    tail = (tail * max(0.05, min(0.95, float(self.volume))) * np.linspace(1.0, 0.0, fo, dtype=np.float32)).astype(np.float32)
                    stream.write(tail.reshape(-1, 1))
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
    use_silero_vad: bool = True,
    initial_audio: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Graba un comando de voz desde el micrófono hasta detectar silencio sostenido.

    Usa Silero VAD v6 ONNX (de `faster-whisper`) cuando está disponible para filtrar
    ruidos/ventiladores/clics y detectar fin de turno inteligente. Si se pasa
    `initial_audio` (ej. desde una interrupción barge-in), continúa la grabación sin
    perder las primeras palabras.

    Retorna un array numpy int16 mono a `sample_rate`.
    """
    frame_ms = 80
    frame_samples = int(sample_rate * frame_ms / 1000)
    audio_q: queue.Queue[np.ndarray] = queue.Queue()

    def _cb(indata, frames, time_info, status):
        if status:
            logger.debug("Audio input status: %s", status)
        # No ejecutar FFT ni IPC de SharedMemory dentro del hilo RT de PortAudio
        audio_q.put(indata[:, 0].copy())

    vad_stream = None
    if use_silero_vad:
        try:
            from jarvis.voice.vad import SileroVADStream

            cand = SileroVADStream()
            if cand.available:
                vad_stream = cand
        except Exception:
            vad_stream = None

    collected: list[np.ndarray] = []
    pre_roll: list[np.ndarray] = []
    pre_roll_max = 6  # ~480 ms previos al inicio de la voz para no cortar la primera sílaba

    speech_started = False
    speech_frames_count = 0
    if initial_audio is not None and np.asarray(initial_audio).size > 0:
        seed = np.asarray(initial_audio, dtype=np.int16).reshape(-1)
        collected.append(seed)
        speech_started = True
        speech_frames_count = max(1, seed.size // max(1, frame_samples))

    silence_frames = 0
    silence_frames_needed = max(1, int(silence_duration_sec * 1000 / frame_ms))
    # Fin temprano inteligente estilo OpenUltron / Smart Turn: órdenes cortas y claras terminan antes
    fast_end_frames = min(silence_frames_needed, max(10, int(950 / frame_ms)))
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

            AUDIO_BUS.feed_live_chunk(frame, sample_rate, source="mic")
            rms = compute_rms(frame)
            if vad_stream is not None:
                vad_prob = vad_stream.process_pcm16(frame, sample_rate=sample_rate)
            else:
                vad_prob = -1.0

            if vad_prob >= 0.0:
                is_voice_start = (vad_prob >= 0.48 and rms >= rms_threshold * 0.45) or (rms >= rms_threshold * 2.8)
                # Confiar en Silero VAD para cerrar el turno en entornos ruidosos (evita grabar 20+ s de ruido de fondo)
                is_voice_cont = (vad_prob >= 0.35 and rms >= rms_threshold * 0.30) or (vad_prob >= 0.62)
            else:
                is_voice_start = rms >= rms_threshold
                is_voice_cont = rms >= rms_threshold * 0.85

            if not speech_started:
                pre_roll.append(frame)
                if len(pre_roll) > pre_roll_max:
                    pre_roll.pop(0)
                if is_voice_start:
                    speech_started = True
                    speech_frames_count = 1
                    collected.extend(pre_roll)
                    silence_frames = 0
            else:
                collected.append(frame)
                if not is_voice_cont:
                    silence_frames += 1
                    effective_needed = fast_end_frames if 5 <= speech_frames_count <= 28 else silence_frames_needed
                    if silence_frames >= effective_needed:
                        break
                else:
                    speech_frames_count += 1
                    silence_frames = 0

    if not collected:
        return np.zeros(0, dtype=np.int16)
    return np.concatenate(collected).astype(np.int16)
