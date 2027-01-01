"""Resolución real de carpetas de Windows (OneDrive / idioma localizado) y rutas sin tildes (OpenUltron #568).

Usa `shell32.SHGetKnownFolderPath` en Windows 11 para respetar:
- Redirecciones de OneDrive Known Folder Move (`OneDrive\\Escritorio`, `OneDrive\\Documentos`, etc.)
- Nombres localizados en español (`Escritorio`, `Descargas`, `Documentos`, `Imágenes`, `Música`, `Vídeos`)
- Búsqueda segmento a segmento insensible a tildes y mayúsculas (`Ingenieria` -> `Ingeniería`).
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import unicodedata
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(guid_str: str) -> _GUID:
    parts = guid_str.strip("{}").split("-")
    d4_hex = parts[3] + parts[4]
    d4 = (ctypes.c_ubyte * 8)(*(int(d4_hex[i : i + 2], 16) for i in range(0, 16, 2)))
    return _GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), d4)


# Oficial Windows FOLDERID GUIDs
_FOLDER_IDS: dict[str, str] = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "public_desktop": "{C4AA340D-F20F-4863-AFEF-F87EF2E6BA25}",
    "programs": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}",
    "common_programs": "{0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8}",
    "onedrive": "{A52BBA46-E9E1-435F-B3D9-28DAA648C0F6}",
}

_LOCALIZED_ALIASES: dict[str, str] = {
    "desktop": "desktop",
    "escritorio": "desktop",
    "documents": "documents",
    "documentos": "documents",
    "docs": "documents",
    "downloads": "downloads",
    "descargas": "downloads",
    "pictures": "pictures",
    "imagenes": "pictures",
    "fotos": "pictures",
    "music": "music",
    "musica": "music",
    "videos": "videos",
    "public_desktop": "public_desktop",
    "programs": "programs",
    "common_programs": "common_programs",
    "onedrive": "onedrive",
}

_FALLBACK_SUBDIR: dict[str, str] = {
    "desktop": "Desktop",
    "documents": "Documents",
    "downloads": "Downloads",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
}


def _fold_name(text: str) -> str:
    n = unicodedata.normalize("NFKD", (text or "").strip().lower())
    return "".join(ch for ch in n if not unicodedata.combining(ch))


@lru_cache(maxsize=16)
def get_known_folder(name: str) -> Path:
    """Devuelve la ruta real del sistema para una Known Folder (soporta alias ES/EN y OneDrive)."""
    key = _LOCALIZED_ALIASES.get(_fold_name(name), _fold_name(name))
    guid_str = _FOLDER_IDS.get(key)
    if sys.platform == "win32" and guid_str:
        try:
            shell32 = ctypes.windll.shell32
            ole32 = ctypes.windll.ole32
            guid = _make_guid(guid_str)
            p_path = ctypes.c_wchar_p()
            hr = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p_path))
            if hr == 0 and p_path.value:
                res = Path(p_path.value)
                ole32.CoTaskMemFree(p_path)
                if res.exists():
                    return res
                return res
            if p_path.value:
                ole32.CoTaskMemFree(p_path)
        except Exception as exc:
            logger.debug("SHGetKnownFolderPath fallo para '%s': %s", key, exc)

    if key == "public_desktop":
        return Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"
    if key == "onedrive":
        od = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer") or ""
        return Path(od) if od else Path.home() / "OneDrive"
    sub = _FALLBACK_SUBDIR.get(key, name)
    return Path.home() / sub


def get_user_search_roots() -> list[Path]:
    """Lista ordenada y sin duplicados de carpetas reales del usuario para buscar archivos."""
    seen: set[str] = set()
    roots: list[Path] = []
    for k in ("desktop", "documents", "downloads", "pictures", "music", "videos", "onedrive"):
        p = get_known_folder(k)
        norm = os.path.normcase(str(p))
        if p.exists() and norm not in seen:
            seen.add(norm)
            roots.append(p)
    # Incluir también subcarpetas OneDrive con nombre traducido (ej. OneDrive\Escritorio)
    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        od_raw = os.environ.get(env_key, "").strip()
        if not od_raw:
            continue
        od = Path(od_raw)
        if not od.exists():
            continue
        for sub in ("Escritorio", "Desktop", "Documentos", "Documents", "Descargas", "Downloads"):
            cand = od / sub
            norm = os.path.normcase(str(cand))
            if cand.exists() and norm not in seen:
                seen.add(norm)
                roots.append(cand)
    return roots


def resolve_path_accent_insensitive(raw_path: str | Path) -> Path:
    """Resuelve alias localizados (`Escritorio/...`, `Descargas/...`) y segmentos sin tildes (`Ingenieria` -> `Ingeniería`)."""
    txt = str(raw_path or "").strip()
    if not txt:
        return Path.home()
    p = Path(txt).expanduser()
    if p.exists():
        return p

    # Comprobar si el primer segmento es un alias de Known Folder ("escritorio/archivo.pdf", "descargas/guia.pdf")
    parts = [pt for pt in txt.replace("\\", "/").split("/") if pt]
    if parts:
        first_key = _LOCALIZED_ALIASES.get(_fold_name(parts[0]))
        if first_key and not p.is_absolute():
            cur = get_known_folder(first_key)
            rest = parts[1:]
        elif p.is_absolute() and p.anchor:
            cur = Path(p.anchor)
            rest = list(p.parts[1:])
        else:
            return p

        for seg in rest:
            direct = cur / seg
            if direct.exists():
                cur = direct
                continue
            # Buscar coincidencia insensible a tildes y mayúsculas dentro de cur
            target_f = _fold_name(seg)
            matched: Optional[Path] = None
            try:
                if cur.is_dir():
                    for child in cur.iterdir():
                        if _fold_name(child.name) == target_f:
                            matched = child
                            break
            except OSError:
                matched = None
            cur = matched if matched is not None else direct
        return cur
    return p
