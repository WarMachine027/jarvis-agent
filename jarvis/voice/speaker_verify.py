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
_VP_CACHE_MTIME: float = -1.0
_VP_CACHE_VEC: Optional[np.ndarray] = None
_WINDOW_16K = np.hanning(400).astype(np.float32)
_EDGES_CACHE: dict[int, np.ndarray] = {}


def _get_edges(n_bands: int) -> np.ndarray:
    edges = _EDGES_CACHE.get(n_bands)
    if edges is None:
        edges = np.geomspace(max(2, int(80 * 512 / 16000)), min(256, int(7600 * 512 / 16000)), n_bands + 2).astype(int)
        _EDGES_CACHE[n_bands] = edges
    return edges


def extract_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000, n_bands: int = 24) -> Optional[np.ndarray]:
    """Calcula un vector de huella espectral normalizado (L2=1) a 16 kHz (inmune a silencio final y 44.1/48 kHz)."""
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.4):
        return None
    sig = audio_int16.astype(np.float32) / 32768.0
    if sample_rate != 16000 and sample_rate > 0:
        from math import gcd
        from scipy.signal import resample_poly

        g = gcd(16000, int(sample_rate))
        sig = resample_poly(sig, 16000 // g, int(sample_rate) // g).astype(np.float32)
        sample_rate = 16000

    sig = sig - float(np.mean(sig))
    # Pre-énfasis ligero para realzar formantes del habla
    sig = np.append(sig[0], sig[1:] - 0.97 * sig[:-1])

    frame_len = 400  # 25 ms @ 16 kHz
    hop = 160        # 10 ms @ 16 kHz
    if sig.size < frame_len:
        return None

    window = _WINDOW_16K
    frames = []
    energies = []
    for start in range(0, sig.size - frame_len + 1, hop):
        fr = sig[start : start + frame_len] * window
        en = float(np.mean(fr * fr))
        frames.append(fr)
        energies.append(en)
    if not frames:
        return None

    # Usar percentil 92 para no caer en el piso de ruido cuando un comando tiene 2+ s de silencio final
    en_arr = np.array(energies, dtype=np.float32)
    thr = max(1e-5, float(np.percentile(en_arr, 92)) * 0.15)
    active = [f for f, e in zip(frames, en_arr) if e >= thr]
    if len(active) < 8:
        return None

    mat = np.stack(active, axis=0)
    spec = np.abs(np.fft.rfft(mat, n=512)) ** 2

    # Banco de bandas logarítmicas (80 Hz - 7600 Hz @ 16 kHz)
    edges = _get_edges(n_bands)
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


def enroll_owner_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000, replace: bool = False) -> tuple[bool, str]:
    """Guarda (o promedia con la anterior) la huella vocal local del propietario."""
    global _VP_CACHE_MTIME, _VP_CACHE_VEC
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.6):
        return False, "Audio demasiado corto para crear una huella vocal."
    rms = float(np.sqrt(np.mean(audio_int16.astype(np.float32) ** 2)))
    if rms < 180.0:
        return False, "Volumen de voz demasiado bajo o silencioso; habla más cerca del micrófono."
    vec = extract_voiceprint(audio_int16, sample_rate=sample_rate)
    if vec is None:
        return False, "Audio demasiado corto o silencioso para crear una huella vocal."

    existing = None if replace else load_owner_voiceprint()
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
    _VP_CACHE_VEC = vec
    _VP_CACHE_MTIME = VOICEPRINT_FILE.stat().st_mtime
    return True, f"Huella de voz guardada ({samples} muestra(s) combinada(s))."


def enroll_from_wav(wav_path: str | Path, replace: bool = False) -> tuple[bool, str]:
    p = Path(wav_path)
    if not p.exists():
        return False, f"No existe el archivo WAV: {p}"
    with wave.open(str(p), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16)
    else:
        import soundfile as sf

        data_f32, sr = sf.read(str(p), dtype="float32")
        if data_f32.ndim > 1:
            data_f32 = data_f32.mean(axis=1)
        arr = np.clip(data_f32 * 32767.0, -32768, 32767).astype(np.int16)
        ch = 1
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1).astype(np.int16)
    return enroll_owner_voiceprint(arr, sample_rate=sr, replace=replace)


def load_owner_voiceprint() -> Optional[np.ndarray]:
    global _VP_CACHE_MTIME, _VP_CACHE_VEC
    if not VOICEPRINT_FILE.exists():
        _VP_CACHE_MTIME = -1.0
        _VP_CACHE_VEC = None
        return None
    try:
        mt = VOICEPRINT_FILE.stat().st_mtime
        if mt == _VP_CACHE_MTIME and _VP_CACHE_VEC is not None:
            return _VP_CACHE_VEC
        data = json.loads(VOICEPRINT_FILE.read_text(encoding="utf-8"))
        arr = np.array(data.get("vector") or [], dtype=np.float32)
        if arr.size >= 16:
            _VP_CACHE_MTIME = mt
            _VP_CACHE_VEC = arr
            return arr
        return None
    except Exception:
        return None


def clear_owner_voiceprint() -> bool:
    global _VP_CACHE_MTIME, _VP_CACHE_VEC
    try:
        _VP_CACHE_MTIME = -1.0
        _VP_CACHE_VEC = None
        if VOICEPRINT_FILE.exists():
            VOICEPRINT_FILE.unlink()
        return True
    except Exception:
        return False


def effective_voice_threshold(base_threshold: float, *, short_utterance: bool = False, short_margin: float = 0.08) -> float:
    """Calcula el umbral efectivo de forma única para wake words y comandos."""
    if short_utterance:
        return max(0.60, float(base_threshold) - min(0.10, max(0.0, float(short_margin))))
    return max(0.55, min(0.98, float(base_threshold)))


def verify_speaker(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    threshold: float = 0.78,
    short_utterance: bool = False,
    short_margin: float = 0.08,
) -> tuple[bool, float]:
    """Compara `audio_int16` con la huella vocal guardada respetando el umbral exacto en comandos."""
    ref = load_owner_voiceprint()
    if ref is None:
        return True, 1.0
    cur = extract_voiceprint(audio_int16, sample_rate=sample_rate)
    if cur is None or cur.shape != ref.shape:
        return False, 0.0

    full_sim = cosine_similarity(ref, cur)
    mean_sim = cosine_similarity(ref[:16], cur[:16]) if ref.size >= 16 else full_sim
    std_sim = cosine_similarity(ref[16:], cur[16:]) if ref.size >= 32 else full_sim

    if std_sim < 0.25 and full_sim < 0.72:
        penalized = min(full_sim, max(0.0, mean_sim * 0.78))
        return False, round(penalized, 3)

    sim = max(full_sim, mean_sim * 0.95)
    eff_thr = effective_voice_threshold(threshold, short_utterance=short_utterance, short_margin=short_margin)
    return sim >= eff_thr, round(sim, 3)
