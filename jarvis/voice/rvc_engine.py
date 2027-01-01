"""Motor local 100% offline de Conversión de Voz Neuronal RVC v2 (PyTorch + ONNX Runtime + FAISS).

Convierte en tiempo real (<0.4s–0.8s en CPU Intel i5 / <0.05s en GPU RTX 5070, 0% telemetría) la prosodia
en español latino nativo hacia el tracto vocal real de los actores de doblaje:
- `char_ultron`  : Ultrón (Moisés Palacios · Español Latino)       -> `models/rvc/ultron/`
- `char_jarvis`  : Jarvis (Milton Wolch · Iron Man Español Latino) -> `models/rvc/jarvis/`
- `char_viernes` : Viernes / Friday (Cony Madera · MCU Latino)     -> `models/rvc/viernes/`
- `char_cortana` : Cortana / Joyeuse (Erica Edwards)               -> `models/rvc/cortana/`
- `char_circ`    : CIRC (Claudia Garzón · Halo Infinite Latino)    -> `models/rvc/circ/`
- `char_edith`   : E.D.I.T.H. (Claudia Beck · VisionQuest Latino)  -> `models/rvc/edith/`
- `rvc_<slug>`   : Cualquier paquete RVC v2 (.zip / .pth + .index) importado por el usuario en `models/rvc/custom/<slug>/`.

Arquitectura del motor (basada en RVC v2 / Applio MIT, sin fairseq, sin librosa, sin torchaudio):
1. ContentVec 768 Layer-12 en ONNX Runtime (`models/rvc/base/vec-768-layer-12.onnx`).
2. SwiftF0 ONNX (`models/rvc/base/swift.onnx`, 135 KB) con reparación de subarmónicos.
3. Búsqueda vectorial FAISS (`.index`) en memoria RAM con protección de consonantes sordas (`protect=0.33`).
4. Decodificador HiFi-GAN NSF (`Synthesizer`, 32k/40k/48k) en PyTorch (CUDA automático o CPU multihilo con weight_norm fusionado).
"""

from __future__ import annotations

import logging
import math
import os
import re
import shutil
import threading
import zipfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

RVC_ROOT = PROJECT_ROOT / "models" / "rvc"
RVC_BASE_DIR = RVC_ROOT / "base"
RVC_CUSTOM_DIR = RVC_ROOT / "custom"

CONTENTVEC_ONNX_PATH = RVC_BASE_DIR / "vec-768-layer-12.onnx"
SWIFT_F0_ONNX_PATH = RVC_BASE_DIR / "swift.onnx"

CONTENTVEC_ONNX_URL = "https://huggingface.co/NaruseMioShirakana/MoeSS-SUBModel/resolve/main/vec-768-layer-12.onnx"
SWIFT_F0_ONNX_URL = "https://huggingface.co/IAHispano/Applio/resolve/main/Resources/predictors/swift.onnx"

LRELU_SLOPE = 0.1


@dataclass(frozen=True)
class CharacterRVCProfile:
    character_key: str
    folder_name: str
    actor_name: str
    donor_gender: str          # "male" | "female"
    donor_piper_models: tuple[str, ...]
    donor_edge_voice: str
    pitch_shift: int           # Semitonos sobre la voz donante del mismo género
    index_rate: float = 0.78
    protect: float = 0.33
    rms_mix_rate: float = 0.25


CHARACTER_RVC_PROFILES: dict[str, CharacterRVCProfile] = {
    "char_ultron": CharacterRVCProfile(
        character_key="char_ultron",
        folder_name="ultron",
        actor_name="Moisés Palacios (Ultrón · Español Latino)",
        donor_gender="male",
        donor_piper_models=(
            "kokoro:em_alex",
            "models/piper/es_ES-davefx-medium.onnx",
            "models/piper/es_MX-ald-medium.onnx",
        ),
        donor_edge_voice="es-MX-JorgeNeural",
        pitch_shift=-4,
        index_rate=0.80,
        protect=0.45,
        rms_mix_rate=0.75,
    ),
    "char_jarvis": CharacterRVCProfile(
        character_key="char_jarvis",
        folder_name="jarvis",
        actor_name="Milton Wolch (J.A.R.V.I.S. Iron Man · Español Latino)",
        donor_gender="male",
        donor_piper_models=(
            "kokoro:em_alex",
            "models/piper/es_ES-davefx-medium.onnx",
            "models/piper/es_MX-ald-medium.onnx",
        ),
        donor_edge_voice="es-MX-JorgeNeural",
        pitch_shift=-5,
        index_rate=0.75,
        protect=0.45,
        rms_mix_rate=0.75,
    ),
    "char_viernes": CharacterRVCProfile(
        character_key="char_viernes",
        folder_name="viernes",
        actor_name="Cony Madera (V.I.E.R.N.E.S. MCU · Español Latino)",
        donor_gender="female",
        donor_piper_models=(
            "kokoro:ef_dora",
            "models/piper/es_MX-claude-high.onnx",
            "models/piper/es_MX-cortana-19669-epoch-high.onnx",
        ),
        donor_edge_voice="es-MX-DaliaNeural",
        pitch_shift=0,
        index_rate=0.65,
        protect=0.45,
        rms_mix_rate=0.75,
    ),
    "char_cortana": CharacterRVCProfile(
        character_key="char_cortana",
        folder_name="cortana",
        actor_name="Erica Edwards (Cortana / Joyeuse · Piper 19,669 ep en RVC)",
        donor_gender="female",
        donor_piper_models=(
            "models/rvc/cortana/es_MX-cortana-19669-epoch-high.onnx",
            "models/piper/es_MX-cortana-19669-epoch-high.onnx",
            "kokoro:ef_dora",
        ),
        donor_edge_voice="es-MX-DaliaNeural",
        pitch_shift=0,
        index_rate=0.50,
        protect=0.45,
        rms_mix_rate=0.75,
    ),
    "char_circ": CharacterRVCProfile(
        character_key="char_circ",
        folder_name="circ",
        actor_name="Claudia Garzón (CIRC · Halo Infinite Español Latino)",
        donor_gender="female",
        donor_piper_models=(
            "kokoro:ef_dora",
            "models/piper/es_MX-claude-high.onnx",
            "models/piper/es_MX-cortana-19669-epoch-high.onnx",
        ),
        donor_edge_voice="es-MX-DaliaNeural",
        pitch_shift=9,
        index_rate=0.85,
        protect=0.33,
        rms_mix_rate=0.25,
    ),
    "char_edith": CharacterRVCProfile(
        character_key="char_edith",
        folder_name="edith",
        actor_name="Claudia Beck (E.D.I.T.H. · VisionQuest Español Latino)",
        donor_gender="female",
        donor_piper_models=(
            "kokoro:ef_dora",
            "models/piper/es_MX-claude-high.onnx",
            "models/piper/es_MX-cortana-19669-epoch-high.onnx",
        ),
        donor_edge_voice="es-MX-DaliaNeural",
        pitch_shift=4,
        index_rate=0.60,
        protect=0.45,
        rms_mix_rate=0.75,
    ),
}


