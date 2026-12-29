"""Catálogo ampliado, instalador y desinstalador en 1 clic de voces locales (Kokoro-82M, Piper, SAPI5 y Edge Neural)."""

from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

ProgressCB = Callable[[str, Optional[int]], None]

# Manifiesto oficial del GitHub Release `voices-rvc-v2` (tamaño exacto + timestamp).
# Permite detectar cambios en cualquier dispositivo, reemplazar SOLO archivos actualizados y borrar obsoletos.
RVC_MANIFEST_FILE = PROJECT_ROOT / "models" / "rvc" / ".manifest.json"
RVC_RELEASE_MANIFEST: dict[str, dict[str, object]] = {
    "added_circ_v2.index": {"size": 205195899, "updated_at": "2026-12-28T03:10:41Z"},
    "added_edith_v2.index": {"size": 15936059, "updated_at": "2026-12-29T17:23:24Z"},
    "added_jarvis_v2.index": {"size": 50607619, "updated_at": "2026-12-28T17:19:34Z"},
    "added_ultron_v2.index": {"size": 23072419, "updated_at": "2026-12-28T03:10:19Z"},
    "added_viernes_v2.index": {"size": 25625739, "updated_at": "2026-12-28T17:20:09Z"},
    "circ.pth": {"size": 55173364, "updated_at": "2026-12-28T03:10:13Z"},
    "edith.pth": {"size": 55173364, "updated_at": "2026-12-29T17:23:27Z"},
    "jarvis.pth": {"size": 55175216, "updated_at": "2026-12-28T17:19:42Z"},
    "ultron.pth": {"size": 55173827, "updated_at": "2026-12-28T03:10:22Z"},
    "viernes.pth": {"size": 55175679, "updated_at": "2026-12-28T17:19:50Z"},
}


