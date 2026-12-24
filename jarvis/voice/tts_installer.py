"""Catálogo ampliado, instalador y desinstalador en 1 clic de voces locales (Kokoro-82M, Piper, SAPI5 y Edge Neural)."""

from __future__ import annotations

import logging
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

ProgressCB = Callable[[str, Optional[int]], None]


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
    # --- Kokoro-82M v1.0 (multivoz en un solo paquete) ---
    VoiceCatalogItem(
        id="kokoro_base",
        engine="kokoro",
        label="Kokoro-82M v1.0 (multivoz: em_alex, ef_dora, em_santa, af_heart, am_michael)",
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
        voice_key="em_alex",
        region="Kokoro",
        quality="Muy alta",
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
    "es-CO-GonzaloNeural",
    "es-CO-SalomeNeural",
    "es-ES-AlvaroNeural",
    "es-ES-ElviraNeural",
    "es-ES-ArnauNeural",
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
]


def install_voice_item(item: VoiceCatalogItem, progress_cb: Optional[ProgressCB] = None) -> bool:
    """Descarga todos los archivos de una entrada del catálogo con progreso."""
    total_files = len(item.files)
    try:
        for idx, (url, rel_dest) in enumerate(item.files, start=1):
            dest = PROJECT_ROOT / rel_dest
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.stat().st_size > 100:
                if progress_cb:
                    progress_cb(f"[{idx}/{total_files}] {dest.name} ya instalado.", int(idx * 100 / total_files))
                continue

            if progress_cb:
                progress_cb(f"[{idx}/{total_files}] Descargando {dest.name}...", int((idx - 1) * 100 / total_files))

            req = urllib.request.Request(url, headers={"User-Agent": "JarvisLocalSetup/1.0"})
            tmp_path = dest.with_suffix(dest.suffix + ".part")
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_path, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress_cb and total > 0:
                        file_pct = done / total
                        overall = int(((idx - 1) + file_pct) * 100 / total_files)
                        progress_cb(
                            f"[{idx}/{total_files}] {dest.name} ({done / 1e6:.1f} / {total / 1e6:.1f} MB)",
                            overall,
                        )
            tmp_path.replace(dest)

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
