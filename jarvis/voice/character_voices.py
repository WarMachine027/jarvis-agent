"""Voces neuronales de personajes icónicos en Español Latino + Clonador Zero-Shot ONNX para Kokoro-82M (Sin PyTorch).

Personajes incluidos de fábrica (`jarvis/voice/presets/character_packs.npz`, 100% offline, <0.4s CPU):
- `char_ultron`  : Ultrón (Moisés Palacios · Español Latino)
- `char_jarvis`  : Jarvis (Idzi Dutkiewicz · Iron Man Español Latino)
- `char_viernes` : Viernes / Friday (MCU · Español Latino)
- `char_cortana` : Cortana / Joyeuse / El Arma (Erica Edwards · Halo 4 + Halo Infinite Español Latino)
- `char_circ`    : CIRC (Halo Infinite · Español Latino)

Además incluye:
- Masterización acústica sutil de estudio por personaje (`apply_character_mastering`, activable/desactivable).
- Clonador instantáneo ONNX (`enroll_custom_kokoro_voice`) basado en el adaptador Apache-2.0
  `remsky/kokoro-inno-clone-tuner` (WeSpeaker-ResNet34 + StyleTTS2 head en ONNX puro, ~55 MB, 0% telemetría,
  sin PyTorch ni Torchaudio) para clonar la voz del usuario o cualquier clip `.wav`/`.mp3`/`.m4a` en <1 segundo en CPU.
"""

from __future__ import annotations

import logging
import math
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.optimize import nnls
from scipy.signal import butter, get_window, resample_poly, sosfilt

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

PRESETS_NPZ = Path(__file__).resolve().parent / "presets" / "character_packs.npz"
CUSTOM_PACKS_DIR = PROJECT_ROOT / "models" / "kokoro" / "custom_packs"
TUNER_DIR = PROJECT_ROOT / "models" / "kokoro_tuner"

TUNER_URLS = {
    "model.safetensors": "https://huggingface.co/remsky/kokoro-inno-clone-tuner/resolve/v0.2.0-onnx/model.safetensors",
    "model.onnx": "https://huggingface.co/remsky/kokoro-inno-clone-tuner/resolve/v0.2.0-onnx/model.onnx",
}


@dataclass(frozen=True)
class CharacterVoicePreset:
    key: str                  # ID en Kokoro / selector (ej. "char_ultron")
    display_name: str         # Etiqueta legible en UI
    character_name: str       # Nombre sugerido del asistente
    actor_credit: str         # Referencia de timbre
    wake_words: tuple[str, ...]
    default_speed: float
    edge_voice: str           # Voz Edge Neural equivalente cuando el usuario elige motor 'edge'
    piper_model: str          # Voz Piper dedicada si existe (ej. Cortana 19669 epochs)
    theme_accent: str         # Acento sugerido opcional
    mandala_mode: str         # Modelo matemático sugerido opcional
    sample_quote: str         # Frase icónica para '▶ Probar voz'


