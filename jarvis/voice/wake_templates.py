"""Plantillas acústicas personales de Wake Word (Subsequence DTW sobre MFCC+ΔMFCC) y aprendizaje fonético.

Resuelve el problema clásico de Whisper en español:
Cuando pronuncias tu wake word igual en cada intento (ej. 'Ultrón', 'Jarvis', 'E.D.I.T.H.', 'CIRC'),
Whisper puede transcribir palabras distintas ('Otro', 'Ya ves', 'Edit').
Al grabar 3–5 repeticiones en la Calibración Guiada:
1. Guardamos secuencias acústicas normalizadas (13 MFCC + 13 ΔMFCC con CMVN) en `wake_templates.json`.
2. Usamos **Subsequence DTW** con banda Sakoe-Chiba en NumPy puro (~2–4 ms en CPU, 0 MB VRAM)
   para reconocer tu pronunciación exacta incluso si Whisper se equivoca de palabra.
3. Guardamos también las transcripciones reales no ambiguas que Whisper produjo con tu voz
   como alias personales verificados.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import numpy as np

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

WAKE_TEMPLATES_FILE = PROJECT_ROOT / "models" / "voices_custom" / "wake_templates.json"

_CACHE_MTIME: float = -1.0
_CACHE_DATA: Optional[dict[str, Any]] = None
_MEL_26_CACHE: Optional[np.ndarray] = None
_WIN_400 = np.hanning(400).astype(np.float32)

# Palabras ultra-comunes en español que nunca deben guardarse como alias aprendidos sueltos
_STOP_ALIASES = frozenset(
    {
        "el", "la", "los", "las", "un", "una", "de", "del", "en", "y", "o", "a", "que",
        "si", "sí", "no", "por", "para", "con", "es", "son", "se", "su", "al", "lo",
        "me", "te", "mi", "tu", "ya", "mas", "más", "pero", "como", "hola", "oye", "hey",
        "gracias", "bueno", "ok", "bien", "todo", "nada", "esto", "eso", "aqui", "aquí",
    }
)


def _norm_txt(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").lower().strip())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w\s]", " ", t).strip()


def _get_mel_26() -> np.ndarray:
    global _MEL_26_CACHE
    if _MEL_26_CACHE is not None:
        return _MEL_26_CACHE
    sr = 16000
    n_fft = 512
    n_mels = 26
    mel_min = 1127.0 * np.log(1.0 + 80.0 / 700.0)
    mel_max = 1127.0 * np.log(1.0 + 7600.0 / 700.0)
    mels = np.linspace(mel_min, mel_max, n_mels + 2)
    hz = 700.0 * (np.exp(mels / 1127.0) - 1.0)
    freqs = np.linspace(0.0, sr / 2.0, n_fft // 2 + 1)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(n_mels):
        up = (freqs - hz[m]) / max(1e-6, hz[m + 1] - hz[m])
        dn = (hz[m + 2] - freqs) / max(1e-6, hz[m + 2] - hz[m + 1])
        fb[m] = np.maximum(0.0, np.minimum(up, dn))
    _MEL_26_CACHE = fb
    return _MEL_26_CACHE


def _to_16k(audio_int16: np.ndarray, sample_rate: int) -> np.ndarray:
    sig = np.asarray(audio_int16, dtype=np.float32).reshape(-1) / 32768.0
    if sample_rate != 16000 and sample_rate > 0:
        from math import gcd
        from scipy.signal import resample_poly

        g = gcd(16000, int(sample_rate))
        sig = resample_poly(sig, 16000 // g, int(sample_rate) // g).astype(np.float32)
    return sig


def _trim_silence(sig_16k: np.ndarray, pad_sec: float = 0.06) -> tuple[np.ndarray, int]:
    """Recorta silencios extremos y retorna `(audio_recortado, offset_muestras_inicio)`."""
    hop = 160
    n = sig_16k.size // hop
    if n < 5:
        return sig_16k, 0
    frames = sig_16k[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    pk = float(np.percentile(rms, 95))
    thr = max(0.006, pk * 0.12)
    active = np.where(rms >= thr)[0]
    if active.size < 4:
        return np.zeros(0, dtype=np.float32), 0
    pad_f = max(1, int(round(pad_sec / 0.01)))
    lo = max(0, int(active[0]) - pad_f)
    hi = min(n, int(active[-1]) + pad_f + 1)
    return sig_16k[lo * hop : hi * hop], lo * hop


def extract_wake_mfcc_seq(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    *,
    trim: bool = True,
    max_sec: float = 2.2,
) -> tuple[Optional[np.ndarray], float]:
    """Extrae secuencia `(T_20ms, 26)` de MFCC+ΔMFCC normalizada (CMVN + L2 por frame).

    Retorna `(seq, start_offset_sec)`.
    """
    if audio_int16 is None or audio_int16.size < int(sample_rate * 0.22):
        return None, 0.0
    sig = _to_16k(audio_int16, sample_rate)
    if max_sec > 0 and sig.size > int(16000 * max_sec):
        sig = sig[: int(16000 * max_sec)]
    start_off = 0
    if trim:
        sig, start_off = _trim_silence(sig)
    if sig.size < 1600:  # <100 ms activos
        return None, start_off / 16000.0

    sig = sig - float(np.mean(sig))
    sig = np.append(sig[0], sig[1:] - 0.97 * sig[:-1])
    frame_len = 400
    hop = 160
    n_frames = 1 + (sig.size - frame_len) // hop
    if n_frames < 8:
        return None, start_off / 16000.0

    idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = sig[idx] * _WIN_400[None, :]
    power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2
    mel_e = np.matmul(power, _get_mel_26().T)
    log_m = np.log(np.maximum(mel_e, 1e-10))

    from scipy.fft import dct

    mfcc = dct(log_m, type=2, axis=1, norm="ortho")[:, 1:14].astype(np.float32)  # 13 MFCC (sin c0)
    # ΔMFCC rápido (diferencia central)
    delta = np.zeros_like(mfcc)
    if mfcc.shape[0] >= 3:
        delta[1:-1] = 0.5 * (mfcc[2:] - mfcc[:-2])
        delta[0] = mfcc[1] - mfcc[0]
        delta[-1] = mfcc[-1] - mfcc[-2]
    feat = np.concatenate([mfcc, delta], axis=1)  # (T_10ms, 26)

    # Submuestreo 2x (20 ms/frame) para velocidad (~2-4 ms por comparación DTW)
    if feat.shape[0] >= 10:
        n2 = (feat.shape[0] // 2) * 2
        feat = 0.5 * (feat[:n2:2] + feat[1:n2:2])

    # CMVN por locución + L2 por frame (inmune a ganancia de micrófono y ecualización leve)
    mean = np.mean(feat, axis=0, keepdims=True)
    std = np.std(feat, axis=0, keepdims=True) + 1e-5
    feat = (feat - mean) / std
    norms = np.linalg.norm(feat, axis=1, keepdims=True) + 1e-6
    feat = (feat / norms).astype(np.float32)
    return feat, start_off / 16000.0


def subsequence_dtw_distance(template: np.ndarray, query: np.ndarray) -> tuple[float, int]:
    """Subsequence DTW (distancia coseno normalizada por longitud) buscando `template` al inicio de `query`.

    Permite hasta 200 ms de margen inicial (ej. 'Oye ...') y retorna `(min_dist, end_frame_20ms)`.
    """
    n, d1 = template.shape
    m, d2 = query.shape
    if n < 5 or m < 5 or d1 != d2:
        return 1.0, 0
    # Rechazar longitudes incompatibles (un audio mucho más corto que el 55% de la plantilla no puede contenerla)
    if m < int(n * 0.55):
        return 1.0, 0

    # Matriz de costos locales: distancia coseno = 1 - dot (ambos L2-normalizados)
    cost = 1.0 - np.clip(np.matmul(template, query.T), -1.0, 1.0)  # (n, m)
    inf = 1e9
    dp = np.full((n, m), inf, dtype=np.float32)

    # Permitir inicio flexible en los primeros 10 frames (200 ms) para absorber 'oye' / respiración
    start_allow = min(m, 10)
    dp[0, :start_allow] = cost[0, :start_allow]

    # Transiciones DTW clásicas (diagonal, horizontal, vertical)
    for i in range(1, n):
        # Banda de compresión/estiramiento temporal razonable (0.45x a 2.1x)
        j_lo = max(0, int(i * 0.40))
        j_hi = min(m, int(i * 2.15) + start_allow + 2)
        for j in range(j_lo, j_hi):
            c = cost[i, j]
            best_prev = dp[i - 1, j]
            if j > 0:
                p_diag = dp[i - 1, j - 1]
                p_left = dp[i, j - 1]
                if p_diag < best_prev:
                    best_prev = p_diag
                if p_left < best_prev:
                    best_prev = p_left
            if best_prev < inf:
                dp[i, j] = c + best_prev

    # Evaluar fin de la plantilla en un rango razonable de duración (0.55x .. 1.9x de n)
    end_lo = max(0, int(n * 0.55) - 1)
    end_hi = min(m, int(n * 1.95) + start_allow)
    if end_lo >= end_hi:
        return 1.0, 0
    row_last = dp[n - 1, end_lo:end_hi]
    best_rel = int(np.argmin(row_last))
    best_j = end_lo + best_rel
    # Normalizar por longitud media del camino (~ n + 0.35 * span)
    raw_cost = float(row_last[best_rel])
    if raw_cost >= inf * 0.5:
        return 1.0, 0
    norm_dist = raw_cost / float(n)
    return float(norm_dist), best_j + 1


def _load_templates_doc() -> Optional[dict[str, Any]]:
    global _CACHE_MTIME, _CACHE_DATA
    if not WAKE_TEMPLATES_FILE.exists():
        _CACHE_MTIME = -1.0
        _CACHE_DATA = None
        return None
    try:
        mt = WAKE_TEMPLATES_FILE.stat().st_mtime
        if mt == _CACHE_MTIME and _CACHE_DATA is not None:
            return _CACHE_DATA
        data = json.loads(WAKE_TEMPLATES_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _CACHE_MTIME = mt
            _CACHE_DATA = data
            return data
        return None
    except Exception:
        return None


def enroll_wake_templates(
    wake_word: str,
    clips: list[np.ndarray],
    whisper_transcripts: Optional[list[str]] = None,
    sample_rate: int = 16000,
) -> dict[str, Any]:
    """Guarda plantillas acústicas DTW + alias fonéticos observados para `wake_word`."""
    global _CACHE_MTIME, _CACHE_DATA
    ww = _norm_txt(wake_word)
    if not ww:
        return {"ok": False, "message": "Wake word vacía."}

    seqs: list[np.ndarray] = []
    for c in clips or []:
        arr = np.asarray(c, dtype=np.int16).reshape(-1)
        seq, _ = extract_wake_mfcc_seq(arr, sample_rate=sample_rate, trim=True, max_sec=2.0)
        if seq is not None and 6 <= seq.shape[0] <= 95:
            seqs.append(seq)
    if not seqs:
        return {"ok": False, "message": "No se extrajeron plantillas acústicas válidas (audio muy corto o silencioso)."}

    # Auto-calibrar umbral DTW midiendo distancia entre las propias repeticiones del usuario
    self_dists: list[float] = []
    if len(seqs) >= 2:
        for i in range(len(seqs)):
            for j in range(len(seqs)):
                if i == j:
                    continue
                d, _ = subsequence_dtw_distance(seqs[i], seqs[j])
                if d < 0.99:
                    self_dists.append(d)
    avg_self = float(np.mean(self_dists)) if self_dists else 0.24
    max_self = float(np.max(self_dists)) if self_dists else 0.30
    # Umbral estricto para evitar falsos positivos pero cómodo para la pronunciación real del usuario
    threshold = round(min(0.46, max(0.24, max(avg_self * 1.40 + 0.04, max_self + 0.05))), 3)

    # Extraer alias fonéticos no ambiguos observados en Whisper durante la calibración
    learned: list[str] = []
    seen_al: set[str] = {ww}
    for tr in whisper_transcripts or []:
        nt = _norm_txt(tr)
        if not nt or nt in seen_al:
            continue
        toks = nt.split()
        if 1 <= len(toks) <= 3 and len(nt) >= 3 and nt not in _STOP_ALIASES:
            if not all(tk in _STOP_ALIASES for tk in toks):
                seen_al.add(nt)
                learned.append(nt)

    entry: dict[str, Any] = {
        "wake_word": ww,
        "count": len(seqs),
        "self_dist": round(avg_self, 3),
        "threshold": threshold,
        "learned_aliases": learned[:8],
        "templates": [[[round(float(v), 4) for v in row] for row in s] for s in seqs[:6]],
    }
    prev_doc = _load_templates_doc() or {}
    by_wake: dict[str, Any] = {}
    if isinstance(prev_doc.get("by_wake"), dict):
        by_wake = dict(prev_doc["by_wake"])
    elif prev_doc.get("wake_word") and prev_doc.get("templates"):
        old_ww = _norm_txt(str(prev_doc.get("wake_word") or ""))
        if old_ww:
            by_wake[old_ww] = {
                "wake_word": old_ww,
                "count": int(prev_doc.get("count", len(prev_doc.get("templates") or []))),
                "self_dist": prev_doc.get("self_dist"),
                "threshold": float(prev_doc.get("threshold", 0.34)),
                "learned_aliases": list(prev_doc.get("learned_aliases") or []),
                "templates": prev_doc.get("templates") or [],
            }
    by_wake[ww] = entry

    doc: dict[str, Any] = {
        "version": 2,
        "wake_word": ww,
        "count": len(seqs),
        "self_dist": round(avg_self, 3),
        "threshold": threshold,
        "learned_aliases": learned[:8],
        "templates": entry["templates"],
        "by_wake": by_wake,
    }
    WAKE_TEMPLATES_FILE.parent.mkdir(parents=True, exist_ok=True)
    WAKE_TEMPLATES_FILE.write_text(json.dumps(doc), encoding="utf-8")
    _CACHE_DATA = doc
    _CACHE_MTIME = WAKE_TEMPLATES_FILE.stat().st_mtime

    return {
        "ok": True,
        "wake_word": ww,
        "count": len(seqs),
        "self_dist": round(avg_self, 3),
        "threshold": threshold,
        "learned_aliases": learned[:8],
        "trained_words": sorted(by_wake.keys()),
        "message": (
            f"✓ {len(seqs)} plantillas acústicas guardadas para '{ww}' "
            f"(umbral DTW={threshold:.2f}, alias aprendidos={len(learned[:8])})."
        ),
    }


def _iter_matching_entries(
    doc: dict[str, Any],
    expected_wake: str = "",
    allowed_keywords: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Devuelve todas las entradas de plantillas aplicables al personaje/keywords activas."""
    candidates: list[dict[str, Any]] = []
    if isinstance(doc.get("by_wake"), dict) and doc["by_wake"]:
        candidates = [v for v in doc["by_wake"].values() if isinstance(v, dict) and v.get("templates")]
    elif doc.get("templates"):
        candidates = [doc]

    allowed_norms = [_norm_txt(k) for k in (allowed_keywords or []) if _norm_txt(k)]
    exp_ww = _norm_txt(expected_wake)
    if exp_ww and exp_ww not in allowed_norms:
        allowed_norms.append(exp_ww)
    if not allowed_norms:
        return candidates

    out: list[dict[str, Any]] = []
    for entry in candidates:
        stored_ww = _norm_txt(str(entry.get("wake_word") or ""))
        if not stored_ww:
            continue
        if any(stored_ww == ak or stored_ww in ak or ak in stored_ww for ak in allowed_norms):
            out.append(entry)
    return out


