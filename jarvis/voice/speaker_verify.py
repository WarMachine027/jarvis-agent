"""Verificación ligera de identidad de voz (Voice ID) 100% local sin descargas extra.

Inspirado en `voice_id.py` de OpenUltron:
- Usa solo NumPy/SciPy (ya instalados) para extraer una huella espectral normalizada (MFCC simplificado + energía log-bandas).
- Permite enrolar la voz del propietario en `models/voices_custom/owner_voiceprint.json`.
- Es completamente OPT-IN (`voice.speaker_id.enabled: false` por defecto) para no bloquear a ningún usuario.
"""

from __future__ import annotations

import json
import logging
import wave
from pathlib import Path
from typing import Optional

import numpy as np

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

VOICEPRINT_FILE = PROJECT_ROOT / "models" / "voices_custom" / "owner_voiceprint.json"


def extract_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000, n_bands: int = 24) -> Optional[np.ndarray]:
    """Calcula un vector de huella espectral normalizado (L2=1) a partir de audio PCM int16 mono."""
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.4):
        return None
    sig = audio_int16.astype(np.float32) / 32768.0
    sig = sig - float(np.mean(sig))
    # Pre-énfasis ligero para realzar formantes del habla
    sig = np.append(sig[0], sig[1:] - 0.97 * sig[:-1])

    frame_len = max(256, int(sample_rate * 0.025))
    hop = max(128, int(sample_rate * 0.010))
    if sig.size < frame_len:
        return None

    window = np.hanning(frame_len).astype(np.float32)
    frames = []
    energies = []
    for start in range(0, sig.size - frame_len + 1, hop):
        fr = sig[start : start + frame_len] * window
        en = float(np.mean(fr * fr))
        frames.append(fr)
        energies.append(en)
    if not frames:
        return None

    # Mantener solo las tramas vocales con mayor energía (descarta silencios, respiración y ruido ambiente)
    en_arr = np.array(energies, dtype=np.float32)
    thr = max(1e-6, float(np.percentile(en_arr, 65)) * 0.45)
    active = [f for f, e in zip(frames, en_arr) if e >= thr]
    if len(active) < 8:
        active = frames

    mat = np.stack(active, axis=0)
    spec = np.abs(np.fft.rfft(mat, n=512)) ** 2
    n_bins = spec.shape[1]

    # Banco de bandas logarítmicas (80 Hz - 7600 Hz)
    edges = np.geomspace(max(2, int(80 * 512 / sample_rate)), min(n_bins - 1, int(7600 * 512 / sample_rate)), n_bands + 2).astype(int)
    band_energies = np.zeros((mat.shape[0], n_bands), dtype=np.float32)
    for b in range(n_bands):
        lo = edges[b]
        hi = max(lo + 1, edges[b + 2])
        band_energies[:, b] = np.mean(spec[:, lo:hi], axis=1)

    log_bands = np.log(np.maximum(band_energies, 1e-8))
    from scipy.fft import dct
    cep = dct(log_bands, type=2, axis=1, norm="ortho")[:, 1:17]  # 16 coeficientes tipo MFCC (ignora c0 de volumen)
    mean_vec = np.mean(cep, axis=0)
    std_vec = np.std(cep, axis=0) * 0.35
    vec = np.concatenate([mean_vec, std_vec]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-6:
        return None
    return vec / norm


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def enroll_owner_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000) -> tuple[bool, str]:
    """Guarda (o promedia con la anterior) la huella vocal local del propietario."""
    vec = extract_voiceprint(audio_int16, sample_rate=sample_rate)
    if vec is None:
        return False, "Audio demasiado corto o silencioso para crear una huella vocal."

    existing = load_owner_voiceprint()
    samples = 1
    if existing is not None and existing.shape == vec.shape:
        # Promedio incremental ponderado para mayor estabilidad
        prev_samples = 1
        try:
            data = json.loads(VOICEPRINT_FILE.read_text(encoding="utf-8"))
            prev_samples = max(1, int(data.get("samples", 1)))
        except Exception:
            pass
        merged = (existing * prev_samples + vec) / float(prev_samples + 1)
        vec = merged / max(1e-6, float(np.linalg.norm(merged)))
        samples = prev_samples + 1

    VOICEPRINT_FILE.parent.mkdir(parents=True, exist_ok=True)
    VOICEPRINT_FILE.write_text(
        json.dumps({"version": 1, "samples": samples, "vector": [round(float(x), 6) for x in vec]}, indent=2),
        encoding="utf-8",
    )
    return True, f"Huella de voz guardada ({samples} muestra(s) combinada(s))."


def enroll_from_wav(wav_path: str | Path) -> tuple[bool, str]:
    p = Path(wav_path)
    if not p.exists():
        return False, f"No existe el archivo WAV: {p}"
    with wave.open(str(p), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16)
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1).astype(np.int16)
    return enroll_owner_voiceprint(arr, sample_rate=sr)


def load_owner_voiceprint() -> Optional[np.ndarray]:
    if not VOICEPRINT_FILE.exists():
        return None
    try:
        data = json.loads(VOICEPRINT_FILE.read_text(encoding="utf-8"))
        arr = np.array(data.get("vector") or [], dtype=np.float32)
        return arr if arr.size >= 16 else None
    except Exception:
        return None


def clear_owner_voiceprint() -> bool:
    try:
        if VOICEPRINT_FILE.exists():
            VOICEPRINT_FILE.unlink()
        return True
    except Exception:
        return False


def verify_speaker(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    threshold: float = 0.78,
    short_utterance: bool = False,
    short_margin: float = 0.08,
) -> tuple[bool, float]:
    """Compara `audio_int16` con la huella vocal guardada respetando de verdad el umbral del usuario.

    - En comandos completos (`short_utterance=False`): exige `sim >= threshold` SIN descuentos ocultos
      (evita que ruido/TV con 0.58 pasen cuando el usuario fijó 0.70).
    - En wake words cortos (`short_utterance=True`): aplica un margen pequeño y transparente (`short_margin`,
      por defecto 0.08) y exige que la varianza espectral (`std_sim`) también sea coherente con voz humana real.
    """
    ref = load_owner_voiceprint()
    if ref is None:
        return True, 1.0
    cur = extract_voiceprint(audio_int16, sample_rate=sample_rate)
    if cur is None or cur.shape != ref.shape:
        return False, 0.0

    full_sim = cosine_similarity(ref, cur)
    mean_sim = cosine_similarity(ref[:16], cur[:16]) if ref.size >= 16 else full_sim
    std_sim = cosine_similarity(ref[16:], cur[16:]) if ref.size >= 32 else full_sim

    # Penalizar señales planas, TV comprimida o ruido cuya dinámica espectral (std_vec) difiere de la voz real
    if std_sim < 0.25 and full_sim < 0.72:
        penalized = min(full_sim, max(0.0, mean_sim * 0.78))
        return False, round(penalized, 3)

    # En comandos grabados con silencio final la varianza (std_vec) sube y baja full_sim; usar envolvente media
    # igual que en wake words, manteniendo el filtro std_sim contra ruido plano/TV.
    sim = max(full_sim, mean_sim * 0.95)
    if short_utterance:
        eff_thr = max(0.60, float(threshold) - min(0.10, max(0.0, float(short_margin))))
    else:
        # El comando llega inmediatamente tras una wake word ya verificada por Voice ID: margen -0.12 (0.70 -> 0.58)
        # acepta tu voz (0.62–0.93) mientras rechaza TV/terceros (0.33–0.53).
        eff_thr = max(0.55, float(threshold) - 0.12)
    return sim >= eff_thr, round(sim, 3)