def load_local_rvc_manifest() -> dict[str, dict[str, object]]:
    if not RVC_MANIFEST_FILE.exists():
        return {}
    try:
        data = json.loads(RVC_MANIFEST_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_local_rvc_manifest(data: dict[str, dict[str, object]]) -> None:
    try:
        RVC_MANIFEST_FILE.parent.mkdir(parents=True, exist_ok=True)
        RVC_MANIFEST_FILE.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    except Exception as exc:
        logger.debug("No se pudo guardar .manifest.json de RVC: %s", exc)


def is_rvc_asset_up_to_date(dest: Path, local_manifest: Optional[dict[str, dict[str, object]]] = None) -> bool:
    """Comprueba si un archivo RVC local coincide en tamaño y revisión con RVC_RELEASE_MANIFEST."""
    if not dest.exists() or dest.stat().st_size <= 100:
        return False
    expected = RVC_RELEASE_MANIFEST.get(dest.name)
    if not expected:
        return True
    exp_size = int(expected.get("size", 0) or 0)
    if exp_size > 0 and dest.stat().st_size != exp_size:
        return False
    lm = local_manifest if local_manifest is not None else load_local_rvc_manifest()
    local_entry = lm.get(dest.name)
    exp_ts = str(expected.get("updated_at") or "")
    if exp_ts and local_entry and str(local_entry.get("updated_at") or "") != exp_ts:
        return False
    return True


def prune_obsolete_rvc_files() -> list[Path]:
    """Elimina pesos legacy/huérfanos (.pth/.index/.zip/.part) en los 5 personajes oficiales y .part en models/."""
    removed: list[Path] = []
    models_dir = PROJECT_ROOT / "models"
    rvc_dir = models_dir / "rvc"
    # Eliminar carpeta obsoleta models/rvc/cortana_v2 si quedó de pruebas anteriores
    import shutil

    old_c2 = rvc_dir / "cortana_v2"
    if old_c2.is_dir():
        try:
            shutil.rmtree(old_c2, ignore_errors=True)
            removed.append(old_c2)
        except OSError:
            pass
    for char_name in ("circ", "cortana", "edith", "jarvis", "ultron", "viernes"):
        char_dir = rvc_dir / char_name
        if not char_dir.exists():
            continue
        if char_name == "cortana":
            keep = {"es_mx-cortana-19669-epoch-high.onnx", "es_mx-cortana-19669-epoch-high.onnx.json"}
        else:
            keep = {f"{char_name}.pth".lower(), f"added_{char_name}_v2.index".lower()}
        for f in list(char_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in (".pth", ".index", ".zip", ".part"):
                if f.name.lower() not in keep:
                    try:
                        f.unlink(missing_ok=True)
                        removed.append(f)
                    except OSError:
                        pass
    # Limpiar descargas interrumpidas (.part) en todo models/
    if models_dir.exists():
        for part in models_dir.rglob("*.part"):
            try:
                part.unlink(missing_ok=True)
                removed.append(part)
            except OSError:
                pass
    return removed


@dataclass
class VoiceCatalogItem:
    id: str
    engine: str          # "kokoro" | "piper" | "sapi" | "edge"
    label: str
    lang: str
    size_mb: str
    offline: bool
    files: list[tuple[str, str]]  # (url, relative_dest_under_project)
    voice_key: str = ""
    region: str = ""     # Para filtros rápidos ("Kokoro", "México", "España", "Argentina", "Inglés")
    quality: str = ""    # "Alta", "Media", "Ultra ligera"


_HF_PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_HF_HIRCOIR_MODELS = "https://huggingface.co/HirCoir/tts.hircoir.eu.org.models/resolve/main"
_HF_HIRCOIR_SPACE = "https://huggingface.co/spaces/HirCoir/Piper-TTS-Spanish/resolve/main"


def _custom_piper_item(
    item_id: str,
    label: str,
    lang: str,
    region: str,
    quality: str,
    size_mb: str,
    base_url_no_ext: str,
    local_name: str,
) -> VoiceCatalogItem:
    return VoiceCatalogItem(
        id=item_id,
        engine="piper",
        label=label,
        lang=lang,
        size_mb=size_mb,
        offline=True,
        files=[
            (f"{base_url_no_ext}.onnx?download=true", f"models/piper/{local_name}.onnx"),
            (f"{base_url_no_ext}.onnx.json?download=true", f"models/piper/{local_name}.onnx.json"),
        ],
        voice_key=f"models/piper/{local_name}.onnx",
        region=region,
        quality=quality,
    )


def _piper_item(
    item_id: str,
    label: str,
    lang: str,
    region: str,
    quality: str,
    size_mb: str,
    hf_rel_no_ext: str,
    local_name: str,
) -> VoiceCatalogItem:
    return VoiceCatalogItem(
        id=item_id,
        engine="piper",
        label=label,
        lang=lang,
        size_mb=size_mb,
        offline=True,
        files=[
            (f"{_HF_PIPER}/{hf_rel_no_ext}.onnx?download=true", f"models/piper/{local_name}.onnx"),
            (f"{_HF_PIPER}/{hf_rel_no_ext}.onnx.json?download=true", f"models/piper/{local_name}.onnx.json"),
        ],
        voice_key=f"models/piper/{local_name}.onnx",
        region=region,
        quality=quality,
    )


VOICE_CATALOG: list[VoiceCatalogItem] = [
    # --- Motor RVC v2 (Actores de Doblaje Reales en Español Latino · 40/48 kHz 100% Local) ---
    VoiceCatalogItem(
        id="rvc_base_frontends",
        engine="rvc",
        label="★ Motor Base RVC v2 Local (ContentVec-768 ONNX + SwiftF0 ONNX · Requerido para voces de actores)",
        lang="multi",
        size_mb="360 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/IAHispano/Applio/resolve/main/Resources/predictors/swift.onnx",
                "models/rvc/base/swift.onnx",
            ),
            (
                "https://huggingface.co/NaruseMioShirakana/MoeSS-SUBModel/resolve/main/vec-768-layer-12.onnx",
                "models/rvc/base/vec-768-layer-12.onnx",
            ),
        ],
        voice_key="char_jarvis",
        region="Personajes",
        quality="Estudio 40/48 kHz",
    ),
    VoiceCatalogItem(
        id="rvc_actor_ultron",
        engine="rvc",
        label="★ RVC v2 · Ultrón (Moisés Palacios · GAN 280 ep 40 kHz Español Latino)",
        lang="es_MX",
        size_mb="75 MB",
        offline=True,
        files=[
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/ultron.pth",
                "models/rvc/ultron/ultron.pth",
            ),
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/added_ultron_v2.index",
                "models/rvc/ultron/added_ultron_v2.index",
            ),
        ],
        voice_key="char_ultron",
        region="Personajes",
        quality="Actor GAN (40 kHz)",
    ),
    VoiceCatalogItem(
        id="rvc_actor_viernes",
        engine="rvc",
        label="★ RVC v2 · Viernes / Friday (Cony Madera · GAN 280 ep 40 kHz Español Latino)",
        lang="es_MX",
        size_mb="77 MB",
        offline=True,
        files=[
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/viernes.pth",
                "models/rvc/viernes/viernes.pth",
            ),
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/added_viernes_v2.index",
                "models/rvc/viernes/added_viernes_v2.index",
            ),
        ],
        voice_key="char_viernes",
        region="Personajes",
        quality="Actriz GAN (40 kHz)",
    ),
    VoiceCatalogItem(
        id="rvc_actor_cortana",
        engine="rvc",
        label="★ RVC · Cortana / Joyeuse (Erica Edwards · Piper 19,669 ep en RVC · Halo Latino)",
        lang="es_MX",
        size_mb="63 MB",
        offline=True,
        files=[
            (
                f"{_HF_HIRCOIR_SPACE}/es_MX-cortana-19669-epoch-high.onnx",
                "models/rvc/cortana/es_MX-cortana-19669-epoch-high.onnx",
            ),
            (
                f"{_HF_HIRCOIR_SPACE}/es_MX-cortana-19669-epoch-high.onnx.json",
                "models/rvc/cortana/es_MX-cortana-19669-epoch-high.onnx.json",
            ),
        ],
        voice_key="char_cortana",
        region="Personajes",
        quality="★ Oficial (Piper 19,669 ep en RVC)",
    ),
    VoiceCatalogItem(
        id="rvc_actor_jarvis",
        engine="rvc",
        label="★ RVC v2 · Jarvis (Milton Wolch · GAN 300 ep 40 kHz Español Latino)",
        lang="es_MX",
        size_mb="101 MB",
        offline=True,
        files=[
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/jarvis.pth",
                "models/rvc/jarvis/jarvis.pth",
            ),
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/added_jarvis_v2.index",
                "models/rvc/jarvis/added_jarvis_v2.index",
            ),
        ],
        voice_key="char_jarvis",
        region="Personajes",
        quality="Actor GAN (40 kHz)",
    ),
    VoiceCatalogItem(
        id="rvc_actor_circ",
        engine="rvc",
        label="★ RVC v2 · CIRC (Claudia Garzón · GAN 320 ep 40 kHz Español Latino)",
        lang="es_MX",
        size_mb="248 MB",
        offline=True,
        files=[
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/circ.pth",
                "models/rvc/circ/circ.pth",
            ),
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/added_circ_v2.index",
                "models/rvc/circ/added_circ_v2.index",
            ),
        ],
        voice_key="char_circ",
        region="Personajes",
        quality="Actriz GAN (40 kHz)",
    ),
    VoiceCatalogItem(
        id="rvc_actor_edith",
        engine="rvc",
        label="★ RVC v2 · E.D.I.T.H. (Claudia Beck · VisionQuest GAN 280 ep 40 kHz Español Latino)",
        lang="es_MX",
        size_mb="68 MB",
        offline=True,
        files=[
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/edith.pth",
                "models/rvc/edith/edith.pth",
            ),
            (
                "https://github.com/WarMachine027/jarvis-agent/releases/download/voices-rvc-v2/added_edith_v2.index",
                "models/rvc/edith/added_edith_v2.index",
            ),
        ],
        voice_key="char_edith",
        region="Personajes",
        quality="Actriz GAN (40 kHz)",
    ),
    # --- Kokoro-82M v1.0 + 5 Personajes Icónicos en Español Latino ---
    VoiceCatalogItem(
        id="kokoro_base",
        engine="kokoro",
        label="★ Kokoro-82M v1.0 + 5 Personajes Español Latino (Ultrón, Jarvis, Viernes, Cortana/Joyeuse, CIRC + 54 voces)",
        lang="es / en",
        size_mb="~120 MB",
        offline=True,
        files=[
            (
                "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
                "models/kokoro/kokoro-v1.0.int8.onnx",
            ),
            (
                "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
                "models/kokoro/voices-v1.0.bin",
            ),
        ],
        voice_key="char_jarvis",
        region="Personajes",
        quality="Rival de Edge (24 kHz)",
    ),
    VoiceCatalogItem(
        id="kokoro_tuner_onnx",
        engine="kokoro",
        label="⚡ Clonador Instantáneo ONNX para Kokoro (clona tu voz en 1 s en CPU · Sin PyTorch)",
        lang="es / multi",
        size_mb="55 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/remsky/kokoro-inno-clone-tuner/resolve/v0.2.0-onnx/model.safetensors",
                "models/kokoro_tuner/model.safetensors",
            ),
            (
                "https://huggingface.co/remsky/kokoro-inno-clone-tuner/resolve/v0.2.0-onnx/model.onnx",
                "models/kokoro_tuner/model.onnx",
            ),
        ],
        voice_key="char_jarvis",
        region="Personajes",
        quality="Clonación Zero-Shot",
    ),
    # --- Piper · Personajes Entrenados y Voces Neurales Latinoamericanas ---
    _custom_piper_item(
        "piper_es_mx_cortana_high",
        "Piper · ★ Cortana / Joyeuse (Halo Infinite Español Latino · 19,669 épocas High)",
        "es_MX", "Personajes", "Muy alta", "60 MB",
        f"{_HF_HIRCOIR_SPACE}/es_MX-cortana-19669-epoch-high",
        "es_MX-cortana-19669-epoch-high",
    ),
    _custom_piper_item(
        "piper_es_mx_cortana_ce",
        "Piper · ★ Cortana Clásica CE (Halo Español Latino)",
        "es_MX", "Personajes", "Alta", "60 MB",
        "https://huggingface.co/HirCoir/piper-voice-es_MX-Cortana-CE-Legacy/resolve/main/es_MX-Cortana-CE-Legacy",
        "es_MX-Cortana-CE-Legacy",
    ),
    _custom_piper_item(
        "piper_es_mx_darkred",
        "Piper · ★ Darkred Grave (Español Latino profundo · estilo Ultrón en Piper)",
        "es_MX", "Personajes", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-Darkred",
        "es_MX-Darkred",
    ),
    _custom_piper_item(
        "piper_es_mx_veritasium_high",
        "Piper · ★ Veritasium Latino High (Español Latino cálido · estilo Jarvis en Piper)",
        "es_MX", "Personajes", "Muy alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-Veritasium-high",
        "es_MX-Veritasium-high",
    ),
    _custom_piper_item(
        "piper_es_mx_laura_v2",
        "Piper · ★ Laura v2 High (Español Latino femenina natural · estilo Viernes en Piper)",
        "es_MX", "Personajes", "Muy alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-laura_v2",
        "es_MX-laura_v2",
    ),
    _custom_piper_item(
        "piper_es_mx_sorah_v2",
        "Piper · ★ Sorah v2 High (Español Latino femenina brillante · estilo CIRC en Piper)",
        "es_MX", "Personajes", "Muy alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-Sorah_V2",
        "es_MX-Sorah_V2",
    ),
    _custom_piper_item(
        "piper_en_us_jarvis_ucm",
        "Piper · ★ Jarvis MCU High (Inglés UCM original Iron Man)",
        "en_US", "Personajes", "Muy alta", "108 MB",
        f"{_HF_HIRCOIR_SPACE}/en_us-jarvis_ucm-high",
        "en_us-jarvis_ucm-high",
    ),
    _custom_piper_item(
        "piper_en_gb_jarvis_high",
        "Piper · ★ Jarvis Británico High (Inglés UK clásico)",
        "en_GB", "Personajes", "Alta", "63 MB",
        "https://huggingface.co/vishalrao8/piper-jarvis-high/resolve/main/en_GB-jarvis-high",
        "en_GB-jarvis-high",
    ),
    _custom_piper_item(
        "piper_es_mx_doctops",
        "Piper · DocTops (Español Latino, narrador grave de misterio)",
        "es_MX", "México", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-DocTops",
        "es_MX-DocTops",
    ),
    _custom_piper_item(
        "piper_es_mx_emma_high",
        "Piper · Emma High (Español Latino, femenina cálida y natural)",
        "es_MX", "México", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-emma-high",
        "es_MX-emma-high",
    ),
    _custom_piper_item(
        "piper_es_mx_hircoir",
        "Piper · HirCoir (Español México, masculina clara)",
        "es_MX", "México", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-HirCoir",
        "es_MX-HirCoir",
    ),
    _custom_piper_item(
        "piper_es_mx_nate",
        "Piper · Nate (Español México, masculina dinámica)",
        "es_MX", "México", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_MX-Nate",
        "es_MX-Nate",
    ),
    _custom_piper_item(
        "piper_es_ar_elena",
        "Piper · Elena Latino (Español Argentina, femenina nítida)",
        "es_AR", "Argentina", "Alta", "60 MB",
        f"{_HF_HIRCOIR_MODELS}/es_ARG-Elena",
        "es_ARG-Elena",
    ),
    # --- Piper · Español México ---
    _piper_item(
        "piper_es_mx_claude_high",
        "Piper · Claude High (Español México, natural)",
        "es_MX", "México", "Alta", "60 MB",
        "es/es_MX/claude/high/es_MX-claude-high",
        "es_MX-claude-high",
    ),
    _piper_item(
        "piper_es_mx_ald_medium",
        "Piper · Ald Medium (Español México, masculina equilibrada)",
        "es_MX", "México", "Media", "60 MB",
        "es/es_MX/ald/medium/es_MX-ald-medium",
        "es_MX-ald-medium",
    ),
    _piper_item(
        "piper_es_mx_ald_xlow",
        "Piper · Ald X-Low (Español México, ULTRA LIGERA para portátiles)",
        "es_MX", "México", "Ultra ligera", "20 MB",
        "es/es_MX/ald/x_low/es_MX-ald-x_low",
        "es_MX-ald-x_low",
    ),
    # --- Piper · Español España ---
    _piper_item(
        "piper_es_es_davefx_medium",
        "Piper · DaveFX Medium (Español España, masculina)",
        "es_ES", "España", "Media", "60 MB",
        "es/es_ES/davefx/medium/es_ES-davefx-medium",
        "es_ES-davefx-medium",
    ),
    _piper_item(
        "piper_es_es_sharvard_medium",
        "Piper · Sharvard Medium (Español España, clara)",
        "es_ES", "España", "Media", "73 MB",
        "es/es_ES/sharvard/medium/es_ES-sharvard-medium",
        "es_ES-sharvard-medium",
    ),
    _piper_item(
        "piper_es_es_carlfm_medium",
        "Piper · CarlFM Medium (Español España, masculina grave)",
        "es_ES", "España", "Media", "60 MB",
        "es/es_ES/carlfm/medium/es_ES-carlfm-medium",
        "es_ES-carlfm-medium",
    ),
    # --- Piper · Español Argentina ---
    _piper_item(
        "piper_es_ar_daniela_high",
        "Piper · Daniela High (Español Argentina, femenina alta calidad)",
        "es_AR", "Argentina", "Alta", "109 MB",
        "es/es_AR/daniela/high/es_AR-daniela-high",
        "es_AR-daniela-high",
    ),
    # --- Piper · Inglés (bilingüe / estilo Jarvis británico o US) ---
    _piper_item(
        "piper_en_gb_alan_medium",
        "Piper · Alan Medium (Inglés británico, estilo clásico Jarvis)",
        "en_GB", "Inglés", "Media", "60 MB",
        "en/en_GB/alan/medium/en_GB-alan-medium",
        "en_GB-alan-medium",
    ),
    _piper_item(
        "piper_en_gb_alan_low",
        "Piper · Alan Low (Inglés británico, ligera)",
        "en_GB", "Inglés", "Ligera", "60 MB",
        "en/en_GB/alan/low/en_GB-alan-low",
        "en_GB-alan-low",
    ),
    _piper_item(
        "piper_en_gb_cori_medium",
        "Piper · Cori Medium (Inglés británico, femenina)",
        "en_GB", "Inglés", "Media", "60 MB",
        "en/en_GB/cori/medium/en_GB-cori-medium",
        "en_GB-cori-medium",
    ),
    _piper_item(
        "piper_en_gb_cori_high",
        "Piper · Cori High (Inglés británico, alta calidad)",
        "en_GB", "Inglés", "Alta", "109 MB",
        "en/en_GB/cori/high/en_GB-cori-high",
        "en_GB-cori-high",
    ),
    _piper_item(
        "piper_en_us_lessac_high",
        "Piper · Lessac High (Inglés US, alta calidad)",
        "en_US", "Inglés", "Alta", "109 MB",
        "en/en_US/lessac/high/en_US-lessac-high",
        "en_US-lessac-high",
    ),
    _piper_item(
        "piper_en_us_lessac_medium",
        "Piper · Lessac Medium (Inglés US, equilibrada)",
        "en_US", "Inglés", "Media", "60 MB",
        "en/en_US/lessac/medium/en_US-lessac-medium",
        "en_US-lessac-medium",
    ),
    _piper_item(
        "piper_en_us_lessac_low",
        "Piper · Lessac Low (Inglés US, rápida CPU)",
        "en_US", "Inglés", "Ligera", "60 MB",
        "en/en_US/lessac/low/en_US-lessac-low",
        "en_US-lessac-low",
    ),
    _piper_item(
        "piper_en_us_amy_medium",
        "Piper · Amy Medium (Inglés US, femenina natural)",
        "en_US", "Inglés", "Media", "60 MB",
        "en/en_US/amy/medium/en_US-amy-medium",
        "en_US-amy-medium",
    ),
    _piper_item(
        "piper_en_us_amy_low",
        "Piper · Amy Low (Inglés US, ligera)",
        "en_US", "Inglés", "Ligera", "60 MB",
        "en/en_US/amy/low/en_US-amy-low",
        "en_US-amy-low",
    ),
    _piper_item(
        "piper_en_us_ryan_high",
        "Piper · Ryan High (Inglés US, masculina alta calidad)",
        "en_US", "Inglés", "Alta", "115 MB",
        "en/en_US/ryan/high/en_US-ryan-high",
        "en_US-ryan-high",
    ),
    _piper_item(
        "piper_en_us_ryan_medium",
        "Piper · Ryan Medium (Inglés US, masculina clara)",
        "en_US", "Inglés", "Media", "60 MB",
        "en/en_US/ryan/medium/en_US-ryan-medium",
        "en_US-ryan-medium",
    ),
    _piper_item(
        "piper_en_us_ryan_low",
        "Piper · Ryan Low (Inglés US, ligera)",
        "en_US", "Inglés", "Ligera", "60 MB",
        "en/en_US/ryan/low/en_US-ryan-low",
        "en_US-ryan-low",
    ),
    _piper_item(
        "piper_en_us_joe_medium",
        "Piper · Joe Medium (Inglés US, masculina cálida)",
        "en_US", "Inglés", "Media", "60 MB",
        "en/en_US/joe/medium/en_US-joe-medium",
        "en_US-joe-medium",
    ),
    _piper_item(
        "piper_en_us_danny_medium",
        "Piper · Danny Medium (Inglés US, masculina)",
        "en_US", "Inglés", "Media", "60 MB",
        "en/en_US/danny/medium/en_US-danny-medium",
        "en_US-danny-medium",
    ),
    _piper_item(
        "piper_en_us_libritts_r_medium",
        "Piper · LibriTTS-R Medium (Inglés US, multihablante)",
        "en_US", "Inglés", "Media", "75 MB",
        "en/en_US/libritts_r/medium/en_US-libritts_r-medium",
        "en_US-libritts_r-medium",
    ),
    _piper_item(
        "piper_en_gb_northern_male_medium",
        "Piper · Northern Male (Inglés británico, grave)",
        "en_GB", "Inglés", "Media", "60 MB",
        "en/en_GB/northern_english_male/medium/en_GB-northern_english_male-medium",
        "en_GB-northern_english_male-medium",
    ),
    _piper_item(
        "piper_en_gb_jenny_dioco_medium",
        "Piper · Jenny Dioco (Inglés británico, femenina)",
        "en_GB", "Inglés", "Media", "60 MB",
        "en/en_GB/jenny_dioco/medium/en_GB-jenny_dioco-medium",
        "en_GB-jenny_dioco-medium",
    ),
    _piper_item(
        "piper_en_gb_alba_medium",
        "Piper · Alba Medium (Inglés británico escocés)",
        "en_GB", "Inglés", "Media", "60 MB",
        "en/en_GB/alba/medium/en_GB-alba-medium",
        "en_GB-alba-medium",
    ),
    # --- Piper · Portugués (Brasil) ---
    _piper_item(
        "piper_pt_br_faber_medium",
        "Piper · Faber Medium (Portugués Brasil, masculina)",
        "pt_BR", "Portugués", "Media", "60 MB",
        "pt/pt_BR/faber/medium/pt_BR-faber-medium",
        "pt_BR-faber-medium",
    ),
    _piper_item(
        "piper_pt_br_edresson_medium",
        "Piper · Edresson Medium (Portugués Brasil, clara)",
        "pt_BR", "Portugués", "Media", "60 MB",
        "pt/pt_BR/edresson/medium/pt_BR-edresson-medium",
        "pt_BR-edresson-medium",
    ),
    # --- Piper · Francés ---
    _piper_item(
        "piper_fr_fr_siwis_medium",
        "Piper · Siwis Medium (Francés, femenina natural)",
        "fr_FR", "Francés", "Media", "60 MB",
        "fr/fr_FR/siwis/medium/fr_FR-siwis-medium",
        "fr_FR-siwis-medium",
    ),
    _piper_item(
        "piper_fr_fr_siwis_low",
        "Piper · Siwis Low (Francés, ULTRA LIGERA)",
        "fr_FR", "Francés", "Ultra ligera", "27 MB",
        "fr/fr_FR/siwis/low/fr_FR-siwis-low",
        "fr_FR-siwis-low",
    ),
    _piper_item(
        "piper_fr_fr_tom_medium",
        "Piper · Tom Medium (Francés, masculina)",
        "fr_FR", "Francés", "Media", "61 MB",
        "fr/fr_FR/tom/medium/fr_FR-tom-medium",
        "fr_FR-tom-medium",
    ),
    _piper_item(
        "piper_fr_fr_upmc_medium",
        "Piper · UPMC Medium (Francés, expresiva)",
        "fr_FR", "Francés", "Media", "73 MB",
        "fr/fr_FR/upmc/medium/fr_FR-upmc-medium",
        "fr_FR-upmc-medium",
    ),
    # --- Piper · Italiano ---
    _piper_item(
        "piper_it_it_paola_medium",
        "Piper · Paola Medium (Italiano, femenina)",
        "it_IT", "Italiano", "Media", "60 MB",
        "it/it_IT/paola/medium/it_IT-paola-medium",
        "it_IT-paola-medium",
    ),
    _piper_item(
        "piper_it_it_riccardo_xlow",
        "Piper · Riccardo X-Low (Italiano, ULTRA LIGERA)",
        "it_IT", "Italiano", "Ultra ligera", "27 MB",
        "it/it_IT/riccardo/x_low/it_IT-riccardo-x_low",
        "it_IT-riccardo-x_low",
    ),
    # --- Piper · Alemán ---
    _piper_item(
        "piper_de_de_thorsten_high",
        "Piper · Thorsten High (Alemán, masculina alta calidad)",
        "de_DE", "Alemán", "Alta", "109 MB",
        "de/de_DE/thorsten/high/de_DE-thorsten-high",
        "de_DE-thorsten-high",
    ),
    _piper_item(
        "piper_de_de_thorsten_medium",
        "Piper · Thorsten Medium (Alemán, masculina)",
        "de_DE", "Alemán", "Media", "60 MB",
        "de/de_DE/thorsten/medium/de_DE-thorsten-medium",
        "de_DE-thorsten-medium",
    ),
    _piper_item(
        "piper_de_de_thorsten_low",
        "Piper · Thorsten Low (Alemán, ligera)",
        "de_DE", "Alemán", "Ligera", "60 MB",
        "de/de_DE/thorsten/low/de_DE-thorsten-low",
        "de_DE-thorsten-low",
    ),
    _piper_item(
        "piper_de_de_eva_k_xlow",
        "Piper · Eva K X-Low (Alemán, ULTRA LIGERA 20 MB)",
        "de_DE", "Alemán", "Ultra ligera", "20 MB",
        "de/de_DE/eva_k/x_low/de_DE-eva_k-x_low",
        "de_DE-eva_k-x_low",
    ),
]