def match_wake_template(
    audio_int16: np.ndarray,
    sample_rate: int = 16000,
    expected_wake: str = "",
    allowed_keywords: Optional[list[str]] = None,
) -> tuple[bool, float, float]:
    """Compara el inicio de `audio_int16` con todas las plantillas acústicas enroladas activas.

    Retorna `(coincide, mejor_distancia, fin_en_segundos)`.
    """
    doc = _load_templates_doc()
    if doc is None:
        return False, 1.0, 0.0
    entries = _iter_matching_entries(doc, expected_wake=expected_wake, allowed_keywords=allowed_keywords)
    if not entries:
        return False, 1.0, 0.0

    q_seq, start_off_s = extract_wake_mfcc_seq(audio_int16, sample_rate=sample_rate, trim=True, max_sec=2.4)
    if q_seq is None:
        return False, 1.0, 0.0

    best_dist = 1.0
    best_end_f = 0
    matched_any = False
    for entry in entries:
        thr = float(entry.get("threshold", 0.34))
        for rt in entry.get("templates") or []:
            tpl = np.asarray(rt, dtype=np.float32)
            if tpl.ndim != 2 or tpl.shape[1] != 26:
                continue
            dist, end_f = subsequence_dtw_distance(tpl, q_seq)
            if dist < best_dist:
                best_dist = dist
                best_end_f = end_f
            if dist <= thr:
                matched_any = True

    end_sec = start_off_s + best_end_f * 0.02
    return matched_any, round(best_dist, 3), round(end_sec, 3)


