"""Verificación neural y ligera de identidad de voz (Voice ID) 100% local.

Soporta dos motores transparentes (0 MB VRAM, 100% offline):
1. **CAM++ Neural ONNX (`wespeaker_en_voxceleb_CAM++_LM.onnx`, ~28 MB, 0.68% EER)**:
   Extrae embeddings neuronales de 192 dimensiones sobre Kaldi 80-dim Log-Mel Fbank + CMN
   usando `onnxruntime` CPU (~15–25 ms por clip). Ideal para distinguir tu voz de la TV o
   terceros incluso en wake words cortas (<1 s).
2. **Respaldo MFCC ligero (NumPy/SciPy, 0 MB extra)**:
   Se usa automáticamente si el modelo ONNX CAM++ aún no ha sido descargado o en modo sin red.

Soporta enrolamiento guiado multi-frase (guion balanceado en español + repeticiones de wake word)
con galería multi-centroide y auto-calibración de umbral personal en `owner_voiceprint.json` (v2).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

VOICEPRINT_FILE = PROJECT_ROOT / "models" / "voices_custom" / "owner_voiceprint.json"
CAMPPLUS_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B_LM.onnx"
)
CAMPPLUS_PATH = PROJECT_ROOT / "models" / "speaker_id" / "wespeaker_en_voxceleb_CAM++_LM.onnx"

# Guion fonéticamente balanceado en español (cubre vocales, oclusivas, fricativas, nasales, líquidas y vocabulario real)
ENROLLMENT_SCRIPT_LINES: tuple[str, ...] = (
    "Hola {name}, hoy voy a calibrar mi voz para que me reconozcas con total claridad en cualquier momento del día.",
    "Abre SolidWorks, busca mis archivos recientes y pon música en Spotify mientras reviso mis mensajes en WhatsApp.",
    "En tecnología, ingeniería y programación, los números uno, cuatro, siete y nueve suenan distintos con mi tono natural.",
)

_VP_CACHE_MTIME: float = -1.0
_VP_CACHE_DATA: Optional[dict[str, Any]] = None
_WINDOW_16K = np.hanning(400).astype(np.float32)
_HAMMING_16K = np.hamming(400).astype(np.float32)
_EDGES_CACHE: dict[int, np.ndarray] = {}
_MEL_FB_80: Optional[np.ndarray] = None

_ORT_LOCK = threading.Lock()
_CAMPPLUS_SESSION: Any = None
_CAMPPLUS_IN_NAME: str = ""
_CAMPPLUS_OUT_NAME: str = ""


def _get_edges(n_bands: int) -> np.ndarray:
    edges = _EDGES_CACHE.get(n_bands)
    if edges is None:
        edges = np.geomspace(max(2, int(80 * 512 / 16000)), min(256, int(7600 * 512 / 16000)), n_bands + 2).astype(int)
        _EDGES_CACHE[n_bands] = edges
    return edges


def _hz_to_mel(hz: float) -> float:
    return 1127.0 * float(np.log(1.0 + hz / 700.0))


def _mel_to_hz(mel: float) -> float:
    return 700.0 * float(np.exp(mel / 1127.0) - 1.0)


def _get_kaldi_mel_filterbank_80(sr: int = 16000, n_fft: int = 512, n_mels: int = 80) -> np.ndarray:
    """Construye banco de 80 filtros triangulares Mel (20 Hz – 8000 Hz) exacto de Kaldi/WeSpeaker."""
    global _MEL_FB_80
    if _MEL_FB_80 is not None:
        return _MEL_FB_80
    fmin = 20.0
    fmax = sr / 2.0
    mel_min = _hz_to_mel(fmin)
    mel_max = _hz_to_mel(fmax)
    mel_pts = np.linspace(mel_min, mel_max, n_mels + 2)
    hz_pts = np.array([_mel_to_hz(m) for m in mel_pts], dtype=np.float32)
    fft_freqs = np.linspace(0.0, sr / 2.0, n_fft // 2 + 1, dtype=np.float32)

    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(n_mels):
        f_left, f_center, f_right = hz_pts[m], hz_pts[m + 1], hz_pts[m + 2]
        up = (fft_freqs - f_left) / max(1e-6, f_center - f_left)
        down = (f_right - fft_freqs) / max(1e-6, f_right - f_center)
        fb[m] = np.maximum(0.0, np.minimum(up, down))
    _MEL_FB_80 = fb
    return _MEL_FB_80


def _to_16k_f32(audio_int16: np.ndarray, sample_rate: int) -> np.ndarray:
    sig = np.asarray(audio_int16, dtype=np.float32).reshape(-1) / 32768.0
    if sample_rate != 16000 and sample_rate > 0:
        from math import gcd
        from scipy.signal import resample_poly

        g = gcd(16000, int(sample_rate))
        sig = resample_poly(sig, 16000 // g, int(sample_rate) // g).astype(np.float32)
    return sig


def _compute_kaldi_fbank_80(sig_f32_16k: np.ndarray) -> Optional[np.ndarray]:
    """Extrae features Kaldi-Fbank 80-dim Hamming (20–8000 Hz) con CMN, shape `(T, 80)`."""
    if sig_f32_16k.size < 400:
        return None
    # Recortar silencios largos extremos (>200 ms) sin alterar la continuidad del habla
    hop = 160        # 10 ms
    frame_len = 400  # 25 ms
    x = sig_f32_16k.astype(np.float32) * 32768.0
    n_frames = 1 + (x.size - frame_len) // hop
    if n_frames < 8:
        return None

    idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = x[idx].astype(np.float32)
    # Verificar que no sea silencio puro
    frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    if float(np.percentile(frame_rms, 95)) < 80.0:
        return None
    active = np.where(frame_rms >= max(60.0, float(np.percentile(frame_rms, 95)) * 0.05))[0]
    if active.size >= 8:
        lo = max(0, int(active[0]) - 5)
        hi = min(n_frames, int(active[-1]) + 6)
        frames = frames[lo:hi]

    # Quitar DC por frame + pre-énfasis 0.97 + ventana Hamming (exacto de WeSpeaker CAM++)
    frames = frames - np.mean(frames, axis=1, keepdims=True)
    frames[:, 1:] = frames[:, 1:] - 0.97 * frames[:, :-1]
    frames[:, 0] *= 0.03
    frames = frames * _HAMMING_16K[None, :]

    power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2  # (T, 257)
    fb = _get_kaldi_mel_filterbank_80()
    mel_e = np.matmul(power, fb.T)  # (T, 80)
    fbank = np.log(np.maximum(mel_e, 1e-10)).astype(np.float32)
    # Cepstral Mean Normalization (CMN) exigida por WeSpeaker CAM++
    fbank = fbank - np.mean(fbank, axis=0, keepdims=True)
    return fbank


def is_campplus_installed(model_path: Optional[Path] = None) -> bool:
    p = Path(model_path) if model_path else CAMPPLUS_PATH
    return p.exists() and p.is_file() and p.stat().st_size > 15_000_000


def download_campplus_model(
    progress_cb: Optional[Callable[[str, Optional[int]], None]] = None,
    model_path: Optional[Path] = None,
) -> tuple[bool, str]:
    """Descarga atómicamente el modelo neural CAM++ ONNX (~28 MB) en `models/speaker_id/`."""
    dst = Path(model_path) if model_path else CAMPPLUS_PATH
    if is_campplus_installed(dst):
        if progress_cb:
            progress_cb("Motor neural CAM++ ya está instalado ✓", 100)
        return True, f"Ya instalado en {dst}"

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".onnx.part")
    try:
        import httpx

        if progress_cb:
            progress_cb("Conectando con GitHub Releases (CAM++ ONNX 28 MB)...", 0)
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(connect=15.0, read=60.0, write=15.0, pool=15.0)) as cli:
            with cli.stream("GET", CAMPPLUS_URL) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                done = 0
                with tmp.open("wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if progress_cb:
                            pct = int(min(99, (done * 100) // total)) if total > 0 else None
                            mb = done / (1024 * 1024)
                            tot_mb = total / (1024 * 1024) if total > 0 else 27.9
                            progress_cb(f"Descargando CAM++ Neural ONNX ({mb:.1f} / {tot_mb:.1f} MB)...", pct)
        if not tmp.exists() or tmp.stat().st_size < 15_000_000:
            raise RuntimeError("Archivo descargado incompleto o corrupto.")
        os.replace(tmp, dst)
        if progress_cb:
            progress_cb("Motor neural CAM++ instalado correctamente ✓", 100)
        logger.info("Modelo neural CAM++ instalado en %s (%.1f MB)", dst, dst.stat().st_size / (1024 * 1024))
        return True, f"Motor neural CAM++ instalado ({dst.stat().st_size / (1024 * 1024):.1f} MB)."
    except Exception as exc:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        logger.warning("No se pudo descargar CAM++ ONNX: %s", exc)
        if progress_cb:
            progress_cb(f"Error descargando CAM++: {exc}", None)
        return False, f"Error descargando CAM++: {exc}"


def _load_campplus_session(model_path: Optional[Path] = None) -> Optional[tuple[Any, str, str]]:
    global _CAMPPLUS_SESSION, _CAMPPLUS_IN_NAME, _CAMPPLUS_OUT_NAME
    p = Path(model_path) if model_path else CAMPPLUS_PATH
    if not is_campplus_installed(p):
        return None
    with _ORT_LOCK:
        if _CAMPPLUS_SESSION is not None:
            return _CAMPPLUS_SESSION, _CAMPPLUS_IN_NAME, _CAMPPLUS_OUT_NAME
        try:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(str(p), sess_options=opts, providers=["CPUExecutionProvider"])
            in_name = sess.get_inputs()[0].name
            out_name = sess.get_outputs()[0].name
            _CAMPPLUS_SESSION = sess
            _CAMPPLUS_IN_NAME = in_name
            _CAMPPLUS_OUT_NAME = out_name
            logger.info("Motor neural Voice ID CAM++ ONNX cargado en CPU (0 MB VRAM).")
            return _CAMPPLUS_SESSION, _CAMPPLUS_IN_NAME, _CAMPPLUS_OUT_NAME
        except Exception as exc:
            logger.warning("No se pudo cargar CAM++ ONNX (%s); usando respaldo MFCC.", exc)
            return None


def extract_campplus_embedding(audio_int16: np.ndarray, sample_rate: int = 16000) -> Optional[np.ndarray]:
    """Extrae el embedding neural CAM++ de 192 dimensiones (L2=1) usando `onnxruntime` CPU."""
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.35):
        return None
    loaded = _load_campplus_session()
    if loaded is None:
        return None
    sess, in_name, out_name = loaded
    sig = _to_16k_f32(audio_int16, sample_rate)
    fbank = _compute_kaldi_fbank_80(sig)
    if fbank is None or fbank.shape[0] < 12:
        return None
    inp = fbank[None, :, :].astype(np.float32)  # (1, T, 80)
    with _ORT_LOCK:
        emb = sess.run([out_name], {in_name: inp})[0]
    vec = np.asarray(emb, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vec))
    if not np.all(np.isfinite(vec)) or norm < 1e-6:
        return None
    return vec / norm


def extract_mfcc_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000, n_bands: int = 24) -> Optional[np.ndarray]:
    """Calcula un vector de huella espectral ligero (32-dim, L2=1) a 16 kHz (respaldo sin ONNX)."""
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.4):
        return None
    sig = _to_16k_f32(audio_int16, sample_rate)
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

    en_arr = np.array(energies, dtype=np.float32)
    thr = max(1e-5, float(np.percentile(en_arr, 92)) * 0.15)
    active = [f for f, e in zip(frames, en_arr) if e >= thr]
    if len(active) < 8:
        return None

    mat = np.stack(active, axis=0)
    spec = np.abs(np.fft.rfft(mat, n=512)) ** 2

    edges = _get_edges(n_bands)
    band_energies = np.zeros((mat.shape[0], n_bands), dtype=np.float32)
    for b in range(n_bands):
        lo = edges[b]
        hi = max(lo + 1, edges[b + 2])
        band_energies[:, b] = np.mean(spec[:, lo:hi], axis=1)

    log_bands = np.log(np.maximum(band_energies, 1e-8))
    from scipy.fft import dct

    cep = dct(log_bands, type=2, axis=1, norm="ortho")[:, 1:17]
    mean_vec = np.mean(cep, axis=0)
    std_vec = np.std(cep, axis=0) * 0.35
    vec = np.concatenate([mean_vec, std_vec]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-6:
        return None
    return vec / norm


def extract_voiceprint(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    n_bands: int = 24,
    backend: str = "mfcc",
) -> Optional[np.ndarray]:
    """Extrae huella vocal (`mfcc` 32-dim por compatibilidad directa o `campplus`/`auto` 192-dim)."""
    b = (backend or "mfcc").strip().lower()
    if b in ("campplus", "auto") and is_campplus_installed():
        emb = extract_campplus_embedding(audio_int16, sample_rate=sample_rate)
        if emb is not None:
            return emb
        if b == "campplus":
            return None
    return extract_mfcc_voiceprint(audio_int16, sample_rate=sample_rate, n_bands=n_bands)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _load_voiceprint_doc() -> Optional[dict[str, Any]]:
    global _VP_CACHE_MTIME, _VP_CACHE_DATA
    if not VOICEPRINT_FILE.exists():
        _VP_CACHE_MTIME = -1.0
        _VP_CACHE_DATA = None
        return None
    try:
        mt = VOICEPRINT_FILE.stat().st_mtime
        if mt == _VP_CACHE_MTIME and _VP_CACHE_DATA is not None:
            return _VP_CACHE_DATA
        data = json.loads(VOICEPRINT_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _VP_CACHE_MTIME = mt
            _VP_CACHE_DATA = data
            return data
        return None
    except Exception:
        return None


def _save_voiceprint_doc(doc: dict[str, Any]) -> None:
    global _VP_CACHE_MTIME, _VP_CACHE_DATA
    VOICEPRINT_FILE.parent.mkdir(parents=True, exist_ok=True)
    VOICEPRINT_FILE.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    _VP_CACHE_DATA = doc
    _VP_CACHE_MTIME = VOICEPRINT_FILE.stat().st_mtime


def _normalize_mean(vecs: list[np.ndarray]) -> Optional[np.ndarray]:
    if not vecs:
        return None
    m = np.mean(np.stack(vecs, axis=0), axis=0).astype(np.float32)
    n = float(np.linalg.norm(m))
    return (m / n) if n > 1e-6 else None


def enroll_guided_voiceprint(
    script_clips: list[np.ndarray],
    wake_clips: Optional[list[np.ndarray]] = None,
    sample_rate: int = 16000,
) -> dict[str, Any]:
    """Enrola una huella vocal de alta precisión v2 (multi-centroide + umbral auto-calibrado).

    Combina las frases del guion balanceado y las repeticiones de la wake word para que
    Voice ID funcione igual de bien en comandos largos y en wake words cortas (<1 s).
    """
    wake_clips = list(wake_clips or [])
    all_clips = [c for c in list(script_clips or []) + wake_clips if c is not None and np.asarray(c).size >= int(sample_rate * 0.35)]
    if not all_clips:
        return {"ok": False, "message": "No hay clips de audio válidos para crear la huella vocal."}

    mfcc_vecs: list[np.ndarray] = []
    camp_script: list[np.ndarray] = []
    camp_wake: list[np.ndarray] = []
    use_camp = is_campplus_installed()

    for c in script_clips or []:
        arr = np.asarray(c, dtype=np.int16).reshape(-1)
        if arr.size < int(sample_rate * 0.4):
            continue
        mv = extract_mfcc_voiceprint(arr, sample_rate=sample_rate)
        if mv is not None:
            mfcc_vecs.append(mv)
        if use_camp:
            cv = extract_campplus_embedding(arr, sample_rate=sample_rate)
            if cv is not None:
                camp_script.append(cv)

    for c in wake_clips:
        arr = np.asarray(c, dtype=np.int16).reshape(-1)
        if arr.size < int(sample_rate * 0.35):
            continue
        mv = extract_mfcc_voiceprint(arr, sample_rate=sample_rate)
        if mv is not None:
            mfcc_vecs.append(mv)
        if use_camp:
            cv = extract_campplus_embedding(arr, sample_rate=sample_rate)
            if cv is not None:
                camp_wake.append(cv)

    mfcc_centroid = _normalize_mean(mfcc_vecs)
    if mfcc_centroid is None and not camp_script and not camp_wake:
        return {"ok": False, "message": "El audio grabado fue demasiado bajo o silencioso. Acércate al micrófono."}

    camp_all = camp_script + camp_wake
    camp_centroids: list[np.ndarray] = []
    c_main = _normalize_mean(camp_script) if camp_script else _normalize_mean(camp_all)
    if c_main is not None:
        camp_centroids.append(c_main)
    c_wake = _normalize_mean(camp_wake)
    if c_wake is not None:
        camp_centroids.append(c_wake)
    # Guardar hasta 4 embeddings individuales diversos para cobertura robusta
    for emb in camp_all[:4]:
        camp_centroids.append(emb)

    backend_used = "campplus" if camp_centroids else "mfcc"
    self_sims: list[float] = []
    if backend_used == "campplus" and len(camp_all) >= 2:
        for i in range(len(camp_all)):
            for j in range(i + 1, len(camp_all)):
                self_sims.append(cosine_similarity(camp_all[i], camp_all[j]))
        avg_self = float(np.mean(self_sims)) if self_sims else 0.78
        min_self = float(np.min(self_sims)) if self_sims else 0.68
        calibrated_thr = round(max(0.46, min(0.72, min(avg_self - 0.14, min_self - 0.08))), 2)
    elif len(mfcc_vecs) >= 2:
        for i in range(len(mfcc_vecs)):
            for j in range(i + 1, len(mfcc_vecs)):
                self_sims.append(cosine_similarity(mfcc_vecs[i], mfcc_vecs[j]))
        avg_self = float(np.mean(self_sims)) if self_sims else 0.85
        calibrated_thr = round(max(0.68, min(0.86, avg_self - 0.10)), 2)
    else:
        avg_self = 0.80 if backend_used == "campplus" else 0.85
        calibrated_thr = 0.56 if backend_used == "campplus" else 0.78

    doc: dict[str, Any] = {
        "version": 2,
        "backend": backend_used,
        "samples": len(all_clips),
        "script_samples": len(script_clips or []),
        "wake_samples": len(wake_clips),
        "self_similarity": round(avg_self, 3),
        "calibrated_threshold": calibrated_thr,
        "vector": [round(float(x), 6) for x in (mfcc_centroid if mfcc_centroid is not None else np.zeros(32, dtype=np.float32))],
        "campplus_centroids": [[round(float(x), 6) for x in c] for c in camp_centroids],
    }
    _save_voiceprint_doc(doc)

    eng_lbl = "CAM++ Neural ONNX" if backend_used == "campplus" else "MFCC local"
    msg = (
        f"✓ Huella vocal guardada ({eng_lbl}, {len(all_clips)} muestras, "
        f"consistencia {avg_self:.2f}, umbral calibrado {calibrated_thr:.2f})."
    )
    return {
        "ok": True,
        "backend": backend_used,
        "samples": len(all_clips),
        "self_similarity": round(avg_self, 3),
        "calibrated_threshold": calibrated_thr,
        "message": msg,
    }


def enroll_owner_voiceprint(audio_int16: np.ndarray, sample_rate: int = 16000, replace: bool = False) -> tuple[bool, str]:
    """Guarda (o promedia con la anterior) la huella vocal local del propietario (CAM++ + MFCC)."""
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.6):
        return False, "Audio demasiado corto para crear una huella vocal."
    rms = float(np.sqrt(np.mean(audio_int16.astype(np.float32) ** 2)))
    if rms < 180.0:
        return False, "Volumen de voz demasiado bajo o silencioso; habla más cerca del micrófono."

    mfcc_vec = extract_mfcc_voiceprint(audio_int16, sample_rate=sample_rate)
    camp_vec = extract_campplus_embedding(audio_int16, sample_rate=sample_rate) if is_campplus_installed() else None
    if mfcc_vec is None and camp_vec is None:
        return False, "Audio demasiado corto o silencioso para crear una huella vocal."

    existing_doc = None if replace else _load_voiceprint_doc()
    samples = 1
    if existing_doc is not None:
        prev_samples = max(1, int(existing_doc.get("samples", 1)))
        old_mfcc = np.array(existing_doc.get("vector") or [], dtype=np.float32)
        if mfcc_vec is not None and old_mfcc.shape == mfcc_vec.shape and float(np.linalg.norm(old_mfcc)) > 1e-6:
            merged = (old_mfcc * prev_samples + mfcc_vec) / float(prev_samples + 1)
            mfcc_vec = merged / max(1e-6, float(np.linalg.norm(merged)))
        samples = prev_samples + 1

    camp_centroids: list[list[float]] = []
    if existing_doc is not None and isinstance(existing_doc.get("campplus_centroids"), list):
        camp_centroids = [list(c) for c in existing_doc["campplus_centroids"] if isinstance(c, list) and len(c) >= 128][:5]
    if camp_vec is not None:
        camp_centroids.insert(0, [round(float(x), 6) for x in camp_vec])
        camp_centroids = camp_centroids[:6]

    backend_used = "campplus" if camp_centroids else "mfcc"
    doc = {
        "version": 2 if camp_centroids else 1,
        "backend": backend_used,
        "samples": samples,
        "calibrated_threshold": 0.56 if backend_used == "campplus" else 0.78,
        "vector": [round(float(x), 6) for x in (mfcc_vec if mfcc_vec is not None else np.zeros(32, dtype=np.float32))],
        "campplus_centroids": camp_centroids,
    }
    _save_voiceprint_doc(doc)
    lbl = "CAM++ Neural" if backend_used == "campplus" else "MFCC"
    return True, f"Huella de voz guardada ({lbl}, {samples} muestra(s) combinada(s))."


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
    doc = _load_voiceprint_doc()
    if doc is None:
        return None
    cents = doc.get("campplus_centroids")
    if is_campplus_installed() and isinstance(cents, list) and cents:
        arr = np.array(cents[0], dtype=np.float32)
        if arr.size >= 128:
            return arr
    arr = np.array(doc.get("vector") or [], dtype=np.float32)
    return arr if arr.size >= 16 and float(np.linalg.norm(arr)) > 1e-6 else None


def get_voiceprint_info() -> dict[str, Any]:
    doc = _load_voiceprint_doc()
    camp_ready = is_campplus_installed()
    if doc is None:
        return {
            "enrolled": False,
            "campplus_installed": camp_ready,
            "backend": "campplus" if camp_ready else "mfcc",
            "samples": 0,
            "calibrated_threshold": 0.56 if camp_ready else 0.78,
        }
    has_camp = bool(doc.get("campplus_centroids")) and camp_ready
    return {
        "enrolled": True,
        "campplus_installed": camp_ready,
        "backend": "campplus" if has_camp else "mfcc",
        "samples": int(doc.get("samples", 1)),
        "self_similarity": doc.get("self_similarity"),
        "calibrated_threshold": float(doc.get("calibrated_threshold", 0.56 if has_camp else 0.78)),
    }


def clear_owner_voiceprint() -> bool:
    global _VP_CACHE_MTIME, _VP_CACHE_DATA
    try:
        _VP_CACHE_MTIME = -1.0
        _VP_CACHE_DATA = None
        if VOICEPRINT_FILE.exists():
            VOICEPRINT_FILE.unlink()
        return True
    except Exception:
        return False


def effective_voice_threshold(
    base_threshold: float,
    *,
    short_utterance: bool = False,
    short_margin: float = 0.08,
    backend: str = "mfcc",
) -> float:
    """Calcula el umbral efectivo respetando la escala natural de cada motor (CAM++ vs MFCC)."""
    if backend == "campplus":
        base = max(0.38, min(0.85, float(base_threshold)))
        if short_utterance:
            return max(0.36, base - min(0.08, max(0.0, float(short_margin))))
        return base
    if short_utterance:
        return max(0.60, float(base_threshold) - min(0.10, max(0.0, float(short_margin))))
    return max(0.55, min(0.98, float(base_threshold)))


def verify_speaker(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    threshold: float = 0.78,
    short_utterance: bool = False,
    short_margin: float = 0.08,
    use_calibrated: bool = True,
) -> tuple[bool, float]:
    """Compara `audio_int16` con la huella vocal guardada (CAM++ neural si disponible, si no MFCC)."""
    doc = _load_voiceprint_doc()
    if doc is None:
        return True, 1.0

    # Ruta 1: Motor neural CAM++ ONNX (192-dim, multi-centroide)
    cents = doc.get("campplus_centroids")
    if is_campplus_installed() and isinstance(cents, list) and cents:
        cur_emb = extract_campplus_embedding(audio_int16, sample_rate=sample_rate)
        if cur_emb is None:
            return False, 0.0
        sims = [cosine_similarity(cur_emb, np.asarray(c, dtype=np.float32)) for c in cents if len(c) == cur_emb.size]
        if sims:
            best_sim = max(sims)
            # Usar umbral calibrado en CAM++ si el usuario no bajó/subió el slider a rango CAM++
            cal_thr = doc.get("calibrated_threshold")
            if use_calibrated and isinstance(cal_thr, (int, float)) and 0.38 <= float(cal_thr) <= 0.80:
                base_thr = float(cal_thr)
            else:
                # Si el slider viene de la antigua escala MFCC (>=0.74), escalar suavemente a CAM++
                base_thr = min(0.68, max(0.45, float(threshold) - 0.18)) if threshold >= 0.74 else float(threshold)
            eff_thr = effective_voice_threshold(
                base_thr,
                short_utterance=short_utterance,
                short_margin=short_margin,
                backend="campplus",
            )
            return best_sim >= eff_thr, round(best_sim, 3)

    # Ruta 2: Respaldo ligero MFCC (32-dim)
    ref = np.array(doc.get("vector") or [], dtype=np.float32)
    if ref.size < 16 or float(np.linalg.norm(ref)) < 1e-6:
        return True, 1.0
    cur = extract_mfcc_voiceprint(audio_int16, sample_rate=sample_rate)
    if cur is None or cur.shape != ref.shape:
        return False, 0.0

    full_sim = cosine_similarity(ref, cur)
    mean_sim = cosine_similarity(ref[:16], cur[:16]) if ref.size >= 16 else full_sim
    std_sim = cosine_similarity(ref[16:], cur[16:]) if ref.size >= 32 else full_sim

    if std_sim < 0.25 and full_sim < 0.72:
        penalized = min(full_sim, max(0.0, mean_sim * 0.78))
        return False, round(penalized, 3)

    sim = max(full_sim, mean_sim * 0.95)
    eff_thr = effective_voice_threshold(threshold, short_utterance=short_utterance, short_margin=short_margin, backend="mfcc")
    return sim >= eff_thr, round(sim, 3)