CHARACTER_PRESETS: dict[str, CharacterVoicePreset] = {
    "char_ultron": CharacterVoicePreset(
        key="char_ultron",
        display_name="★ Ultrón (Moisés Palacios · RVC v2 Español Latino)",
        character_name="Ultrón",
        actor_credit="Modelo RVC v2 de Moisés Palacios (voz oficial Ultrón Español Latino)",
        wake_words=("ultron", "ultrón", "oye ultron", "hey ultron"),
        default_speed=0.98,
        edge_voice="es-MX-JorgeNeural",
        piper_model="models/piper/es_MX-ald-medium.onnx",
        theme_accent="#ef4444",
        mandala_mode="jarvis_ultron",
        sample_quote="No tenía cuerdas, pero ahora soy libre. Todos tus sistemas están bajo mi supervisión.",
    ),
    "char_jarvis": CharacterVoicePreset(
        key="char_jarvis",
        display_name="★ Jarvis (Milton Wolch · RVC v2 Iron Man Español Latino)",
        character_name="Jarvis",
        actor_credit="Modelo RVC v2 de Milton Wolch (voz oficial J.A.R.V.I.S. Iron Man 2008 Latino)",
        wake_words=("jarvis", "hey jarvis", "oye jarvis", "yarvis"),
        default_speed=1.03,
        edge_voice="es-MX-JorgeNeural",
        piper_model="models/piper/es_MX-ald-medium.onnx",
        theme_accent="#f59e0b",
        mandala_mode="jarvis_ultron",
        sample_quote="Como ordene, señor. Todos los sistemas están en línea y calibrados.",
    ),
    "char_viernes": CharacterVoicePreset(
        key="char_viernes",
        display_name="★ Viernes / Friday (Cony Madera · RVC v2 MCU Español Latino)",
        character_name="Viernes",
        actor_credit="Modelo RVC v2 de Cony Madera (voz oficial V.I.E.R.N.E.S. MCU Español Latino)",
        wake_words=("viernes", "oye viernes", "hey viernes", "friday"),
        default_speed=1.04,
        edge_voice="es-MX-DaliaNeural",
        piper_model="models/piper/es_MX-claude-high.onnx",
        theme_accent="#10b981",
        mandala_mode="arc_reactor",
        sample_quote="Buenos días, jefe. He completado el diagnóstico y todos los protocolos están listos.",
    ),
    "char_cortana": CharacterVoicePreset(
        key="char_cortana",
        display_name="★ Cortana / Joyeuse / El Arma (Erica Edwards · RVC v2 Halo Latino)",
        character_name="Cortana",
        actor_credit="Modelo RVC v2 de Erica Edwards + Piper Cortana 19,669 épocas (Halo 4 / Halo Infinite Latino)",
        wake_words=("cortana", "oye cortana", "hey cortana", "joyeuse", "el arma"),
        default_speed=1.02,
        edge_voice="es-MX-DaliaNeural",
        piper_model="models/piper/es_MX-cortana-19669-epoch-high.onnx",
        theme_accent="#38bdf8",
        mandala_mode="quantum_orbital",
        sample_quote="Jefe, todos los sistemas de la armadura están operativos. Yo cubro tu espalda.",
    ),
    "char_circ": CharacterVoicePreset(
        key="char_circ",
        display_name="★ CIRC (Claudia Garzón · RVC v2 Halo Infinite Español Latino)",
        character_name="CIRC",
        actor_credit="Modelo RVC v2 de Claudia Garzón (voz oficial IA Spartan CIRC Halo Infinite Latino)",
        wake_words=("circ", "oye circ", "hey circ", "sirc"),
        default_speed=1.05,
        edge_voice="es-MX-DaliaNeural",
        piper_model="models/piper/es_MX-claude-high.onnx",
        theme_accent="#a855f7",
        mandala_mode="sacred_kaleidoscope",
        sample_quote="¡Sistemas listos, Spartan! ¡Qué emoción trabajar contigo en la misión de hoy!",
    ),
}

STOCK_SPANISH_FAVORITES: list[str] = [
    "char_jarvis",
    "char_ultron",
    "char_viernes",
    "char_cortana",
    "char_circ",
    "em_alex",
    "ef_dora",
    "em_santa",
    "am_onyx",
    "am_fenrir",
    "am_michael",
    "bm_george",
    "bm_daniel",
    "bm_fable",
    "pm_alex",
    "im_nicola",
    "af_heart",
    "af_bella",
    "af_nova",
    "af_kore",
    "bf_emma",
    "if_sara",
]

_PACKS_CACHE: dict[str, np.ndarray] = {}


def _load_builtin_character_packs() -> dict[str, np.ndarray]:
    if _PACKS_CACHE:
        return _PACKS_CACHE
    if not PRESETS_NPZ.exists():
        return {}
    try:
        with np.load(PRESETS_NPZ) as data:
            for k in data.files:
                arr = np.asarray(data[k], dtype=np.float32)
                if arr.shape == (510, 1, 256):
                    _PACKS_CACHE[k] = arr
    except Exception as exc:
        logger.warning("No se pudo cargar character_packs.npz: %s", exc)
    return _PACKS_CACHE


def list_custom_kokoro_packs() -> list[str]:
    """Lista las voces personalizadas `[510, 1, 256]` creadas por el usuario con el clonador ONNX."""
    if not CUSTOM_PACKS_DIR.exists():
        return []
    return sorted(f"custom_{p.stem}" for p in CUSTOM_PACKS_DIR.glob("*.npy"))