def get_learned_wake_aliases(
    expected_wake: str = "",
    allowed_keywords: Optional[list[str]] = None,
) -> list[str]:
    doc = _load_templates_doc()
    if doc is None:
        return []
    entries = _iter_matching_entries(doc, expected_wake=expected_wake, allowed_keywords=allowed_keywords)
    out: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        for a in entry.get("learned_aliases") or []:
            s = str(a).strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def get_wake_templates_info() -> dict[str, Any]:
    doc = _load_templates_doc()
    if doc is None:
        return {"enrolled": False, "wake_word": "", "count": 0, "threshold": 0.34, "learned_aliases": [], "trained_words": [], "trained_counts": {}}
    by_wake = doc.get("by_wake") if isinstance(doc.get("by_wake"), dict) else {}
    trained = sorted(by_wake.keys()) if by_wake else ([str(doc.get("wake_word"))] if doc.get("wake_word") else [])
    trained_counts = (
        {k: int(v.get("count", len(v.get("templates") or []))) for k, v in sorted(by_wake.items()) if isinstance(v, dict)}
        if by_wake
        else ({str(doc.get("wake_word")): int(doc.get("count", len(doc.get("templates") or [])))} if doc.get("wake_word") else {})
    )
    total_cnt = sum(trained_counts.values()) if trained_counts else int(doc.get("count", len(doc.get("templates") or [])))
    return {
        "enrolled": bool(doc.get("templates") or by_wake),
        "wake_word": str(doc.get("wake_word") or ""),
        "count": total_cnt,
        "self_dist": doc.get("self_dist"),
        "threshold": float(doc.get("threshold", 0.34)),
        "learned_aliases": list(doc.get("learned_aliases") or []),
        "trained_words": trained,
        "trained_counts": trained_counts,
    }


def clear_wake_templates() -> bool:
    global _CACHE_MTIME, _CACHE_DATA
    try:
        _CACHE_MTIME = -1.0
        _CACHE_DATA = None
        if WAKE_TEMPLATES_FILE.exists():
            WAKE_TEMPLATES_FILE.unlink()
        return True
    except Exception:
        return False
