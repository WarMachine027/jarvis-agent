"""Pruebas de verificación del pipeline de voz 100% local: Micrófono, Piper TTS, faster-whisper STT y Wake Word."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from scipy.signal import resample_poly

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.config import load_config
from jarvis.core.state import StateManager
from jarvis.voice.audio import compute_rms, list_audio_devices
from jarvis.voice.stt import LocalSTT
from jarvis.voice.tts import LocalTTS
from jarvis.voice.wakeword import WakeWordDetector, extract_wake_command


def run_tests() -> tuple[bool, list[str]]:
    cfg = load_config()
    notes: list[str] = []
    ok = True

    print("=== [1/4] Verificando dispositivos de audio y micrófono real ===")
    devs = list_audio_devices()
    print(f"Micrófonos detectados: {len(devs['inputs'])}, Salidas detectadas: {len(devs['outputs'])}")
    for d in devs["inputs"]:
        if d.get("is_default"):
            print(f"  Mic predeterminado: [{d['index']}] {d['name']}")
    if not devs["inputs"]:
        ok = False
        notes.append("FAIL: No se detectó ningún micrófono en Windows.")
    else:
        try:
            rec = sd.rec(int(cfg.voice.sample_rate * 0.5), samplerate=cfg.voice.sample_rate, channels=1, dtype="int16")
            sd.wait()
            rms = compute_rms(rec[:, 0])
            print(f"  Captura real de 0.5s OK (RMS ambiente: {rms:.1f})")
            notes.append(f"PASS: Micrófono operativo (RMS ambiente={rms:.1f})")
        except Exception as exc:
            ok = False
            notes.append(f"FAIL: Error accediendo al micrófono: {exc}")

    print("\n=== [2/4] Verificando Piper TTS local en español ===")
    tts = LocalTTS(
        config=cfg.voice.tts,
        model_path=cfg.resolve_path(cfg.voice.tts.voice_model),
        config_path=cfg.resolve_path(cfg.voice.tts.voice_config),
    )
    phrase = "Jarvis, abre Spotify y busca música relajante para trabajar."
    t0 = time.monotonic()
    pcm, sr = tts.synthesize_pcm(phrase)
    dt_tts = time.monotonic() - t0
    dur_sec = pcm.size / sr if sr else 0.0
    print(f"  Piper TTS sintetizó {dur_sec:.2f}s de audio ({sr} Hz) en {dt_tts:.2f}s")
    if pcm.size == 0 or dur_sec < 1.0:
        ok = False
        notes.append("FAIL: Piper TTS generó audio vacío o demasiado corto.")
    else:
        notes.append(f"PASS: Piper TTS español ({dur_sec:.2f}s audio en {dt_tts:.2f}s)")

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "test_es.wav"
        tts.synthesize_to_wav(phrase, wav_path)

        print("\n=== [3/4] Verificando faster-whisper STT local (ida y vuelta en español) ===")
        stt = LocalSTT(
            config=cfg.voice.stt,
            language="es",
            download_root=cfg.resolve_path("models/whisper"),
        )
        t0 = time.monotonic()
        transcript = stt.transcribe_wav(wav_path)
        dt_stt = time.monotonic() - t0
        print(f"  Original    : {phrase}")
        print(f"  Transcrito  : {transcript} (en {dt_stt:.2f}s)")
        low = transcript.lower()
        if "spotify" in low and ("musica" in low or "música" in low):
            notes.append(f"PASS: faster-whisper STT español ('{transcript}' en {dt_stt:.2f}s)")
        else:
            ok = False
            notes.append(f"FAIL: Transcripción STT inesperada: '{transcript}'")

        print("\n=== [4/4] Verificando openWakeWord ONNX + detector híbrido 'Jarvis' ===")
        state = StateManager()
        wake = WakeWordDetector(
            voice_config=cfg.voice,
            stt=stt,
            state=state,
            oww_model_dir=cfg.resolve_path("models/openwakeword"),
        )
        wake.load()

        # Medir costo de CPU por frame (50 frames = 4.0 segundos de audio en tiempo real)
        silence_4s = np.zeros(16000 * 4, dtype=np.int16)
        t_wall = time.monotonic()
        t_cpu = time.process_time()
        _ = wake.score_audio_clip(silence_4s)
        cpu_used = time.process_time() - t_cpu
        wall_used = time.monotonic() - t_wall
        cpu_ratio_pct = (cpu_used / 4.0) * 100.0
        print(f"  openWakeWord 4s audio -> tiempo cálculo={wall_used*1000:.1f}ms, CPU equivalente en reposo={cpu_ratio_pct:.2f}%")

        # Probar puntuación openWakeWord con audio sintetizado de "Hey Jarvis"
        hey_pcm, hey_sr = tts.synthesize_pcm("Hey Jarvis")
        hey_16k = resample_poly(hey_pcm.astype(np.float32), 16000, hey_sr).astype(np.int16)
        padded = np.concatenate([np.zeros(4000, dtype=np.int16), hey_16k, np.zeros(8000, dtype=np.int16)])
        oww_score = wake.score_audio_clip(padded)
        print(f"  Score openWakeWord sobre 'Hey Jarvis' sintetizado: {oww_score:.3f}")

        # Probar extracción híbrida de wake word + comando en una sola frase
        assert extract_wake_command("Jarvis", cfg.voice.wake_word.keywords) == ""
        assert extract_wake_command("Hey Jarvis", cfg.voice.wake_word.keywords) == ""
        cmd = extract_wake_command("Jarvis, busca audífonos en Amazon", cfg.voice.wake_word.keywords)
        assert cmd == "busca audifonos en amazon", f"Esperado comando extraído, recibido: {cmd}"
        assert extract_wake_command("Hoy hace buen clima en la ciudad", cfg.voice.wake_word.keywords) is None
        print("  Pruebas de extracción híbrida ('Jarvis' / 'Hey Jarvis' / one-shot / negativos): OK")
        notes.append(
            f"PASS: WakeWord ONNX operativo (CPU reposo ~{cpu_ratio_pct:.2f}%, score sintético={oww_score:.3f}) + modo híbrido OK"
        )

    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    print("\n--- RESUMEN VOICE PIPELINE ---")
    for line in summary:
        print(" ", line)
    sys.exit(0 if passed else 1)
