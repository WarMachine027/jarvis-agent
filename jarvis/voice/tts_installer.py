"""Catálogo e instalador en 1 clic de voces locales (Kokoro-82M, Piper TTS, Windows SAPI5 y Edge Neural)."""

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


VOICE_CATALOG: list[VoiceCatalogItem] = [
    VoiceCatalogItem(
        id="kokoro_base",
        engine="kokoro",
        label="Kokoro-82M v1.0 (paquete base: em_alex, ef_dora, em_santa)",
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
    ),
    VoiceCatalogItem(
        id="piper_es_mx_claude_high",
        engine="piper",
        label="Piper · Claude High (Español México, natural)",
        lang="es_MX",
        size_mb="~63 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/claude/high/es_MX-claude-high.onnx?download=true",
                "models/piper/es_MX-claude-high.onnx",
            ),
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/claude/high/es_MX-claude-high.onnx.json?download=true",
                "models/piper/es_MX-claude-high.onnx.json",
            ),
        ],
        voice_key="models/piper/es_MX-claude-high.onnx",
    ),
    VoiceCatalogItem(
        id="piper_es_mx_ald_medium",
        engine="piper",
        label="Piper · Ald Medium (Español México, ligera)",
        lang="es_MX",
        size_mb="~60 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/ald/medium/es_MX-ald-medium.onnx?download=true",
                "models/piper/es_MX-ald-medium.onnx",
            ),
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/ald/medium/es_MX-ald-medium.onnx.json?download=true",
                "models/piper/es_MX-ald-medium.onnx.json",
            ),
        ],
        voice_key="models/piper/es_MX-ald-medium.onnx",
    ),
    VoiceCatalogItem(
        id="piper_es_es_davefx_medium",
        engine="piper",
        label="Piper · DaveFX Medium (Español España, masculina)",
        lang="es_ES",
        size_mb="~63 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx?download=true",
                "models/piper/es_ES-davefx-medium.onnx",
            ),
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx.json?download=true",
                "models/piper/es_ES-davefx-medium.onnx.json",
            ),
        ],
        voice_key="models/piper/es_ES-davefx-medium.onnx",
    ),
    VoiceCatalogItem(
        id="piper_es_es_sharvard_medium",
        engine="piper",
        label="Piper · Sharvard Medium (Español España, clara)",
        lang="es_ES",
        size_mb="~63 MB",
        offline=True,
        files=[
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/sharvard/medium/es_ES-sharvard-medium.onnx?download=true",
                "models/piper/es_ES-sharvard-medium.onnx",
            ),
            (
                "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/sharvard/medium/es_ES-sharvard-medium.onnx.json?download=true",
                "models/piper/es_ES-sharvard-medium.onnx.json",
            ),
        ],
        voice_key="models/piper/es_ES-sharvard-medium.onnx",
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
            with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as out:
                total_len = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb and total_len > 0:
                        file_pct = downloaded / total_len
                        overall = int(((idx - 1 + file_pct) / total_files) * 100)
                        progress_cb(
                            f"[{idx}/{total_files}] {dest.name} ({downloaded / 1e6:.1f}/{total_len / 1e6:.1f} MB)",
                            overall,
                        )
        if progress_cb:
            progress_cb(f"✓ '{item.label}' instalado correctamente.", 100)
        return True
    except Exception as exc:
        logger.error("Error instalando voz %s: %s", item.id, exc)
        if progress_cb:
            progress_cb(f"✗ Error instalando {item.id}: {exc}", None)
        return False