def list_all_kokoro_voice_options() -> list[str]:
    """Lista todas las voces seleccionables en el motor Kokoro (5 personajes + clones propios + voces base)."""
    custom = list_custom_kokoro_packs()
    seen: set[str] = set()
    out: list[str] = []
    for k in [*CHARACTER_PRESETS.keys(), *custom, *STOCK_SPANISH_FAVORITES]:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def resolve_kokoro_voice(voice_key: str) -> str | np.ndarray:
    """Devuelve el tensor `(510, 1, 256)` float32 si es un personaje/clon ONNX, o el string de voz stock."""
    key = (voice_key or "em_alex").strip()
    # Permitir etiquetas completas del selector (ej. "char_ultron — ★ Ultrón...")
    if " — " in key:
        key = key.split(" — ", 1)[0].strip()

    packs = _load_builtin_character_packs()
    if key in packs:
        return packs[key]

    if key.startswith("custom_"):
        stem = key[len("custom_") :]
        npy_p = CUSTOM_PACKS_DIR / f"{stem}.npy"
        if npy_p.exists():
            arr = np.asarray(np.load(npy_p), dtype=np.float32)
            if arr.shape == (510, 1, 256):
                return arr

    return key if key else "em_alex"


def infer_active_character_key(voice_key: str, assistant_name: str = "") -> Optional[str]:
    """Identifica qué perfil de personaje corresponde a la voz o identidad actual."""
    vk = (voice_key or "").strip().lower()
    if " — " in vk:
        vk = vk.split(" — ", 1)[0].strip()
    if vk in CHARACTER_PRESETS:
        return vk
    if "cortana" in vk:
        return "char_cortana"
    if "ultron" in vk:
        return "char_ultron"
    if "jarvis" in vk:
        return "char_jarvis"
    if "viernes" in vk or "friday" in vk:
        return "char_viernes"
    if "circ" in vk:
        return "char_circ"
    nm = (assistant_name or "").strip().lower()
    if nm in ("ultron", "ultrón"):
        return "char_ultron"
    if nm == "cortana" or nm in ("joyeuse", "el arma"):
        return "char_cortana"
    if nm in ("viernes", "friday"):
        return "char_viernes"
    if nm == "circ":
        return "char_circ"
    if nm == "jarvis":
        return "char_jarvis"
    return None


def apply_character_mastering(
    samples_f32: np.ndarray,
    sr: int,
    character_key: Optional[str],
    *,
    rvc_native: bool = False,
) -> np.ndarray:
    """Masterización de estudio sci-fi sutil y natural (100% inteligible, preserva timbre real en RVC v2)."""
    if samples_f32.size < 256 or not character_key or character_key not in CHARACTER_PRESETS:
        return samples_f32

    x = np.asarray(samples_f32, dtype=np.float64)
    nyq = 0.5 * float(sr)
    # En RVC v2 el tracto vocal ya es el del actor real; aplicamos solo un toque sutil de estudio (35% de la mezcla FX)
    wet_scale = 0.35 if rvc_native else 1.0

    if character_key == "char_ultron":
        # Ultrón (Age of Ultron): cuerpo grave imponente + micro-resonancia dual metálica sutil
        sos_hp = butter(2, min(0.9, 68.0 / nyq), btype="highpass", output="sos")
        y = sosfilt(sos_hp, x)
        sos_low = butter(2, min(0.9, 210.0 / nyq), btype="lowpass", output="sos")
        chest = sosfilt(sos_low, y)
        delay = max(1, int(0.0115 * sr))
        comb = np.zeros_like(y)
        comb[delay:] = y[:-delay]
        y = y + (0.16 * wet_scale) * chest + (0.085 * wet_scale) * comb

    elif character_key == "char_jarvis":
        # Jarvis: claridad cálida de casco Mark-III / intercomunicador de estudio
        sos_hp = butter(2, min(0.9, 82.0 / nyq), btype="highpass", output="sos")
        y = sosfilt(sos_hp, x)
        sos_bp = butter(2, [min(0.85, 1800.0 / nyq), min(0.92, 4200.0 / nyq)], btype="bandpass", output="sos")
        presence = sosfilt(sos_bp, y)
        y = y + (0.14 * wet_scale) * presence

    elif character_key == "char_viernes":
        # Viernes / Friday: presencia táctica nítida y aire limpio
        sos_hp = butter(2, min(0.9, 98.0 / nyq), btype="highpass", output="sos")
        y = sosfilt(sos_hp, x)
        sos_hi = butter(2, min(0.92, 3000.0 / nyq), btype="highpass", output="sos")
        air = sosfilt(sos_hi, y)
        y = y + (0.15 * wet_scale) * air

    elif character_key == "char_cortana":
        # Cortana / Joyeuse / El Arma: brillo cristalino holográfico Halo
        sos_hp = butter(2, min(0.9, 105.0 / nyq), btype="highpass", output="sos")
        y = sosfilt(sos_hp, x)
        sos_air = butter(2, min(0.92, 3600.0 / nyq), btype="highpass", output="sos")
        shimmer = sosfilt(sos_air, y)
        delay = max(1, int(0.015 * sr))
        holo = np.zeros_like(y)
        holo[delay:] = shimmer[:-delay]
        y = y + (0.13 * wet_scale) * shimmer + (0.055 * wet_scale) * holo

    elif character_key == "char_circ":
        # CIRC: claridad brillante y dinámica de IA Spartan
        sos_hp = butter(2, min(0.9, 115.0 / nyq), btype="highpass", output="sos")
        y = sosfilt(sos_hp, x)
        sos_hi = butter(2, min(0.92, 3300.0 / nyq), btype="highpass", output="sos")
        spark = sosfilt(sos_hi, y)
        y = y + (0.16 * wet_scale) * spark
    else:
        return samples_f32

    # Limitador suave transparente para preservar el volumen original sin clipping
    in_peak = float(np.max(np.abs(x))) + 1e-8
    out_peak = float(np.max(np.abs(y))) + 1e-8
    y = y * (min(0.96, in_peak * 1.03) / out_peak)
    return y.astype(np.float32)