def is_item_installed(item: VoiceCatalogItem) -> bool:
    return all((PROJECT_ROOT / rel).exists() and (PROJECT_ROOT / rel).stat().st_size > 100 for _, rel in item.files)


def list_installed_piper_voices() -> list[str]:
    piper_dir = PROJECT_ROOT / "models" / "piper"
    if not piper_dir.exists():
        return []
    return sorted(f"models/piper/{p.name}" for p in piper_dir.glob("*.onnx"))


def list_sapi_voices() -> list[str]:
    """Lista las voces offline integradas en Windows 11 (SAPI5)."""
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        voices = speaker.GetVoices()
        return [str(voices.Item(i).GetDescription()) for i in range(voices.Count)]
    except Exception as exc:
        logger.debug("No se pudieron listar voces SAPI5: %s", exc)
        return []


EDGE_SPANISH_VOICES = [
    "es-MX-JorgeNeural",
    "es-MX-DaliaNeural",
    "es-MX-GerardoNeural",
    "es-MX-CarlotaNeural",
    "es-MX-LucianoNeural",
    "es-MX-MarinaNeural",
    "es-MX-RenataNeural",
    "es-MX-YagoNeural",
    "es-CO-GonzaloNeural",
    "es-CO-SalomeNeural",
    "es-ES-AlvaroNeural",
    "es-ES-ElviraNeural",
    "es-ES-XimenaNeural",
    "es-AR-TomasNeural",
    "es-AR-ElenaNeural",
    "es-CL-LorenzoNeural",
    "es-CL-CatalinaNeural",
    "es-PE-AlexNeural",
    "es-PE-CamilaNeural",
    "es-US-AlonsoNeural",
    "es-US-PalomaNeural",
    "es-VE-SebastianNeural",
    "es-VE-PaolaNeural",
    "es-EC-LuisNeural",
    "es-EC-AndreaNeural",
    "es-BO-MarceloNeural",
    "es-BO-SofiaNeural",
    "es-UY-MateoNeural",
    "es-UY-ValentinaNeural",
    "es-PY-MarioNeural",
    "es-PY-TaniaNeural",
    "es-CR-JuanNeural",
    "es-CR-MariaNeural",
    "es-CU-ManuelNeural",
    "es-CU-BelkysNeural",
    "es-DO-EmilioNeural",
    "es-DO-RamonaNeural",
    "es-GT-AndresNeural",
    "es-GT-MartaNeural",
    "es-HN-CarlosNeural",
    "es-HN-KarlaNeural",
    "es-NI-FedericoNeural",
    "es-NI-YolandaNeural",
    "es-PA-RobertoNeural",
    "es-PA-MargaritaNeural",
    "es-PR-VictorNeural",
    "es-PR-KarinaNeural",
    "es-SV-RodrigoNeural",
    "es-SV-LorenaNeural",
]