def clean_and_tighten_donor_16k(audio_16k: np.ndarray, max_pause_sec: float = 0.16) -> np.ndarray:
    """Recorta silencios muertos, acorta pausas largas de comas (<=0.16 s) y deja margen para consonantes finales ('s')."""
    w = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
    sr = 16000
    hop = 160  # 10 ms
    n = w.size // hop
    if n < 10:
        return w

    frames = w[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    pk = float(np.max(rms)) + 1e-9
    # Umbral bajo para conservar sibilantes finales ('s', 'f', 't')
    active = rms > max(0.004, pk * 0.025)
    if not np.any(active):
        return w

    first = max(0, int(np.argmax(active)) - 6)  # 60 ms al inicio para proteger sibilantes ('s' de "Sistemas")
    last = min(n, n - int(np.argmax(active[::-1])) + 9)  # +90 ms al final para proteger la 's' final
    active = active[first:last]
    frames = frames[first:last]

    max_gap_frames = max(6, int(round(max_pause_sec / 0.01)))
    keep_chunks: list[np.ndarray] = []
    i = 0
    m = len(active)
    while i < m:
        if active[i]:
            j = i
            while j < m and active[j]:
                j += 1
            keep_chunks.append(frames[i:j].reshape(-1))
            i = j
        else:
            j = i
            while j < m and not active[j]:
                j += 1
            gap_len = j - i
            if gap_len <= max_gap_frames:
                keep_chunks.append(frames[i:j].reshape(-1))
            else:
                # Acortar pausa larga de puntuación conservando una respiración natural limpia
                keep_chunks.append(np.zeros(max_gap_frames * hop, dtype=np.float32))
            i = j
    if not keep_chunks:
        return w
    out = np.concatenate(keep_chunks).astype(np.float32)
    # 60 ms de margen inicial + 70 ms de cola silenciosa limpia para que ContentVec/HiFiGAN jamás recorten consonantes
    return np.concatenate([np.zeros(int(sr * 0.06), dtype=np.float32), out, np.zeros(int(sr * 0.07), dtype=np.float32)])


def apply_studio_denoise_gate(wav: np.ndarray, sr: int) -> np.ndarray:
    """Compuerta suave de ruido + filtro subsónico + de-hiss ultrasuave (>10.5 kHz) para fondo negro de estudio."""
    x = np.asarray(wav, dtype=np.float32).reshape(-1)
    if x.size < 400:
        return x

    from scipy import signal
    # 1. Filtro paso alto limpio (70 Hz) + paso bajo suave (10.5 kHz) para eliminar siseo digital de HiFi-GAN
    nyq = 0.5 * float(sr)
    sos_bp = signal.butter(
        3,
        [min(0.85, 70.0 / nyq), min(0.95, 10500.0 / nyq)],
        btype="bandpass",
        output="sos",
    )
    y = signal.sosfiltfilt(sos_bp, x).astype(np.float32)

    # 2. Compuerta suave por envolvente RMS de 15 ms usando uniform_filter1d O(N) (~103x más rápido que np.convolve)
    win = max(64, int(sr * 0.015))
    if y.size > win * 2:
        from scipy.ndimage import uniform_filter1d

        sq = uniform_filter1d(y * y, size=win, mode="nearest")
        rms = np.sqrt(np.maximum(sq, 1e-12))
        ref_pk = float(np.percentile(rms, 92)) + 1e-9
        # Umbral de estudio (5.0% del habla): conserva sibilantes suaves ('s', 'z') y deja el fondo en silencio real
        open_thr = max(0.0040, ref_pk * 0.050)
        close_thr = open_thr * 0.35
        gain = np.clip((rms - close_thr) / max(1e-6, open_thr - close_thr), 0.0, 1.0)
        # Suavizado temporal (attack/release) de 22 ms para evitar bombeo o cortes bruscos
        sm_win = max(32, int(sr * 0.022))
        gain = uniform_filter1d(gain, size=sm_win, mode="nearest")
        gain = np.clip(gain * 1.18, 0.0, 1.0)
        y = y * gain
    return y.astype(np.float32)


def resample_audio_fast(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Remuestreo polifásico rápido y de alta precisión con scipy (sin librosa ni soxr)."""
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0 or orig_sr == target_sr or orig_sr <= 0 or target_sr <= 0:
        return arr
    from scipy import signal
    frac = Fraction(int(target_sr), int(orig_sr)).limit_denominator(1000)
    out = signal.resample_poly(arr, frac.numerator, frac.denominator)
    return np.asarray(out, dtype=np.float32)


def find_rvc_model_files(folder: Path) -> tuple[Optional[Path], Optional[Path]]:
    """Busca el archivo `.pth` principal y su `.index`, priorizando `<carpeta>.pth` y `added_<carpeta>_v2.index`."""
    if not folder.exists():
        return None, None
    pths = [
        p for p in folder.rglob("*.pth")
        if p.is_file() and p.stat().st_size > 5_000_000 and not p.name.startswith(("D_", "G_0"))
    ]
    if not pths:
        return None, None
    canonical_pth = folder / f"{folder.name}.pth"
    if canonical_pth.is_file() and canonical_pth.stat().st_size > 5_000_000:
        best_pth = canonical_pth
    else:
        # Priorizar archivos recientes sin sufijos legacy (ej. jarvis_test.pth)
        non_legacy = [p for p in pths if p.name.lower() not in ("jarvis_test.pth", "model.pth", "ultrones.pth")]
        pool_pth = non_legacy if non_legacy else pths
        pool_pth.sort(key=lambda p: (p.stat().st_mtime, p.stat().st_size), reverse=True)
        best_pth = pool_pth[0]

    idxs = [p for p in folder.rglob("*.index") if p.is_file() and p.stat().st_size > 32_000]
    best_idx: Optional[Path] = None
    if idxs:
        canonical_idx = folder / f"added_{folder.name}_v2.index"
        if canonical_idx.is_file() and canonical_idx.stat().st_size > 32_000:
            best_idx = canonical_idx
        else:
            added = [p for p in idxs if p.name.lower().startswith("added_") or not p.name.lower().startswith("trained_")]
            pool = added if added else idxs
            pool.sort(key=lambda p: p.stat().st_size, reverse=True)
            best_idx = pool[0]
    return best_pth, best_idx


def resolve_rvc_voice_files(voice_key: str) -> tuple[Optional[Path], Optional[Path], Optional[CharacterRVCProfile]]:
    """Resuelve `(pth_path, index_path, profile)` para un personaje o modelo RVC personalizado."""
    vk = (voice_key or "").strip()
    if " — " in vk:
        vk = vk.split(" — ", 1)[0].strip()
    vk_low = vk.lower()

    # Mapeo directo por clave de personaje o nombre de carpeta
    alias_map = {
        "char_ultron": "char_ultron",
        "rvc_ultron": "char_ultron",
        "ultron": "char_ultron",
        "char_jarvis": "char_jarvis",
        "rvc_jarvis": "char_jarvis",
        "jarvis": "char_jarvis",
        "char_viernes": "char_viernes",
        "rvc_viernes": "char_viernes",
        "viernes": "char_viernes",
        "friday": "char_viernes",
        "char_cortana": "char_cortana",
        "rvc_cortana": "char_cortana",
        "cortana": "char_cortana",
        "joyeuse": "char_cortana",
        "char_circ": "char_circ",
        "rvc_circ": "char_circ",
        "circ": "char_circ",
        "char_edith": "char_edith",
        "rvc_edith": "char_edith",
        "edith": "char_edith",
        "e.d.i.t.h": "char_edith",
        "e.d.i.t.h.": "char_edith",
    }
    if vk_low in alias_map:
        ckey = alias_map[vk_low]
        prof = CHARACTER_RVC_PROFILES[ckey]
        pth, idx = find_rvc_model_files(RVC_ROOT / prof.folder_name)
        return pth, idx, prof

    # Modelos RVC personalizados importados en `models/rvc/custom/<slug>/`
    slug = vk_low[4:] if vk_low.startswith("rvc_") else vk_low
    custom_folder = RVC_CUSTOM_DIR / slug
    if custom_folder.exists():
        pth, idx = find_rvc_model_files(custom_folder)
        meta_gender = "female" if (custom_folder / ".female").exists() else "male"
        prof = CharacterRVCProfile(
            character_key=f"rvc_{slug}",
            folder_name=f"custom/{slug}",
            actor_name=f"RVC Personalizado ({slug})",
            donor_gender=meta_gender,
            donor_piper_models=(
                ("models/piper/es_MX-claude-high.onnx", "models/piper/es_AR-daniela-high.onnx")
                if meta_gender == "female"
                else ("models/piper/es_MX-ald-medium.onnx", "models/piper/es_ES-davefx-medium.onnx")
            ),
            donor_edge_voice="es-MX-DaliaNeural" if meta_gender == "female" else "es-MX-JorgeNeural",
            pitch_shift=0,
        )
        return pth, idx, prof

    return None, None, None


def is_rvc_base_ready() -> bool:
    """Indica si PyTorch + ContentVec ONNX + SwiftF0 ONNX están listos localmente."""
    try:
        import importlib.util

        if importlib.util.find_spec("torch") is None or importlib.util.find_spec("onnxruntime") is None:
            return False
    except Exception:
        return False
    return (
        CONTENTVEC_ONNX_PATH.exists()
        and CONTENTVEC_ONNX_PATH.stat().st_size > 100_000_000
        and SWIFT_F0_ONNX_PATH.exists()
        and SWIFT_F0_ONNX_PATH.stat().st_size > 50_000
    )


CORTANA_PIPER_FILENAME = "es_MX-cortana-19669-epoch-high.onnx"


def find_cortana_piper_model() -> Optional[Path]:
    """Localiza el modelo Piper de Cortana dentro de models/rvc/cortana/ (preferido) o models/piper/."""
    for cand in (
        RVC_ROOT / "cortana" / CORTANA_PIPER_FILENAME,
        PROJECT_ROOT / "models" / "piper" / CORTANA_PIPER_FILENAME,
    ):
        if cand.is_file() and cand.stat().st_size > 1_000_000:
            return cand
    return None


def explain_rvc_missing(voice_key: str) -> list[str]:
    """Devuelve la lista exacta de requisitos faltantes para activar RVC v2 en un personaje."""
    vk_low = (voice_key or "").split(" — ", 1)[0].strip().lower()
    if vk_low in ("char_cortana", "rvc_cortana", "cortana", "joyeuse"):
        if find_cortana_piper_model() is not None:
            return []
        return [f"models/rvc/cortana/{CORTANA_PIPER_FILENAME}"]
    missing: list[str] = []
    try:
        import importlib.util

        if importlib.util.find_spec("torch") is None:
            missing.append("paquete Python 'torch' (PyTorch)")
        if importlib.util.find_spec("onnxruntime") is None:
            missing.append("paquete Python 'onnxruntime'")
    except Exception as exc:
        missing.append(f"comprobación de paquetes ({exc})")
    if not (CONTENTVEC_ONNX_PATH.exists() and CONTENTVEC_ONNX_PATH.stat().st_size > 100_000_000):
        missing.append("models/rvc/base/vec-768-layer-12.onnx (360 MB)")
    if not (SWIFT_F0_ONNX_PATH.exists() and SWIFT_F0_ONNX_PATH.stat().st_size > 50_000):
        missing.append("models/rvc/base/swift.onnx (135 KB)")
    pth, _, _ = resolve_rvc_voice_files(voice_key)
    if pth is None or not pth.exists():
        missing.append(f"modelo .pth de '{voice_key}' en models/rvc/")
    return missing


def is_character_rvc_ready(voice_key: str) -> bool:
    """Devuelve True si el motor RVC v2 base y el modelo del personaje están instalados localmente."""
    vk_low = (voice_key or "").split(" — ", 1)[0].strip().lower()
    if vk_low in ("char_cortana", "rvc_cortana", "cortana", "joyeuse"):
        if find_cortana_piper_model() is not None:
            return True
    if not is_rvc_base_ready():
        return False
    pth, _, _ = resolve_rvc_voice_files(voice_key)
    return pth is not None and pth.exists()


def list_installed_rvc_voices() -> list[str]:
    """Lista todas las voces RVC v2 listas para usar (5 personajes + paquetes personalizados importados)."""
    out: list[str] = []
    for ckey, prof in CHARACTER_RVC_PROFILES.items():
        if ckey == "char_cortana" and find_cortana_piper_model() is not None:
            out.append(f"{ckey} — ★ RVC Oficial: {prof.actor_name}")
            continue
        pth, _ = find_rvc_model_files(RVC_ROOT / prof.folder_name)
        if pth is not None:
            out.append(f"{ckey} — ★ RVC v2 Actor Real: {prof.actor_name}")
    if RVC_CUSTOM_DIR.exists():
        for sub in sorted(RVC_CUSTOM_DIR.iterdir()):
            if sub.is_dir():
                pth, _ = find_rvc_model_files(sub)
                if pth is not None:
                    out.append(f"rvc_{sub.name} — ★ RVC Personalizado: {sub.name}")
    return out


def import_rvc_voice_package(
    source_path: str | Path,
    voice_name: str,
    index_path: Optional[str | Path] = None,
    donor_gender: str = "male",
) -> str:
    """Importa un modelo RVC v2 (`.zip` o `.pth` + `.index` opcional) a `models/rvc/custom/<slug>/`."""
    src = Path(source_path)
    if not src.exists():
        raise FileNotFoundError(f"No existe el archivo RVC: {src}")
    slug = re.sub(r"[^a-z0-9_-]+", "_", (voice_name or src.stem).strip().lower()).strip("_") or "custom_rvc"
    dest_dir = RVC_CUSTOM_DIR / slug
    if dest_dir.exists():
        shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.mkdir(parents=True, exist_ok=True)

    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                low = member.filename.lower()
                if low.endswith((".pth", ".index")):
                    target = dest_dir / Path(member.filename).name
                    with zf.open(member) as r, open(target, "wb") as w:
                        shutil.copyfileobj(r, w)
    elif src.suffix.lower() == ".pth":
        shutil.copy2(src, dest_dir / src.name)
    else:
        raise ValueError("Selecciona un paquete `.zip` o un modelo `.pth` de RVC v2.")

    if index_path:
        idx_p = Path(index_path)
        if idx_p.exists() and idx_p.suffix.lower() == ".index":
            shutil.copy2(idx_p, dest_dir / idx_p.name)

    if donor_gender.strip().lower().startswith("f"):
        (dest_dir / ".female").write_text("female", encoding="utf-8")

    pth, _ = find_rvc_model_files(dest_dir)
    if pth is None:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise ValueError("El paquete importado no contiene ningún modelo `.pth` válido (>5 MB).")
    return f"rvc_{slug}"


# =====================================================================
# Arquitectura PyTorch RVC v2 (`Synthesizer`, HiFi-GAN NSF, Flow, VITS)
# =====================================================================

def _lazy_build_rvc_torch_classes():
    import torch
    import torch.nn.functional as F
    from torch.nn.utils.parametrizations import weight_norm

    def init_weights(m, mean: float = 0.0, std: float = 0.01):
        if "Conv" in m.__class__.__name__:
            m.weight.data.normal_(mean, std)

    def get_padding(kernel_size: int, dilation: int = 1) -> int:
        return int((kernel_size * dilation - dilation) / 2)

    def convert_pad_shape(pad_shape):
        return [item for sublist in pad_shape[::-1] for item in sublist]

    def sequence_mask(length: torch.Tensor, max_length: Optional[int] = None) -> torch.Tensor:
        if max_length is None:
            max_length = int(length.max().item())
        x = torch.arange(max_length, dtype=length.dtype, device=length.device)
        return x.unsqueeze(0) < length.unsqueeze(1)

    def slice_segments(x: torch.Tensor, ids_str: torch.Tensor, segment_size: int = 4, dim: int = 2) -> torch.Tensor:
        ret = torch.zeros_like(x[:, :segment_size] if dim == 2 else x[:, :, :segment_size])
        for i in range(x.size(0)):
            idx_str = int(ids_str[i].item())
            idx_end = idx_str + segment_size
            if dim == 2:
                ret[i] = x[i, idx_str:idx_end]
            else:
                ret[i] = x[i, :, idx_str:idx_end]
        return ret

    def rand_slice_segments(x: torch.Tensor, x_lengths=None, segment_size: int = 4):
        b, _, t = x.size()
        if x_lengths is None:
            x_lengths = t
        ids_str_max = torch.clamp(x_lengths - segment_size + 1, min=1)
        ids_str = (torch.rand([b], device=x.device) * ids_str_max).to(dtype=torch.long)
        return slice_segments(x, ids_str, segment_size, dim=3), ids_str

    def fused_add_tanh_sigmoid_multiply(input_a: torch.Tensor, input_b, n_channels: int) -> torch.Tensor:
        in_act = input_a + input_b
        t_act = torch.tanh(in_act[:, :n_channels, :])
        s_act = torch.sigmoid(in_act[:, n_channels:, :])
        return t_act * s_act

    class LayerNorm(torch.nn.Module):
        def __init__(self, channels: int, eps: float = 1e-5):
            super().__init__()
            self.eps = eps
            self.gamma = torch.nn.Parameter(torch.ones(channels))
            self.beta = torch.nn.Parameter(torch.zeros(channels))

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            x = x.transpose(1, -1)
            x = F.layer_norm(x, (x.size(-1),), self.gamma, self.beta, self.eps)
            return x.transpose(1, -1)

    class WaveNet(torch.nn.Module):
        def __init__(
            self,
            hidden_channels: int,
            kernel_size: int,
            dilation_rate: int,
            n_layers: int,
            gin_channels: int = 0,
            p_dropout: float = 0.0,
        ):
            super().__init__()
            self.hidden_channels = hidden_channels
            self.n_layers = n_layers
            self.gin_channels = gin_channels
            self.in_layers = torch.nn.ModuleList()
            self.res_skip_layers = torch.nn.ModuleList()
            self.drop = torch.nn.Dropout(p_dropout)

            if gin_channels:
                self.cond_layer = weight_norm(
                    torch.nn.Conv1d(gin_channels, 2 * hidden_channels * n_layers, 1),
                    name="weight",
                )
            for i in range(n_layers):
                d = dilation_rate ** i
                p = int((kernel_size * d - d) / 2)
                self.in_layers.append(
                    weight_norm(
                        torch.nn.Conv1d(hidden_channels, 2 * hidden_channels, kernel_size, dilation=d, padding=p),
                        name="weight",
                    )
                )
                res_skip_ch = hidden_channels if i == n_layers - 1 else 2 * hidden_channels
                self.res_skip_layers.append(
                    weight_norm(torch.nn.Conv1d(hidden_channels, res_skip_ch, 1), name="weight")
                )

        def forward(self, x: torch.Tensor, x_mask: torch.Tensor, g: Optional[torch.Tensor] = None) -> torch.Tensor:
            output = torch.zeros_like(x)
            g_cond = self.cond_layer(g) if (g is not None and self.gin_channels) else None
            for i in range(self.n_layers):
                x_in = self.in_layers[i](x)
                g_l = (
                    g_cond[:, i * 2 * self.hidden_channels : (i + 1) * 2 * self.hidden_channels, :]
                    if g_cond is not None
                    else 0
                )
                acts = self.drop(fused_add_tanh_sigmoid_multiply(x_in, g_l, self.hidden_channels))
                res_skip_acts = self.res_skip_layers[i](acts)
                if i < self.n_layers - 1:
                    x = (x + res_skip_acts[:, : self.hidden_channels, :]) * x_mask
                    output = output + res_skip_acts[:, self.hidden_channels :, :]
                else:
                    output = output + res_skip_acts
            return output * x_mask

    class MultiHeadAttention(torch.nn.Module):
        def __init__(
            self,
            channels: int,
            out_channels: int,
            n_heads: int,
            p_dropout: float = 0.0,
            window_size: Optional[int] = None,
            heads_share: bool = True,
        ):
            super().__init__()
            self.channels = channels
            self.out_channels = out_channels
            self.n_heads = n_heads
            self.k_channels = channels // n_heads
            self.window_size = window_size
            self.conv_q = torch.nn.Conv1d(channels, channels, 1)
            self.conv_k = torch.nn.Conv1d(channels, channels, 1)
            self.conv_v = torch.nn.Conv1d(channels, channels, 1)
            self.conv_o = torch.nn.Conv1d(channels, out_channels, 1)
            self.drop = torch.nn.Dropout(p_dropout)
            if window_size:
                n_heads_rel = 1 if heads_share else n_heads
                rel_std = self.k_channels ** -0.5
                self.emb_rel_k = torch.nn.Parameter(torch.randn(n_heads_rel, 2 * window_size + 1, self.k_channels) * rel_std)
                self.emb_rel_v = torch.nn.Parameter(torch.randn(n_heads_rel, 2 * window_size + 1, self.k_channels) * rel_std)

        def forward(self, x: torch.Tensor, c: torch.Tensor, attn_mask: Optional[torch.Tensor] = None) -> torch.Tensor:
            q, k, v = self.conv_q(x), self.conv_k(c), self.conv_v(c)
            out = self._attention(q, k, v, attn_mask)
            return self.conv_o(out)

        def _get_rel_emb(self, emb: torch.Tensor, length: int) -> torch.Tensor:
            assert self.window_size is not None
            pad_len = max(length - (self.window_size + 1), 0)
            start = max((self.window_size + 1) - length, 0)
            end = start + 2 * length - 1
            if pad_len > 0:
                emb = F.pad(emb, convert_pad_shape([[0, 0], [pad_len, pad_len], [0, 0]]))
            return emb[:, start:end]

        def _rel_to_abs(self, x: torch.Tensor) -> torch.Tensor:
            b, h, l, _ = x.size()
            x = F.pad(x, convert_pad_shape([[0, 0], [0, 0], [0, 0], [0, 1]]))
            x_flat = x.view(b, h, l * 2 * l)
            x_flat = F.pad(x_flat, convert_pad_shape([[0, 0], [0, 0], [0, l - 1]]))
            return x_flat.view(b, h, l + 1, 2 * l - 1)[:, :, :l, l - 1 :]

        def _abs_to_rel(self, x: torch.Tensor) -> torch.Tensor:
            b, h, l, _ = x.size()
            x = F.pad(x, convert_pad_shape([[0, 0], [0, 0], [0, 0], [0, l - 1]]))
            x_flat = x.view(b, h, l ** 2 + l * (l - 1))
            x_flat = F.pad(x_flat, convert_pad_shape([[0, 0], [0, 0], [l, 0]]))
            return x_flat.view(b, h, l, 2 * l)[:, :, :, 1:]

        def _attention(self, query: torch.Tensor, key: torch.Tensor, value: torch.Tensor, mask: Optional[torch.Tensor]):
            b, d, t_s = key.size()
            t_t = query.size(2)
            q = query.view(b, self.n_heads, self.k_channels, t_t).transpose(2, 3)
            k = key.view(b, self.n_heads, self.k_channels, t_s).transpose(2, 3)
            v = value.view(b, self.n_heads, self.k_channels, t_s).transpose(2, 3)
            scores = torch.matmul(q / math.sqrt(self.k_channels), k.transpose(-2, -1))
            if self.window_size:
                rel_k = self._get_rel_emb(self.emb_rel_k, t_s)
                rel_logits = torch.matmul(q / math.sqrt(self.k_channels), rel_k.unsqueeze(0).transpose(-2, -1))
                scores = scores + self._rel_to_abs(rel_logits)
            if mask is not None:
                scores = scores.masked_fill(mask == 0, -1e4)
            p_attn = self.drop(F.softmax(scores, dim=-1))
            output = torch.matmul(p_attn, v)
            if self.window_size:
                rel_w = self._abs_to_rel(p_attn)
                rel_v = self._get_rel_emb(self.emb_rel_v, t_s)
                output = output + torch.matmul(rel_w, rel_v.unsqueeze(0))
            return output.transpose(2, 3).contiguous().view(b, d, t_t)

    class FFN(torch.nn.Module):
        def __init__(self, in_channels: int, out_channels: int, filter_channels: int, kernel_size: int, p_dropout: float = 0.0):
            super().__init__()
            self.kernel_size = kernel_size
            self.conv_1 = torch.nn.Conv1d(in_channels, filter_channels, kernel_size)
            self.conv_2 = torch.nn.Conv1d(filter_channels, out_channels, kernel_size)
            self.drop = torch.nn.Dropout(p_dropout)

        def _pad(self, x: torch.Tensor) -> torch.Tensor:
            if self.kernel_size == 1:
                return x
            pad = (self.kernel_size - 1) // 2
            return F.pad(x, convert_pad_shape([[0, 0], [0, 0], [pad, pad]]))

        def forward(self, x: torch.Tensor, x_mask: torch.Tensor) -> torch.Tensor:
            x = self.conv_1(self._pad(x * x_mask))
            x = F.relu(x)
            x = self.drop(x)
            x = self.conv_2(self._pad(x * x_mask))
            return x * x_mask

    class Encoder(torch.nn.Module):
        def __init__(self, hidden_channels: int, filter_channels: int, n_heads: int, n_layers: int, kernel_size: int = 1, p_dropout: float = 0.0, window_size: int = 10):
            super().__init__()
            self.n_layers = n_layers
            self.drop = torch.nn.Dropout(p_dropout)
            self.attn_layers = torch.nn.ModuleList([MultiHeadAttention(hidden_channels, hidden_channels, n_heads, p_dropout=p_dropout, window_size=window_size) for _ in range(n_layers)])
            self.norm_layers_1 = torch.nn.ModuleList([LayerNorm(hidden_channels) for _ in range(n_layers)])
            self.ffn_layers = torch.nn.ModuleList([FFN(hidden_channels, hidden_channels, filter_channels, kernel_size, p_dropout=p_dropout) for _ in range(n_layers)])
            self.norm_layers_2 = torch.nn.ModuleList([LayerNorm(hidden_channels) for _ in range(n_layers)])

        def forward(self, x: torch.Tensor, x_mask: torch.Tensor) -> torch.Tensor:
            attn_mask = x_mask.unsqueeze(2) * x_mask.unsqueeze(-1)
            x = x * x_mask
            for i in range(self.n_layers):
                y = self.drop(self.attn_layers[i](x, x, attn_mask))
                x = self.norm_layers_1[i](x + y)
                y = self.drop(self.ffn_layers[i](x, x_mask))
                x = self.norm_layers_2[i](x + y)
            return x * x_mask

    class TextEncoder(torch.nn.Module):
        def __init__(self, out_channels: int, hidden_channels: int, filter_channels: int, n_heads: int, n_layers: int, kernel_size: int, p_dropout: float, embedding_dim: int, f0: bool = True):
            super().__init__()
            self.hidden_channels = hidden_channels
            self.out_channels = out_channels
            self.emb_phone = torch.nn.Linear(embedding_dim, hidden_channels)
            self.lrelu = torch.nn.LeakyReLU(0.1, inplace=True)
            self.emb_pitch = torch.nn.Embedding(256, hidden_channels) if f0 else None
            self.encoder = Encoder(hidden_channels, filter_channels, n_heads, n_layers, kernel_size, p_dropout)
            self.proj = torch.nn.Conv1d(hidden_channels, out_channels * 2, 1)

        def forward(self, phone: torch.Tensor, pitch: Optional[torch.Tensor], lengths: torch.Tensor):
            x = self.emb_phone(phone)
            if pitch is not None and self.emb_pitch is not None:
                x = x + self.emb_pitch(pitch)
            x = self.lrelu(x * math.sqrt(self.hidden_channels))
            x = x.transpose(1, -1)
            x_mask = sequence_mask(lengths, x.size(2)).unsqueeze(1).to(x.dtype)
            x = self.encoder(x, x_mask)
            stats = self.proj(x) * x_mask
            m, logs = torch.split(stats, self.out_channels, dim=1)
            return m, logs, x_mask

    class PosteriorEncoder(torch.nn.Module):
        def __init__(self, in_channels: int, out_channels: int, hidden_channels: int, kernel_size: int, dilation_rate: int, n_layers: int, gin_channels: int = 0):
            super().__init__()
            self.out_channels = out_channels
            self.pre = torch.nn.Conv1d(in_channels, hidden_channels, 1)
            self.enc = WaveNet(hidden_channels, kernel_size, dilation_rate, n_layers, gin_channels=gin_channels)
            self.proj = torch.nn.Conv1d(hidden_channels, out_channels * 2, 1)

        def forward(self, x: torch.Tensor, x_lengths: torch.Tensor, g: Optional[torch.Tensor] = None):
            x_mask = sequence_mask(x_lengths, x.size(2)).unsqueeze(1).to(x.dtype)
            x = self.enc(self.pre(x) * x_mask, x_mask, g=g)
            stats = self.proj(x) * x_mask
            m, logs = torch.split(stats, self.out_channels, dim=1)
            z = (m + torch.randn_like(m) * torch.exp(logs)) * x_mask
            return z, m, logs, x_mask

    class Flip(torch.nn.Module):
        def forward(self, x: torch.Tensor, *args, reverse: bool = False, **kwargs):
            x = torch.flip(x, [1])
            if not reverse:
                return x, torch.zeros(x.size(0), dtype=x.dtype, device=x.device)
            return x

    class ResidualCouplingLayer(torch.nn.Module):
        def __init__(self, channels: int, hidden_channels: int, kernel_size: int, dilation_rate: int, n_layers: int, p_dropout: float = 0.0, gin_channels: int = 0, mean_only: bool = False):
            super().__init__()
            self.half_channels = channels // 2
            self.mean_only = mean_only
            self.pre = torch.nn.Conv1d(self.half_channels, hidden_channels, 1)
            self.enc = WaveNet(hidden_channels, kernel_size, dilation_rate, n_layers, p_dropout=p_dropout, gin_channels=gin_channels)
            self.post = torch.nn.Conv1d(hidden_channels, self.half_channels * (2 - int(mean_only)), 1)
            self.post.weight.data.zero_()
            self.post.bias.data.zero_()

        def forward(self, x: torch.Tensor, x_mask: torch.Tensor, g: Optional[torch.Tensor] = None, reverse: bool = False):
            x0, x1 = torch.split(x, [self.half_channels, self.half_channels], 1)
            h = self.enc(self.pre(x0) * x_mask, x_mask, g=g)
            stats = self.post(h) * x_mask
            if not self.mean_only:
                m, logs = torch.split(stats, [self.half_channels, self.half_channels], 1)
            else:
                m = stats
                logs = torch.zeros_like(m)
            if not reverse:
                x1 = m + x1 * torch.exp(logs) * x_mask
                return torch.cat([x0, x1], 1), torch.sum(logs, [1, 2])
            x1 = (x1 - m) * torch.exp(-logs) * x_mask
            return torch.cat([x0, x1], 1)

    class ResidualCouplingBlock(torch.nn.Module):
        def __init__(self, channels: int, hidden_channels: int, kernel_size: int, dilation_rate: int, n_layers: int, n_flows: int = 4, gin_channels: int = 0):
            super().__init__()
            self.flows = torch.nn.ModuleList()
            for _ in range(n_flows):
                self.flows.append(ResidualCouplingLayer(channels, hidden_channels, kernel_size, dilation_rate, n_layers, gin_channels=gin_channels, mean_only=True))
                self.flows.append(Flip())

        def forward(self, x: torch.Tensor, x_mask: torch.Tensor, g: Optional[torch.Tensor] = None, reverse: bool = False) -> torch.Tensor:
            if not reverse:
                for flow in self.flows:
                    x, _ = flow(x, x_mask, g=g, reverse=False)
            else:
                for flow in reversed(self.flows):
                    x = flow(x, x_mask, g=g, reverse=True)
            return x

    class ResBlock1(torch.nn.Module):
        def __init__(self, channels: int, kernel_size: int = 3, dilations: Tuple[int, ...] = (1, 3, 5)):
            super().__init__()
            self.convs1 = torch.nn.ModuleList([
                weight_norm(torch.nn.Conv1d(channels, channels, kernel_size, 1, dilation=d, padding=get_padding(kernel_size, d)))
                for d in dilations
            ])
            self.convs1.apply(init_weights)
            self.convs2 = torch.nn.ModuleList([
                weight_norm(torch.nn.Conv1d(channels, channels, kernel_size, 1, dilation=1, padding=get_padding(kernel_size, 1)))
                for _ in dilations
            ])
            self.convs2.apply(init_weights)

        def forward(self, x: torch.Tensor, x_mask: Optional[torch.Tensor] = None) -> torch.Tensor:
            for c1, c2 in zip(self.convs1, self.convs2):
                xt = F.leaky_relu(x, LRELU_SLOPE)
                if x_mask is not None:
                    xt = xt * x_mask
                xt = F.leaky_relu(c1(xt), LRELU_SLOPE)
                if x_mask is not None:
                    xt = xt * x_mask
                xt = c2(xt)
                x = xt + x
            return x * x_mask if x_mask is not None else x

    class ResBlock2(torch.nn.Module):
        def __init__(self, channels: int, kernel_size: int = 3, dilations: Tuple[int, ...] = (1, 3)):
            super().__init__()
            self.convs = torch.nn.ModuleList([
                weight_norm(torch.nn.Conv1d(channels, channels, kernel_size, 1, dilation=d, padding=get_padding(kernel_size, d)))
                for d in dilations
            ])
            self.convs.apply(init_weights)

        def forward(self, x: torch.Tensor, x_mask: Optional[torch.Tensor] = None) -> torch.Tensor:
            for c in self.convs:
                xt = F.leaky_relu(x, LRELU_SLOPE)
                if x_mask is not None:
                    xt = xt * x_mask
                xt = c(xt)
                x = xt + x
            return x * x_mask if x_mask is not None else x

    class SineGenerator(torch.nn.Module):
        def __init__(self, sampling_rate: int, num_harmonics: int = 0, sine_amplitude: float = 0.1, noise_stddev: float = 0.003, voiced_threshold: float = 0.0):
            super().__init__()
            self.sampling_rate = sampling_rate
            self.sine_amplitude = sine_amplitude
            self.noise_stddev = noise_stddev
            self.voiced_threshold = voiced_threshold
            self.waveform_dim = num_harmonics + 1

        def forward(self, f0: torch.Tensor, upsampling_factor: int):
            with torch.no_grad():
                f0_u = f0.unsqueeze(-1)
                b, l, _ = f0_u.shape
                grid = torch.arange(1, upsampling_factor + 1, dtype=f0_u.dtype, device=f0_u.device)
                phase_inc = (f0_u / self.sampling_rate) * grid
                phase_rem = torch.fmod(phase_inc[:, :-1, -1:] + 0.5, 1.0) - 0.5
                cum_phase = phase_rem.cumsum(dim=1).fmod(1.0).to(f0_u.dtype)
                phase_inc = (phase_inc + F.pad(cum_phase, (0, 0, 1, 0), mode="constant")).reshape(b, -1, 1)
                harm = torch.arange(1, self.waveform_dim + 1, dtype=f0_u.dtype, device=f0_u.device).reshape(1, 1, -1)
                phase_inc = phase_inc * harm
                rnd = torch.rand(1, 1, self.waveform_dim, device=f0_u.device)
                rnd[..., 0] = 0
                sines = torch.sin(2 * math.pi * (phase_inc + rnd)) * self.sine_amplitude
                v_mask = (f0_u > self.voiced_threshold).float()
                v_mask = F.interpolate(v_mask.transpose(2, 1), scale_factor=float(upsampling_factor), mode="nearest").transpose(2, 1)
                n_amp = v_mask * self.noise_stddev + (1.0 - v_mask) * (self.sine_amplitude / 8.0)
                noise = n_amp * torch.randn_like(sines)
                return sines * v_mask + noise, v_mask, noise

    class SourceModuleHnNSF(torch.nn.Module):
        def __init__(self, sample_rate: int, harmonic_num: int = 0, sine_amp: float = 0.1, add_noise_std: float = 0.003, voiced_threshod: float = 0.0):
            super().__init__()
            self.l_sin_gen = SineGenerator(sample_rate, harmonic_num, sine_amp, add_noise_std, voiced_threshod)
            self.l_linear = torch.nn.Linear(harmonic_num + 1, 1)
            self.l_tanh = torch.nn.Tanh()

        def forward(self, x: torch.Tensor, upsample_factor: int = 1):
            sine_wavs, _, _ = self.l_sin_gen(x, upsample_factor)
            sine_wavs = sine_wavs.to(dtype=self.l_linear.weight.dtype)
            return self.l_tanh(self.l_linear(sine_wavs)), None, None

    class HiFiGANNSFGenerator(torch.nn.Module):
        def __init__(
            self,
            initial_channel: int,
            resblock: str,
            resblock_kernel_sizes: list,
            resblock_dilation_sizes: list,
            upsample_rates: list,
            upsample_initial_channel: int,
            upsample_kernel_sizes: list,
            gin_channels: int,
            sr: int,
        ):
            super().__init__()
            self.num_kernels = len(resblock_kernel_sizes)
            self.num_upsamples = len(upsample_rates)
            self.f0_upsamp = torch.nn.Upsample(scale_factor=math.prod(upsample_rates))
            self.m_source = SourceModuleHnNSF(sample_rate=sr, harmonic_num=0)
            self.conv_pre = torch.nn.Conv1d(initial_channel, upsample_initial_channel, 7, 1, padding=3)
            resblock_cls = ResBlock1 if str(resblock) == "1" else ResBlock2

            self.ups = torch.nn.ModuleList()
            self.noise_convs = torch.nn.ModuleList()
            channels = [upsample_initial_channel // (2 ** (i + 1)) for i in range(len(upsample_rates))]
            stride_f0s = [math.prod(upsample_rates[i + 1 :]) if i + 1 < len(upsample_rates) else 1 for i in range(len(upsample_rates))]

            for i, (u, k) in enumerate(zip(upsample_rates, upsample_kernel_sizes)):
                padding = (k - u) // 2 if u % 2 == 0 else (u // 2 + u % 2)
                self.ups.append(
                    weight_norm(
                        torch.nn.ConvTranspose1d(
                            upsample_initial_channel // (2 ** i),
                            channels[i],
                            k,
                            u,
                            padding=padding,
                            output_padding=u % 2,
                        )
                    )
                )
                stride = stride_f0s[i]
                kernel = 1 if stride == 1 else stride * 2 - stride % 2
                pad_n = 0 if stride == 1 else (kernel - stride) // 2
                self.noise_convs.append(torch.nn.Conv1d(1, channels[i], kernel_size=kernel, stride=stride, padding=pad_n))

            self.resblocks = torch.nn.ModuleList([
                resblock_cls(channels[i], k, d)
                for i in range(len(self.ups))
                for k, d in zip(resblock_kernel_sizes, resblock_dilation_sizes)
            ])
            self.conv_post = torch.nn.Conv1d(channels[-1], 1, 7, 1, padding=3, bias=False)
            self.ups.apply(init_weights)
            if gin_channels != 0:
                self.cond = torch.nn.Conv1d(gin_channels, upsample_initial_channel, 1)
            self.upp = math.prod(upsample_rates)

        def forward(self, x: torch.Tensor, f0: torch.Tensor, g: Optional[torch.Tensor] = None) -> torch.Tensor:
            har_source, _, _ = self.m_source(f0, self.upp)
            har_source = har_source.transpose(1, 2)
            x = self.conv_pre(x)
            if g is not None and hasattr(self, "cond"):
                x = x + self.cond(g)
            for i, (up, n_conv) in enumerate(zip(self.ups, self.noise_convs)):
                x = F.leaky_relu(x, LRELU_SLOPE)
                x = up(x) + n_conv(har_source)
                xs = None
                base = i * self.num_kernels
                for j in range(self.num_kernels):
                    rb_out = self.resblocks[base + j](x)
                    xs = rb_out if xs is None else (xs + rb_out)
                x = xs / self.num_kernels
            return torch.tanh(self.conv_post(F.leaky_relu(x)))

    class HiFiGANGenerator(torch.nn.Module):
        def __init__(
            self,
            initial_channel: int,
            resblock: str,
            resblock_kernel_sizes: list,
            resblock_dilation_sizes: list,
            upsample_rates: list,
            upsample_initial_channel: int,
            upsample_kernel_sizes: list,
            gin_channels: int = 0,
        ):
            super().__init__()
            self.num_kernels = len(resblock_kernel_sizes)
            self.num_upsamples = len(upsample_rates)
            self.conv_pre = torch.nn.Conv1d(initial_channel, upsample_initial_channel, 7, 1, padding=3)
            resblock_cls = ResBlock1 if str(resblock) == "1" else ResBlock2
            self.ups = torch.nn.ModuleList()
            self.resblocks = torch.nn.ModuleList()
            ch = upsample_initial_channel
            for i, (u, k) in enumerate(zip(upsample_rates, upsample_kernel_sizes)):
                ch = upsample_initial_channel // (2 ** (i + 1))
                self.ups.append(weight_norm(torch.nn.ConvTranspose1d(upsample_initial_channel // (2 ** i), ch, k, u, padding=(k - u) // 2)))
                for rk, rd in zip(resblock_kernel_sizes, resblock_dilation_sizes):
                    self.resblocks.append(resblock_cls(ch, rk, rd))
            self.conv_post = torch.nn.Conv1d(ch, 1, 7, 1, padding=3, bias=False)
            self.ups.apply(init_weights)
            if gin_channels != 0:
                self.cond = torch.nn.Conv1d(gin_channels, upsample_initial_channel, 1)

        def forward(self, x: torch.Tensor, g: Optional[torch.Tensor] = None) -> torch.Tensor:
            x = self.conv_pre(x)
            if g is not None and hasattr(self, "cond"):
                x = x + self.cond(g)
            for i in range(self.num_upsamples):
                x = self.ups[i](F.leaky_relu(x, LRELU_SLOPE))
                xs = None
                base = i * self.num_kernels
                for j in range(self.num_kernels):
                    rb_out = self.resblocks[base + j](x)
                    xs = rb_out if xs is None else (xs + rb_out)
                x = xs / self.num_kernels
            return torch.tanh(self.conv_post(F.leaky_relu(x)))

    class Synthesizer(torch.nn.Module):
        def __init__(
            self,
            spec_channels: int,
            segment_size: int,
            inter_channels: int,
            hidden_channels: int,
            filter_channels: int,
            n_heads: int,
            n_layers: int,
            kernel_size: int,
            p_dropout: float,
            resblock: str,
            resblock_kernel_sizes: list,
            resblock_dilation_sizes: list,
            upsample_rates: list,
            upsample_initial_channel: int,
            upsample_kernel_sizes: list,
            spk_embed_dim: int,
            gin_channels: int,
            sr: int | str,
            use_f0: bool = True,
            text_enc_hidden_dim: int = 768,
            randomized: bool = True,
            **kwargs,
        ):
            super().__init__()
            if isinstance(sr, str):
                sr = {"32k": 32000, "40k": 40000, "48k": 48000}.get(sr.lower(), 40000)
            self.sr = int(sr)
            self.segment_size = segment_size
            self.use_f0 = bool(use_f0)
            self.randomized = randomized
            self.enc_p = TextEncoder(
                inter_channels, hidden_channels, filter_channels, n_heads, n_layers, kernel_size, p_dropout, text_enc_hidden_dim, f0=self.use_f0
            )
            if self.use_f0:
                self.dec = HiFiGANNSFGenerator(
                    inter_channels, resblock, resblock_kernel_sizes, resblock_dilation_sizes,
                    upsample_rates, upsample_initial_channel, upsample_kernel_sizes, gin_channels=gin_channels, sr=self.sr
                )
            else:
                self.dec = HiFiGANGenerator(
                    inter_channels, resblock, resblock_kernel_sizes, resblock_dilation_sizes,
                    upsample_rates, upsample_initial_channel, upsample_kernel_sizes, gin_channels=gin_channels
                )
            self.enc_q = PosteriorEncoder(spec_channels, inter_channels, hidden_channels, 5, 1, 16, gin_channels=gin_channels)
            self.flow = ResidualCouplingBlock(inter_channels, hidden_channels, 5, 1, 3, gin_channels=gin_channels)
            self.emb_g = torch.nn.Embedding(spk_embed_dim, gin_channels)

        def forward(
            self,
            phone: torch.Tensor,
            phone_lengths: torch.Tensor,
            pitch: Optional[torch.Tensor] = None,
            pitchf: Optional[torch.Tensor] = None,
            y: Optional[torch.Tensor] = None,
            y_lengths: Optional[torch.Tensor] = None,
            ds: Optional[torch.Tensor] = None,
        ):
            g = self.emb_g(ds).unsqueeze(-1)
            m_p, logs_p, x_mask = self.enc_p(phone, pitch, phone_lengths)
            if y is None:
                return None, None, x_mask, None, (None, None, m_p, logs_p, None, None)
            z, m_q, logs_q, y_mask = self.enc_q(y, y_lengths, g=g)
            z_p = self.flow(z, y_mask, g=g)
            if self.randomized:
                z_slice, ids_slice = rand_slice_segments(z, y_lengths, self.segment_size)
                if self.use_f0 and pitchf is not None:
                    pf_slice = slice_segments(pitchf, ids_slice, self.segment_size, 2)
                    o = self.dec(z_slice, pf_slice, g=g)
                else:
                    o = self.dec(z_slice, g=g)
                return o, ids_slice, x_mask, y_mask, (z, z_p, m_p, logs_p, m_q, logs_q)
            o = self.dec(z, pitchf, g=g) if self.use_f0 else self.dec(z, g=g)
            return o, None, x_mask, y_mask, (z, z_p, m_p, logs_p, m_q, logs_q)

        def infer(
            self,
            phone: torch.Tensor,
            phone_lengths: torch.Tensor,
            pitch: Optional[torch.Tensor] = None,
            nsff0: Optional[torch.Tensor] = None,
            sid: Optional[torch.Tensor] = None,
        ):
            g = self.emb_g(sid).unsqueeze(-1)
            m_p, logs_p, x_mask = self.enc_p(phone, pitch, phone_lengths)
            z_p = (m_p + torch.exp(logs_p) * torch.randn_like(m_p) * 0.66666) * x_mask
            z = self.flow(z_p, x_mask, g=g, reverse=True)
            o = self.dec(z * x_mask, nsff0, g=g) if self.use_f0 else self.dec(z * x_mask, g=g)
            return o, x_mask, (z, z_p, m_p, logs_p)

    return Synthesizer


def fuse_all_weight_norms(module) -> None:
    """Materializa todas las capas `weight_norm` tras `load_state_dict` para acelerar Conv1d/ConvTranspose1d en CPU."""
    import torch

    for m in module.modules():
        try:
            if torch.nn.utils.parametrize.is_parametrized(m, "weight"):
                torch.nn.utils.parametrize.remove_parametrizations(m, "weight", leave_parametrized=True)
            elif hasattr(m, "weight_g") and hasattr(m, "weight_v"):
                torch.nn.utils.remove_weight_norm(m)
        except Exception:
            pass


# =====================================================================
# Frontends ONNX Runtime (ContentVec-768 + SwiftF0)
# =====================================================================

class ContentVecONNX:
    """Extractor semántico ContentVec Layer-12 (768-dim) en ONNX Runtime (sin fairseq ni transformers)."""

    def __init__(self, model_path: Path = CONTENTVEC_ONNX_PATH, use_cuda: bool = False) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        cpu_threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        opts.intra_op_num_threads = cpu_threads
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        providers = ["CPUExecutionProvider"]
        if use_cuda and "CUDAExecutionProvider" in ort.get_available_providers():
            providers.insert(0, "CUDAExecutionProvider")
        self.session = ort.InferenceSession(str(model_path), opts, providers=providers)
        self.inputs_meta = self.session.get_inputs()
        self.output_names = [o.name for o in self.session.get_outputs()]

    def extract(self, audio_16k: np.ndarray) -> np.ndarray:
        """Recibe PCM float32 16 kHz mono `[T]` y devuelve embeddings `[1, Frames, 768]` float32."""
        wav = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
        inp0 = self.inputs_meta[0]
        rank = len(inp0.shape) if inp0.shape else 2
        if rank == 3:
            src = wav.reshape(1, 1, -1)
        else:
            src = wav.reshape(1, -1)
        feed: dict[str, np.ndarray] = {inp0.name: src}
        if len(self.inputs_meta) > 1:
            inp1 = self.inputs_meta[1]
            dt = np.int64 if "int" in str(inp1.type).lower() else bool
            feed[inp1.name] = np.zeros((1, wav.shape[0]), dtype=dt)

        outs = self.session.run(None, feed)
        feat = np.asarray(outs[0], dtype=np.float32)
        for cand in outs:
            arr = np.asarray(cand, dtype=np.float32)
            if arr.ndim == 3 and (arr.shape[-1] in (768, 256) or arr.shape[1] in (768, 256)):
                feat = arr
                break
        if feat.ndim == 3 and feat.shape[1] in (768, 256) and feat.shape[2] not in (768, 256):
            feat = np.transpose(feat, (0, 2, 1))
        return np.ascontiguousarray(feat, dtype=np.float32)


class SwiftF0ONNX:
    """Detector neuronal de pitch fundamental F0 en ONNX Runtime (~135 KB, <5 ms en CPU)."""

    HOP = 256
    SR = 16000
    FRAME_PERIOD = HOP / SR
    FMIN = 46.875
    FMAX = 2093.75
    LOOKAHEAD_FRAMES = 10
    LEFT_FRAMES = 11
    WINDOW_FRAMES = 1875
    SILENCE_PEAK = 1e-3

    def __init__(self, model_path: Path = SWIFT_F0_ONNX_PATH, use_cuda: bool = False) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        providers = ["CPUExecutionProvider"]
        if use_cuda and "CUDAExecutionProvider" in ort.get_available_providers():
            providers.insert(0, "CUDAExecutionProvider")
        self.session = ort.InferenceSession(str(model_path), opts, providers=providers)

    def _run_window(self, audio: np.ndarray, fmin: float, fmax: float) -> tuple[np.ndarray, np.ndarray]:
        pitch, conf = self.session.run(
            ["pitch", "confidence"],
            {
                "audio": audio[None, :].astype(np.float32),
                "fmin": np.asarray(fmin, dtype=np.float32),
                "fmax": np.asarray(fmax, dtype=np.float32),
            },
        )
        p = np.asarray(pitch[0], dtype=np.float64)
        c = np.asarray(conf[0], dtype=np.float64)
        n = len(c)
        hops = audio[: n * self.HOP].reshape(n, self.HOP) if len(audio) >= self.HOP else audio[None, :]
        c[np.abs(hops).max(axis=1) < self.SILENCE_PEAK] = 0.0
        return p, c

    @staticmethod
    def _repair_subharmonics(pitch: np.ndarray, confidence: np.ndarray, frame_period: float = 0.016):
        corrected = pitch.copy()
        repaired = np.zeros(len(pitch), dtype=bool)
        i = 1
        while i < len(pitch) - 1:
            if not np.isfinite(pitch[i - 1 : i + 1]).all() or np.any(pitch[i - 1 : i + 1] <= 0):
                i += 1
                continue
            if confidence[i - 1] < 0.5 or not (0.3 <= confidence[i] < 0.95):
                i += 1
                continue
            ratio = pitch[i - 1] / pitch[i]
            factor = min((2, 3), key=lambda v: abs(np.log2(ratio / v)))
            if abs(1200.0 * np.log2(ratio / factor)) > 100.0:
                i += 1
                continue
            j = i
            while j < len(pitch) and (j - i) * frame_period < 1.0:
                if not np.isfinite(pitch[j]) or pitch[j] <= 0 or not (0.3 <= confidence[j] < 0.95):
                    break
                prev = pitch[i - 1] if j == i else pitch[j - 1] * factor
                if abs(1200.0 * np.log2(pitch[j] * factor / prev)) > 100.0:
                    break
                j += 1
            if j > i and j < len(pitch) and np.isfinite(pitch[j]) and pitch[j] > 0 and confidence[j] >= 0.5:
                ret_err = abs(1200.0 * np.log2(pitch[j] / (pitch[j - 1] * factor)))
                anc_err = abs(1200.0 * np.log2(pitch[j] / pitch[i - 1]))
                if ret_err <= 100.0 and anc_err <= 150.0:
                    corrected[i:j] *= factor
                    repaired[i:j] = True
                    i = j + 1
                    continue
            i += 1
        return corrected, repaired

    def compute_f0_100hz(
        self,
        audio_16k: np.ndarray,
        p_len: int,
        hop_size: int = 160,
        f0_min: float = 50.0,
        f0_max: float = 1100.0,
        threshold: float = 0.45,
    ) -> np.ndarray:
        sig = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
        if p_len <= 0 or sig.size == 0:
            return np.zeros(max(0, p_len), dtype=np.float32)

        fmin = max(self.FMIN, float(f0_min))
        fmax = min(self.FMAX, float(f0_max))
        n = max(1, len(sig) // self.HOP)
        parts = []
        for start in range(0, n, self.WINDOW_FRAMES):
            end = min(start + self.WINDOW_FRAMES, n)
            left = max(0, start - self.LEFT_FRAMES)
            win = (
                sig[left * self.HOP : (end + self.LOOKAHEAD_FRAMES) * self.HOP]
                if end < n
                else sig[left * self.HOP :]
            )
            p_w, c_w = self._run_window(win, fmin, fmax)
            parts.append((p_w[start - left : end - left], c_w[start - left : end - left]))

        pitch = np.concatenate([pt[0] for pt in parts])
        conf = np.concatenate([pt[1] for pt in parts])
        if len(pitch) == 0:
            return np.zeros(p_len, dtype=np.float32)

        ts = np.arange(len(pitch)) * self.FRAME_PERIOD
        tgt_ts = np.arange(p_len) * (hop_size / self.SR)

        corr, rep = self._repair_subharmonics(pitch, conf, self.FRAME_PERIOD)
        rep &= (corr >= f0_min) & (corr <= f0_max)
        pitch = np.where(rep, corr, pitch)
        conf = np.where(rep, np.maximum(conf, threshold), conf)

        conf_i = np.interp(tgt_ts, ts, conf, left=0.0, right=0.0)
        voiced = (conf >= threshold) & np.isfinite(pitch) & (pitch > 0)
        if np.any(voiced):
            f0_i = np.exp2(np.interp(tgt_ts, ts[voiced], np.log2(pitch[voiced])))
            f0_i[conf_i < threshold] = 0.0
            return f0_i.astype(np.float32)
        return np.zeros(p_len, dtype=np.float32)


# =====================================================================
# Motor Singleton RVC v2 con Caché en RAM de Modelos e Índices FAISS
# =====================================================================

_BH_16K_CACHE: Optional[tuple[np.ndarray, np.ndarray]] = None


def _get_bh_16k() -> tuple[np.ndarray, np.ndarray]:
    global _BH_16K_CACHE
    if _BH_16K_CACHE is None:
        from scipy import signal
        _BH_16K_CACHE = signal.butter(N=5, Wn=48, btype="high", fs=16000)
    return _BH_16K_CACHE


def _match_rms_envelope(
    source_16k: np.ndarray,
    target_wav: np.ndarray,
    target_sr: int,
    rate: float,
) -> np.ndarray:
    """Ajusta suavemente la envolvente RMS sin requerir librosa ni fallar en frases cortas."""
    if rate >= 0.999 or source_16k.size < 800 or target_wav.size < 800:
        return target_wav
    import torch
    import torch.nn.functional as F

    def _rms_curve(x: np.ndarray, sr: int) -> torch.Tensor:
        t = torch.from_numpy(np.asarray(x, dtype=np.float32)).view(1, 1, -1)
        win = max(64, (sr // 8) * 2)
        hop = max(32, sr // 8)
        pad = min(win // 2, max(0, t.shape[-1] - 1))
        if pad > 0:
            padded = F.pad(t * t, (pad, pad), mode="reflect")
        else:
            padded = t * t
        eff_win = min(win, padded.shape[-1])
        sq = F.avg_pool1d(padded, kernel_size=eff_win, stride=hop)
        return torch.sqrt(torch.clamp(sq, min=1e-10))

    rms1 = F.interpolate(_rms_curve(source_16k, 16000), size=target_wav.shape[0], mode="linear", align_corners=False).squeeze()
    rms2 = F.interpolate(_rms_curve(target_wav, target_sr), size=target_wav.shape[0], mode="linear", align_corners=False).squeeze()
    rms2 = torch.clamp(rms2, min=1e-6)
    gain = (torch.pow(rms1, 1.0 - rate) * torch.pow(rms2, rate - 1.0)).numpy()
    return (target_wav * gain).astype(np.float32)


class LocalRVCEngine:
    """Motor RVC v2 persistente en RAM/VRAM para síntesis local de baja latencia."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._SynthesizerCls = None
        self._device: Optional[str] = None
        self._contentvec: Optional[ContentVecONNX] = None
        self._swift_f0: Optional[SwiftF0ONNX] = None
        self._models_cache: dict[str, tuple[object, int, bool, str]] = {}  # pth -> (net_g, tgt_sr, use_f0, version)
        self._onnx_dec_cache: dict[str, object] = {}                      # pth -> ort.InferenceSession (solo CPU)
        self._index_cache: dict[str, tuple[object, np.ndarray]] = {}      # idx -> (faiss_index, big_npy)

    def _ensure_frontends(self) -> None:
        import torch

        if self._device is None:
            self._device = "cuda" if torch.cuda.is_available() else "cpu"
            if self._device == "cpu":
                try:
                    torch.set_num_threads(max(4, min(10, os.cpu_count() or 6)))
                except Exception:
                    pass
            logger.info("Motor RVC v2 inicializado en dispositivo: %s", self._device)

        if self._SynthesizerCls is None:
            self._SynthesizerCls = _lazy_build_rvc_torch_classes()
        use_cuda = self._device == "cuda"
        if self._contentvec is None:
            if not CONTENTVEC_ONNX_PATH.exists():
                raise FileNotFoundError(f"Falta ContentVec ONNX en {CONTENTVEC_ONNX_PATH}")
            self._contentvec = ContentVecONNX(CONTENTVEC_ONNX_PATH, use_cuda=use_cuda)
        if self._swift_f0 is None:
            if not SWIFT_F0_ONNX_PATH.exists():
                raise FileNotFoundError(f"Falta SwiftF0 ONNX en {SWIFT_F0_ONNX_PATH}")
            self._swift_f0 = SwiftF0ONNX(SWIFT_F0_ONNX_PATH, use_cuda=use_cuda)

    def unload(self) -> None:
        """Libera toda la RAM/VRAM ocupada por RVC v2 (ContentVec, SwiftF0, Synthesizer, ONNX y FAISS)."""
        import gc

        with self._lock:
            self._models_cache.clear()
            self._onnx_dec_cache.clear()
            self._index_cache.clear()
            self._contentvec = None
            self._swift_f0 = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
        logger.info("Motor RVC v2 descargado de RAM/VRAM.")

    def _get_or_load_model(self, pth_path: Path):
        import gc
        import torch

        key = f"{pth_path.resolve()}::{pth_path.stat().st_mtime_ns}"
        if key in self._models_cache:
            return self._models_cache[key]

        max_models = 1 if self._device == "cpu" else 2
        if len(self._models_cache) >= max_models:
            self._models_cache.clear()
            self._onnx_dec_cache.clear()
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        ckpt = torch.load(str(pth_path), map_location="cpu", weights_only=False)
        cfg = list(ckpt["config"])
        raw_sr = cfg[-1]
        if isinstance(raw_sr, str):
            tgt_sr = {"32k": 32000, "40k": 40000, "48k": 48000}.get(raw_sr.lower(), 40000)
            cfg[-1] = tgt_sr
        else:
            tgt_sr = int(raw_sr)
        cfg[-3] = ckpt["weight"]["emb_g.weight"].shape[0]
        use_f0 = bool(ckpt.get("f0", 1))
        version = str(ckpt.get("version", "v2"))
        hidden_dim = 768 if version == "v2" else 256

        net_g = self._SynthesizerCls(*cfg, use_f0=use_f0, text_enc_hidden_dim=hidden_dim)
        if hasattr(net_g, "enc_q"):
            del net_g.enc_q
        net_g.load_state_dict(ckpt["weight"], strict=False)
        del ckpt
        fuse_all_weight_norms(net_g)
        net_g = net_g.float().to(self._device)
        net_g.eval()

        entry = (net_g, tgt_sr, use_f0, version)
        net_g._jarvis_cache_key = key  # type: ignore[attr-defined]
        self._models_cache[key] = entry
        if self._device == "cpu" and use_f0:
            self._maybe_load_or_export_onnx_dec(pth_path, net_g, key)
        logger.info("Modelo RVC cargado: %s (%s, %d Hz, f0=%s, onnx_dec=%s)", pth_path.name, version, tgt_sr, use_f0, key in self._onnx_dec_cache)
        return entry

    def _maybe_load_or_export_onnx_dec(self, pth_path: Path, net_g, cache_key: str) -> None:
        """Exporta/carga en caché `net_g.dec` en ONNX FP32 (invalidando automáticamente si el .pth es más nuevo)."""
        tmp_onnx: Optional[Path] = None
        try:
            import onnxruntime as ort
            import torch

            onnx_path = pth_path.with_suffix(".dec.fp32.onnx")
            needs_export = (
                not onnx_path.exists()
                or onnx_path.stat().st_size < 1_000_000
                or onnx_path.stat().st_mtime < pth_path.stat().st_mtime
            )
            if needs_export:
                class _DecWrap(torch.nn.Module):
                    def __init__(self, dec):
                        super().__init__()
                        self.dec = dec

                    def forward(self, z, f0, g):
                        return self.dec(z, f0, g=g)

                tmp_onnx = onnx_path.with_suffix(".onnx.part")
                in_ch = int(getattr(getattr(net_g.dec, "conv_pre", None), "in_channels", 192))
                gin_ch = int(getattr(getattr(net_g, "emb_g", None), "embedding_dim", 256))
                z_d = torch.randn(1, in_ch, 100)
                f0_d = torch.full((1, 100), 140.0, dtype=torch.float32)
                g_d = torch.randn(1, gin_ch, 1)
                logger.info("Exportando decodificador RVC ONNX FP32 (única vez) -> %s...", onnx_path.name)
                torch.onnx.export(
                    _DecWrap(net_g.dec).eval(),
                    (z_d, f0_d, g_d),
                    str(tmp_onnx),
                    input_names=["z", "f0", "g"],
                    output_names=["audio"],
                    dynamic_axes={"z": {2: "T"}, "f0": {1: "T"}, "audio": {2: "samples"}},
                    opset_version=17,
                    dynamo=False,
                )
                tmp_onnx.replace(onnx_path)
                tmp_onnx = None

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(4, min(8, (os.cpu_count() or 6)))
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(str(onnx_path), opts, providers=["CPUExecutionProvider"])
            self._onnx_dec_cache[cache_key] = sess
        except Exception as exc:
            if tmp_onnx is not None:
                try:
                    tmp_onnx.unlink(missing_ok=True)
                except OSError:
                    pass
            logger.debug("ONNX FP32 dec no disponible para %s (%s); usando PyTorch.", pth_path.name, exc)

    def _get_or_load_index(self, index_path: Optional[Path]):
        if index_path is None or not index_path.exists():
            return None, None
        key = f"{index_path.resolve()}::{index_path.stat().st_mtime_ns}"
        if key in self._index_cache:
            return self._index_cache[key]
        try:
            import faiss

            max_idx = 1 if self._device == "cpu" else 2
            if len(self._index_cache) >= max_idx:
                self._index_cache.clear()
            # Usar deserialize_index desde bytes en Python evita fallos C++ fopen() en rutas Windows con tildes (ej. 'C:\Users\Tomás')
            raw_buf = index_path.read_bytes()
            raw_bytes = np.frombuffer(raw_buf, dtype=np.uint8)
            idx = faiss.deserialize_index(raw_bytes)
            del raw_bytes, raw_buf
            if hasattr(idx, "nprobe") and hasattr(idx, "nlist"):
                idx.nprobe = min(4, max(1, int(idx.nlist)))
            # Almacenar big_npy en float16 reduce a la mitad la RAM del índice; se convierte a float32 solo al mezclar k=8
            big_npy = idx.reconstruct_n(0, idx.ntotal).astype(np.float16)
            self._index_cache[key] = (idx, big_npy)
            return idx, big_npy
        except Exception as exc:
            logger.warning("No se pudo cargar índice FAISS %s: %s", index_path.name, exc)
            return None, None

    def extract_features_16k(self, audio_16k: np.ndarray) -> np.ndarray:
        """Expone ContentVec-768 `[Frames, 768]` para construir índices FAISS de nuevos actores."""
        with self._lock:
            self._ensure_frontends()
            assert self._contentvec is not None
            return self._contentvec.extract(audio_16k)[0]

    def extract_f0_16k(self, audio_16k: np.ndarray, p_len: int) -> tuple[np.ndarray, np.ndarray]:
        """Devuelve `(f0_coarse [p_len] int64, f0_hz [p_len] float32)` a 100 Hz."""
        with self._lock:
            self._ensure_frontends()
            assert self._swift_f0 is not None
            f0 = self._swift_f0.compute_f0_100hz(audio_16k, p_len=p_len, hop_size=160)
        f0_mel_min = 1127.0 * math.log(1.0 + 50.0 / 700.0)
        f0_mel_max = 1127.0 * math.log(1.0 + 1100.0 / 700.0)
        f0_mel = 1127.0 * np.log(1.0 + f0 / 700.0)
        pos = f0_mel > 0
        f0_mel[pos] = (f0_mel[pos] - f0_mel_min) * 254.0 / (f0_mel_max - f0_mel_min) + 1.0
        f0_mel[f0_mel <= 1.0] = 1.0
        f0_mel[f0_mel > 255.0] = 255.0
        return np.rint(f0_mel).astype(np.int64), f0.astype(np.float32)

    def _convert_segment(
        self,
        net_g,
        audio0_16k: np.ndarray,
        pitch: Optional[object],
        pitchf: Optional[object],
        index,
        big_npy: Optional[np.ndarray],
        index_rate: float,
        version: str,
        protect: float,
    ) -> np.ndarray:
        import torch
        import torch.nn.functional as F

        assert self._contentvec is not None
        with torch.inference_mode():
            feats_np = self._contentvec.extract(audio0_16k)
            if version == "v1" and feats_np.shape[-1] == 768:
                # Proyección promedio por grupos 3->1 de emergencia si un checkpoint legado es v1 (256-dim)
                feats_np = feats_np.reshape(feats_np.shape[0], feats_np.shape[1], 256, 3).mean(axis=-1)
            feats = torch.from_numpy(feats_np).to(self._device)
            pitch_guidance = pitch is not None and pitchf is not None
            feats0 = feats.clone() if pitch_guidance else None

            if index is not None and big_npy is not None and len(big_npy) > 0 and index_rate > 0:
                npy = feats[0].detach().cpu().numpy().astype(np.float32)
                k = min(8, len(big_npy))
                score, ix = index.search(npy, k=k)
                valid = (ix >= 0) & (ix < len(big_npy)) & np.isfinite(score)
                if getattr(index, "metric_type", 1) == 0:  # METRIC_INNER_PRODUCT
                    w = np.where(valid, np.maximum(score, 1e-4) ** 2, 0.0)
                else:
                    w = np.square(1.0 / np.maximum(np.where(valid, score, np.inf), 1e-6))
                tot = w.sum(axis=1, keepdims=True)
                w = w / np.where(tot > 0, tot, 1.0)
                retrieved = np.sum(big_npy[np.where(valid, ix, 0)].astype(np.float32) * w[:, :, None], axis=1).astype(np.float32)
                np.copyto(retrieved, npy, where=(tot == 0))
                feats = torch.from_numpy(retrieved).unsqueeze(0).to(self._device) * float(index_rate) + (1.0 - float(index_rate)) * feats

            target_p_len = max(1, audio0_16k.shape[0] // 160)
            feats = F.interpolate(feats.permute(0, 2, 1), size=target_p_len, mode="linear", align_corners=False).permute(0, 2, 1)
            p_len = feats.shape[1]

            if pitch_guidance and feats0 is not None:
                feats0 = F.interpolate(feats0.permute(0, 2, 1), size=target_p_len, mode="linear", align_corners=False).permute(0, 2, 1)
                p_len = min(p_len, pitch.shape[1], pitchf.shape[1])
                pitch_s = pitch[:, :p_len]
                pitchf_s = pitchf[:, :p_len].float()
                if protect < 0.5:
                    pitchff = pitchf_s.clone()
                    pitchff[pitchf_s > 0] = 1.0
                    pitchff[pitchf_s < 1] = float(protect)
                    pf_u = pitchff.unsqueeze(-1)
                    feats = (feats[:, :p_len] * pf_u + feats0[:, :p_len] * (1.0 - pf_u)).to(feats0.dtype)
                else:
                    feats = feats[:, :p_len]
            else:
                feats = feats[:, :p_len]
                pitch_s, pitchf_s = None, None

            p_len_t = torch.tensor([p_len], device=self._device, dtype=torch.long)
            sid_t = torch.zeros(1, device=self._device, dtype=torch.long)
            onnx_dec = self._onnx_dec_cache.get(getattr(net_g, "_jarvis_cache_key", ""))
            if onnx_dec is not None and pitch_s is not None and pitchf_s is not None:
                g = net_g.emb_g(sid_t).unsqueeze(-1)
                m_p, logs_p, x_mask = net_g.enc_p(feats.float(), pitch_s, p_len_t)
                z_p = (m_p + torch.exp(logs_p) * torch.randn_like(m_p) * 0.66666) * x_mask
                z = net_g.flow(z_p, x_mask, g=g, reverse=True) * x_mask
                out_np = onnx_dec.run(
                    ["audio"],
                    {
                        "z": z.detach().cpu().numpy().astype(np.float32),
                        "f0": pitchf_s.detach().cpu().numpy().astype(np.float32),
                        "g": g.detach().cpu().numpy().astype(np.float32),
                    },
                )[0]
                return np.asarray(out_np[0, 0], dtype=np.float32)
            out = net_g.infer(feats.float(), p_len_t, pitch_s, pitchf_s, sid_t)[0][0, 0]
            return out.detach().cpu().float().numpy()

    def convert_waveform(
        self,
        source_f32: np.ndarray,
        source_sr: int,
        pth_path: Path,
        index_path: Optional[Path] = None,
        pitch_shift: int = 0,
        index_rate: float = 0.78,
        protect: float = 0.33,
        rms_mix_rate: float = 0.25,
    ) -> tuple[np.ndarray, int]:
        """Convierte `source_f32` (`[-1, 1]`) al timbre del actor RVC v2 y devuelve `(wav_f32, tgt_sr)`."""
        import torch

        src = np.asarray(source_f32, dtype=np.float32).reshape(-1)
        if src.size < 400:
            return src, source_sr

        with self._lock:
            self._ensure_frontends()
            assert self._swift_f0 is not None
            net_g, tgt_sr, use_f0, version = self._get_or_load_model(pth_path)
            index, big_npy = self._get_or_load_index(index_path) if index_rate > 0 else (None, None)

            audio_16k = resample_audio_fast(src, source_sr, 16000)
            peak = float(np.max(np.abs(audio_16k)))
            if peak < 1e-4:
                return np.zeros(max(1, int(len(audio_16k) * tgt_sr / 16000)), dtype=np.float32), tgt_sr
            if peak > 0.95:
                audio_16k = audio_16k * (0.95 / peak)
            from scipy import signal
            from scipy.ndimage import uniform_filter1d
            _bh, _ah = _get_bh_16k()
            audio_16k = signal.filtfilt(_bh, _ah, audio_16k).astype(np.float32)
            # Limpiar silencios muertos, acortar pausas excesivas de comas (<=0.16s) y proteger consonantes finales ('s')
            audio_16k = clean_and_tighten_donor_16k(audio_16k, max_pause_sec=0.16)

            window = 160
            # Padding compacto (0.12 s en frases cortas) para acelerar CPU sin perder calidad de borde
            pad_sec = 0.12 if len(audio_16k) < 16000 * 11 else 0.40
            t_pad = int(round(16000 * pad_sec / window)) * window
            t_pad_tgt = int(round(tgt_sr * (t_pad / 16000.0)))
            t_pad2 = t_pad * 2
            t_center = 16000 * 10
            t_query = 16000 * 1
            t_max = 16000 * 12

            opt_ts: list[int] = []
            if audio_16k.shape[0] > t_max:
                audio_sum = uniform_filter1d(np.abs(audio_16k), size=window, mode="nearest")
                for t in range(t_center, audio_16k.shape[0], t_center):
                    lo = max(0, t - t_query)
                    hi = min(len(audio_sum), t + t_query)
                    if hi > lo:
                        split = lo + int(np.argmin(audio_sum[lo:hi]))
                        opt_ts.append((split // window) * window)

            audio_pad = np.pad(audio_16k, (t_pad, t_pad), mode="reflect")
            p_len = audio_pad.shape[0] // window

            pitch_t = pitchf_t = None
            if use_f0:
                f0 = self._swift_f0.compute_f0_100hz(audio_pad, p_len=p_len, hop_size=window)
                if pitch_shift != 0:
                    f0 = f0 * (2.0 ** (float(pitch_shift) / 12.0))
                f0_bak = f0.copy()
                f0_mel_min = 1127.0 * math.log(1.0 + 50.0 / 700.0)
                f0_mel_max = 1127.0 * math.log(1.0 + 1100.0 / 700.0)
                f0_mel = 1127.0 * np.log(1.0 + f0 / 700.0)
                pos = f0_mel > 0
                f0_mel[pos] = (f0_mel[pos] - f0_mel_min) * 254.0 / (f0_mel_max - f0_mel_min) + 1.0
                f0_mel[f0_mel <= 1.0] = 1.0
                f0_mel[f0_mel > 255.0] = 255.0
                f0_coarse = np.rint(f0_mel).astype(np.int64)
                pitch_t = torch.from_numpy(f0_coarse[:p_len]).unsqueeze(0).to(self._device, dtype=torch.long)
                pitchf_t = torch.from_numpy(f0_bak[:p_len]).unsqueeze(0).to(self._device, dtype=torch.float32)

            s = 0
            last_t: Optional[int] = None
            chunks_out: list[np.ndarray] = []
            for t in opt_ts:
                sf_idx = s // window
                ef_idx = (t + t_pad2) // window
                seg = self._convert_segment(
                    net_g,
                    audio_pad[s : t + t_pad2 + window],
                    pitch_t[:, sf_idx:ef_idx] if pitch_t is not None else None,
                    pitchf_t[:, sf_idx:ef_idx] if pitchf_t is not None else None,
                    index,
                    big_npy,
                    index_rate,
                    version,
                    protect,
                )
                chunks_out.append(seg[t_pad_tgt : len(seg) - t_pad_tgt])
                s = t
                last_t = t

            tail_sf = (last_t // window) if last_t is not None else 0
            tail_seg = self._convert_segment(
                net_g,
                audio_pad[last_t:] if last_t is not None else audio_pad,
                pitch_t[:, tail_sf:] if pitch_t is not None else None,
                pitchf_t[:, tail_sf:] if pitchf_t is not None else None,
                index,
                big_npy,
                index_rate,
                version,
                protect,
            )
            if len(tail_seg) > 2 * t_pad_tgt:
                chunks_out.append(tail_seg[t_pad_tgt : len(tail_seg) - t_pad_tgt])
            else:
                chunks_out.append(tail_seg)

            audio_opt = np.concatenate(chunks_out).astype(np.float32)
            if rms_mix_rate < 0.999:
                audio_opt = _match_rms_envelope(audio_16k, audio_opt, tgt_sr, float(rms_mix_rate))
            # Compuerta de ruido y filtro anti-hiss de estudio para fondo completamente silencioso
            audio_opt = apply_studio_denoise_gate(audio_opt, tgt_sr)
            out_max = float(np.max(np.abs(audio_opt))) / 0.96
            if out_max > 1.0:
                audio_opt = audio_opt / out_max
            return audio_opt.astype(np.float32), tgt_sr


RVC_ENGINE = LocalRVCEngine()