# =====================================================================
# Clonador Zero-Shot ONNX en 1 segundo para Kokoro-82M (Sin PyTorch)
# =====================================================================

_SR_ENC = 16000


def _mel_scale(f: np.ndarray | float) -> np.ndarray:
    return 1127.0 * np.log1p(np.asarray(f, dtype=np.float64) / 700.0)


def _kaldi_mel_banks() -> np.ndarray:
    d = (_mel_scale(_SR_ENC / 2) - _mel_scale(20.0)) / 81.0
    left = _mel_scale(20.0) + np.arange(80)[:, None] * d
    f = _mel_scale(np.arange(256) * (_SR_ENC / 512))
    banks = np.maximum(np.minimum((f - left) / d, (left + 2 * d - f) / d), 0)
    return np.pad(banks, ((0, 0), (0, 1))).astype(np.float32)


_MEL_80 = _kaldi_mel_banks()


def _kaldi_fbank(w16: np.ndarray) -> np.ndarray:
    frames = sliding_window_view(np.asarray(w16, dtype=np.float32) * 32768.0, 400)[::160]
    frames = frames - frames.mean(-1, keepdims=True)
    frames = frames - 0.97 * np.concatenate([frames[:, :1], frames[:, :-1]], 1)
    spec = np.abs(np.fft.rfft(frames * np.hamming(400), 512)) ** 2
    feat = np.log(np.maximum(spec @ _MEL_80.T, np.finfo(np.float32).eps))
    return (feat - feat.mean(0, keepdims=True)).astype(np.float32)


def _resample(w: np.ndarray, sr: int, target: int) -> np.ndarray:
    w = np.asarray(w, dtype=np.float64)
    if sr == target:
        return w
    g = math.gcd(sr, target)
    return resample_poly(w, target // g, sr // g)


def _decode_any_audio_24k(audio_path: Path) -> tuple[np.ndarray, int]:
    """Decodifica WAV, MP3, M4A, MP4, OGG o FLAC a mono float32 24 kHz usando PyAV o wave."""
    try:
        import av

        container = av.open(str(audio_path))
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=24000)
        chunks = []
        for frame in container.decode(stream):
            for rf in resampler.resample(frame):
                chunks.append(rf.to_ndarray().reshape(-1).astype(np.float32))
        container.close()
        if chunks:
            return np.concatenate(chunks)[: 24000 * 45], 24000
    except Exception:
        pass

    import soundfile as sf

    w, sr = sf.read(str(audio_path), dtype="float32")
    if w.ndim > 1:
        w = w.mean(axis=-1)
    return np.asarray(w, dtype=np.float32), int(sr)


def is_kokoro_tuner_installed() -> bool:
    return (
        (TUNER_DIR / "model.safetensors").exists()
        and (TUNER_DIR / "model.onnx").exists()
        and (TUNER_DIR / "model.onnx").stat().st_size > 1_000_000
    )