def install_voice_item(item: VoiceCatalogItem, progress_cb: Optional[ProgressCB] = None) -> bool:
    """Descarga todos los archivos de una entrada del catálogo con progreso."""
    total_files = len(item.files)
    is_official_rvc = item.engine == "rvc" and item.id.startswith("rvc_actor_")
    local_manifest = load_local_rvc_manifest() if is_official_rvc else {}
    try:
        for idx, (url, rel_dest) in enumerate(item.files, start=1):
            dest = PROJECT_ROOT / rel_dest
            dest.parent.mkdir(parents=True, exist_ok=True)
            if is_official_rvc:
                if is_rvc_asset_up_to_date(dest, local_manifest):
                    if progress_cb:
                        progress_cb(f"[{idx}/{total_files}] {dest.name} ya está actualizado.", int(idx * 100 / total_files))
                    continue
                if dest.exists():
                    dest.unlink(missing_ok=True)
            elif dest.exists() and dest.stat().st_size > 100:
                if progress_cb:
                    progress_cb(f"[{idx}/{total_files}] {dest.name} ya instalado.", int(idx * 100 / total_files))
                continue

            if progress_cb:
                progress_cb(f"[{idx}/{total_files}] Descargando {dest.name}...", int((idx - 1) * 100 / total_files))

            tmp_path = dest.with_suffix(dest.suffix + ".part")
            expected_total = 0
            for attempt in range(15):
                cur_bytes = tmp_path.stat().st_size if tmp_path.exists() else 0
                headers = {"User-Agent": "JarvisLocalSetup/1.0"}
                if cur_bytes > 0:
                    headers["Range"] = f"bytes={cur_bytes}-"
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        code = resp.getcode()
                        cl = int(resp.headers.get("Content-Length") or 0)
                        if code == 206 and cur_bytes > 0:
                            total = expected_total or (cur_bytes + cl)
                            mode = "ab"
                            done = cur_bytes
                        else:
                            total = cl
                            mode = "wb"
                            done = 0
                        if total > 0:
                            expected_total = total
                        with open(tmp_path, mode) as out:
                            while True:
                                chunk = resp.read(256 * 1024)
                                if not chunk:
                                    break
                                out.write(chunk)
                                done += len(chunk)
                                if progress_cb and total > 0:
                                    file_pct = min(1.0, done / total)
                                    overall = int(((idx - 1) + file_pct) * 100 / total_files)
                                    progress_cb(
                                        f"[{idx}/{total_files}] {dest.name} ({done / 1e6:.1f} / {total / 1e6:.1f} MB)",
                                        overall,
                                    )
                    if expected_total <= 0 or tmp_path.stat().st_size >= expected_total:
                        break
                except Exception as retry_exc:
                    if attempt >= 14:
                        raise
                    import time as _time

                    logger.debug("Reintentando descarga %s (intento %d): %s", dest.name, attempt + 1, retry_exc)
                    _time.sleep(1.5)
            if expected_total > 0 and tmp_path.stat().st_size < expected_total:
                raise IOError(f"Descarga incompleta de {dest.name} ({tmp_path.stat().st_size}/{expected_total} bytes)")
            if url.lower().split("?", 1)[0].endswith(".zip") and zipfile.is_zipfile(tmp_path):
                with zipfile.ZipFile(tmp_path, "r") as zf:
                    zf.extractall(dest.parent)
                tmp_path.unlink(missing_ok=True)
            else:
                tmp_path.replace(dest)

        # Limpiar archivos legacy y registrar versión exacta en .manifest.json
        if is_official_rvc and item.files:
            for _, rel in item.files:
                fname = (PROJECT_ROOT / rel).name
                if fname in RVC_RELEASE_MANIFEST:
                    local_manifest[fname] = dict(RVC_RELEASE_MANIFEST[fname])
            save_local_rvc_manifest(local_manifest)
            prune_obsolete_rvc_files()
        if progress_cb:
            progress_cb(f"✓ {item.label} instalada.", 100)
        return True
    except Exception as exc:
        logger.exception("Error descargando voz %s: %s", item.id, exc)
        if progress_cb:
            progress_cb(f"✗ Error instalando {item.label}: {exc}", 0)
        return False


def uninstall_voice_item(item: VoiceCatalogItem) -> tuple[bool, float]:
    """Elimina los archivos locales de una voz para liberar espacio en disco.

    Devuelve (ok, mb_liberados).
    """
    freed_bytes = 0
    try:
        for _, rel_dest in item.files:
            dest = PROJECT_ROOT / rel_dest
            if dest.exists():
                freed_bytes += dest.stat().st_size
                dest.unlink(missing_ok=True)
            part = dest.with_suffix(dest.suffix + ".part")
            if part.exists():
                freed_bytes += part.stat().st_size
                part.unlink(missing_ok=True)
        return True, round(freed_bytes / (1024 * 1024), 1)
    except Exception as exc:
        logger.exception("Error desinstalando voz %s: %s", item.id, exc)
        return False, round(freed_bytes / (1024 * 1024), 1)