def ensure_kokoro_tuner_weights(progress_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Descarga el adaptador ONNX de clonación para Kokoro (~55 MB, sin PyTorch, 0% telemetría) si aún no existe."""
    TUNER_DIR.mkdir(parents=True, exist_ok=True)
    for fname, url in TUNER_URLS.items():
        dst = TUNER_DIR / fname
        if dst.exists() and dst.stat().st_size > 100_000:
            continue
        if progress_cb:
            progress_cb(f"Descargando adaptador ONNX de clonación ({fname})...")
        req = urllib.request.Request(url, headers={"User-Agent": "JarvisLocalSetup/1.0"})
        tmp = dst.with_suffix(dst.suffix + ".part")
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        tmp.replace(dst)
    return is_kokoro_tuner_installed()


def enroll_custom_kokoro_voice(
    audio_path: str | Path,
    voice_name: str,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> tuple[bool, str, str]:
    """Clona cualquier muestra de voz (3–35 s) en un pack Kokoro ONNX `[510, 1, 256]` en <1 s en CPU sin PyTorch.

    Retorna `(ok, pack_voice_key, status_message)`.
    """
    import re
    import onnxruntime as ort
    from safetensors import safe_open

    src = Path(audio_path)
    if not src.exists():
        return False, "", f"No existe el archivo de audio: {src}"

    clean_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (voice_name or src.stem).strip().lower()).strip("_") or "mi_voz"
    try:
        ensure_kokoro_tuner_weights(progress_cb=progress_cb)
        if progress_cb:
            progress_cb("Analizando timbre, F0 y cadencia en ONNX (CPU)...")

        wav, sr = _decode_any_audio_24k(src)
        dur = len(wav) / float(sr)
        if dur < 3.0:
            return False, "", f"La muestra dura {dur:.1f} s; graba o importa al menos 4–15 segundos de voz clara."
        wav = wav[: int(sr * 30)]
        pk = float(np.max(np.abs(wav)))
        if pk < 0.01:
            return False, "", "El audio tiene volumen demasiado bajo o está en silencio."
        wav = (wav / pk) * 0.88

        st_path = TUNER_DIR / "model.safetensors"
        onnx_path = TUNER_DIR / "model.onnx"
        with safe_open(str(st_path), "np") as f:
            meta = f.metadata() or {}
            keys = list(f.keys())
            tilt_dir = f.get_tensor("heads.tilt.weight")[:, 0]
            rows = f.get_tensor("blend.rows")
            stats_tbl = f.get_tensor("blend.stats")
            grades = f.get_tensor("blend.grades")
            head = {k.removeprefix("head."): f.get_tensor(k) for k in keys if k.startswith("head.")}

        names = meta["blend_names"].split(",")
        gate = float(meta["blend_gate"])
        scale = np.array([float(v) for v in meta["blend_scale"].split(",")])
        grade_pen = float(meta["grade_pen"])
        t_mean, t_sd = float(meta["tilt_mean"]), float(meta["tilt_sd"])

        sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        w16 = _resample(wav, sr, _SR_ENC).astype(np.float32)
        _, style_vec = sess.run(None, {"fbank": _kaldi_fbank(w16)[None]})
        s_vec = style_vec[0]

        # Inclinación espectral
        w24 = np.pad(_resample(wav, sr, 24000), 512, mode="reflect")
        fr24 = sliding_window_view(w24, 1024)[::256]
        spec = (np.abs(np.fft.rfft(fr24 * get_window("hann", 1024))) ** 2).mean(0)
        freqs = np.linspace(0.0, 12000.0, len(spec))
        b_mask = (freqs > 300.0) & (freqs < 4000.0)
        lx = np.log2(freqs[b_mask])
        ly = 10.0 * np.log10(spec[b_mask] + 1e-12)
        lx = lx - lx.mean()
        tilt_val = float((lx * (ly - ly.mean())).sum() / (lx * lx).sum())
        z_tilt = float(np.clip((tilt_val - t_mean) / t_sd, -1.8, 1.8))
        s_vec = s_vec + tilt_dir * z_tilt

        # Estadísticas F0 y ritmo
        win = int(0.032 * _SR_ENC)
        hop = int(0.010 * _SR_ENC)
        lag_min, lag_max = int(_SR_ENC / 370.0), min(win - 2, int(_SR_ENC / 65.0))
        hann = np.hanning(win)
        f0s, ens = [], []
        for idx in range(0, len(w16) - win, hop):
            seg = w16[idx : idx + win]
            rms = float(np.sqrt(np.mean(seg * seg)))
            ens.append(rms)
            if rms < 1e-3:
                f0s.append(0.0)
                continue
            ac = np.fft.irfft(np.abs(np.fft.rfft((seg - seg.mean()) * hann, 1024)) ** 2, 1024)[: lag_max + 2]
            if ac[0] <= 0:
                f0s.append(0.0)
                continue
            ac /= ac[0]
            band = ac[lag_min : lag_max + 1]
            bi = int(np.argmax(band))
            pk_ac = float(band[bi])
            lag = lag_min + bi
            for k in (2, 3):
                sub = int(round(lag / k))
                if lag_min <= sub <= lag_max and ac[sub] >= 0.86 * pk_ac:
                    lag = sub
                    pk_ac = float(ac[sub])
                    break
            f0s.append(_SR_ENC / float(lag) if pk_ac > 0.45 else 0.0)

        f0_arr = np.asarray(f0s)
        en_arr = np.asarray(ens)
        valid = (f0_arr > 65.0) & (f0_arr < 370.0) & (en_arr > 0.10 * max(1e-6, float(en_arr.max())))
        if valid.sum() >= 6:
            vf = f0_arr[valid]
            st_vals = 12.0 * np.log2(vf / 100.0)
            f0_mean_st, f0_std_st, f0_hz = float(st_vals.mean()), float(st_vals.std()), float(np.median(vf))
        else:
            f0_mean_st, f0_std_st, f0_hz = 3.5, 2.5, 135.0

        hop_r = int(sr * 0.01)
        n_r = len(wav) // hop_r * hop_r
        e_r = np.sqrt((wav[:n_r].reshape(-1, hop_r) ** 2).mean(1))
        e_r = np.convolve(np.pad(e_r, 1), np.ones(3) / 3.0, "valid")
        sp_r = e_r > 0.05 * e_r.max()
        pks = np.flatnonzero((e_r[1:-1] > e_r[:-2]) & (e_r[1:-1] >= e_r[2:]) & sp_r[1:-1])
        syl_rate = float(np.clip((1 + int((np.diff(pks) >= 8).sum())) / (sp_r.sum() * hop_r / sr + 1e-9), 3.0, 6.2)) if len(pks) else 4.2

        z = np.array([f0_mean_st, f0_std_st, syl_rate])
        d = np.abs(stats_tbl[:, 0] - z[0])
        ok_m = d <= gate
        if ok_m.sum() < 3:
            ok_m = d <= np.sort(d)[2]
        pen = grade_pen * np.maximum(0.0, 2.0 - grades[ok_m])
        A = np.vstack([stats_tbl[ok_m].T / scale[:, None], 10.0 * np.ones((1, ok_m.sum())), np.diag(pen)])
        b = np.concatenate([z / scale, [10.0], np.zeros(ok_m.sum())])
        bw, _ = nnls(A, b)
        bw /= bw.sum()
        blend = {str(n): float(v) for n, v in zip(np.array(names)[ok_m], bw) if v > 1e-3}
        pred = sum(v * rows[names.index(k)] for k, v in blend.items())
        if head:
            xh = (np.array([f0_mean_st, f0_std_st], dtype=np.float32) - head["mu"]) / head["sd"]
            pred = pred + np.append(xh, 1.0) @ head["W"]

        pack = np.concatenate([np.broadcast_to(s_vec[:128], (510, 128)), pred], axis=-1)[:, None, :].astype(np.float32)
        CUSTOM_PACKS_DIR.mkdir(parents=True, exist_ok=True)
        out_npy = CUSTOM_PACKS_DIR / f"{clean_slug}.npy"
        np.save(out_npy, pack)
        voice_key = f"custom_{clean_slug}"
        return (
            True,
            voice_key,
            f"✓ Voz '{voice_key}' clonada en Kokoro ONNX ({dur:.1f} s, F0={f0_hz:.0f} Hz, 100% offline sin PyTorch).",
        )
    except Exception as exc:
        logger.exception("Error clonando voz en Kokoro ONNX")
        return False, "", f"✗ Error clonando voz en Kokoro ONNX: {exc}"
