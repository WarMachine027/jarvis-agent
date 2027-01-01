"""Herramientas de archivos locales, archivos recientes (SolidWorks + Windows) y borrado protegido."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import unicodedata
import urllib.parse
import winreg
from pathlib import Path
from typing import Any

from jarvis.config import PROJECT_ROOT
from jarvis.core.known_folders import get_known_folder, get_user_search_roots, resolve_path_accent_insensitive
from jarvis.core.redact import is_sensitive_file, redact_secrets
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.strip().lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _compact(text: str) -> str:
    return _norm(text).replace(" ", "")


def _get_solidworks_recent_files() -> list[dict[str, Any]]:
    """Lee la lista exacta de archivos recientes desde el Registro de SolidWorks (todas las versiones)."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SolidWorks") as sw_root:
            idx = 0
            versions: list[str] = []
            while True:
                try:
                    sub = winreg.EnumKey(sw_root, idx)
                    if sub.upper().startswith("SOLIDWORKS"):
                        versions.append(sub)
                    idx += 1
                except OSError:
                    break
            # Priorizar versiones más recientes (ej. SOLIDWORKS 2025 antes que 2024)
            versions.sort(reverse=True)
            for ver in versions:
                mru_path = rf"Software\SolidWorks\{ver}\Recent File List"
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, mru_path) as mru:
                        entries: list[tuple[int, str]] = []
                        v_idx = 0
                        while True:
                            try:
                                name, val, _ = winreg.EnumValue(mru, v_idx)
                                v_idx += 1
                                if isinstance(val, str) and val.strip():
                                    m = re.match(r"File(\d+)", name, re.IGNORECASE)
                                    order = int(m.group(1)) if m else 999
                                    entries.append((order, val.strip()))
                            except OSError:
                                break
                        entries.sort(key=lambda x: x[0])
                        for order, fpath in entries:
                            key = fpath.lower()
                            if key in seen:
                                continue
                            seen.add(key)
                            p = Path(fpath)
                            results.append(
                                {
                                    "name": p.name,
                                    "path": str(p),
                                    "exists": p.exists(),
                                    "source": f"{ver} Recent (#{order})",
                                    "ext": p.suffix.lower(),
                                }
                            )
                except OSError:
                    continue
    except OSError:
        pass
    return results


def _get_solidworks_recent_folders() -> list[Path]:
    folders: list[Path] = []
    seen: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SolidWorks") as sw_root:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(sw_root, idx)
                    idx += 1
                except OSError:
                    break
                if not sub.upper().startswith("SOLIDWORKS"):
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\SolidWorks\{sub}\Recent Folder List") as key:
                        v_idx = 0
                        while True:
                            try:
                                _, val, _ = winreg.EnumValue(key, v_idx)
                                v_idx += 1
                                if isinstance(val, str) and val.strip():
                                    raw = val.split("|")[0].strip()
                                    if raw and raw.lower() not in seen:
                                        p = Path(raw)
                                        if p.exists() and p.is_dir():
                                            seen.add(raw.lower())
                                            folders.append(p)
                            except OSError:
                                break
                except OSError:
                    continue
    except OSError:
        pass
    return folders


def _get_windows_recent_files(limit: int = 50) -> list[dict[str, Any]]:
    """Lee los archivos recientes de Windows (%APPDATA%\\Microsoft\\Windows\\Recent) resolviendo sus .lnk."""
    recent_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    if not recent_dir.exists():
        return []

    def _safe_mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    lnks = sorted((p for p in recent_dir.glob("*.lnk")), key=_safe_mtime, reverse=True)[:limit]

    results: list[dict[str, Any]] = []
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            shell = win32com.client.Dispatch("WScript.Shell")
            for lnk in lnks:
                try:
                    target = shell.CreateShortcut(str(lnk)).TargetPath
                    if not target:
                        continue
                    tp = Path(target)
                    if tp.exists() and tp.is_file():
                        results.append(
                            {
                                "name": tp.name,
                                "path": str(tp),
                                "exists": True,
                                "source": "Windows Recent",
                                "ext": tp.suffix.lower(),
                            }
                        )
                except Exception:
                    continue
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    except Exception as exc:
        logger.debug("Error resolviendo Windows Recent: %s", exc)
    return results


def _get_office_recent_files(only_app: str = "") -> list[dict[str, Any]]:
    """Lee archivos recientes de Microsoft Word, Excel y PowerPoint desde el Registro de Office 16."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    target_apps = ("Word", "Excel", "PowerPoint")
    oa = only_app.strip().lower()
    if "word" in oa:
        target_apps = ("Word",)
    elif "excel" in oa:
        target_apps = ("Excel",)
    elif "powerpoint" in oa or "ppt" in oa:
        target_apps = ("PowerPoint",)
    for app_name in target_apps:
        base_path = rf"Software\Microsoft\Office\16.0\{app_name}\User MRU"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base_path) as base_key:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(base_key, idx)
                        idx += 1
                    except OSError:
                        break
                    mru_path = rf"{base_path}\{sub}\File MRU"
                    try:
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, mru_path) as mru_key:
                            v_idx = 0
                            while True:
                                try:
                                    vname, val, _ = winreg.EnumValue(mru_key, v_idx)
                                    v_idx += 1
                                except OSError:
                                    break
                                if not isinstance(val, str) or "*" not in val:
                                    continue
                                target = val.split("*", 1)[1].strip()
                                if not target or target.lower() in seen:
                                    continue
                                is_url = target.startswith(("http://", "https://"))
                                p = Path(target)
                                if not is_url and not p.exists():
                                    continue
                                seen.add(target.lower())
                                results.append(
                                    {
                                        "name": p.name if not is_url else urllib.parse.unquote(target.rsplit("/", 1)[-1]),
                                        "path": target,
                                        "exists": True,
                                        "source": f"Office {app_name} Recent",
                                        "ext": p.suffix.lower() if not is_url else "",
                                    }
                                )
                    except OSError:
                        continue
        except OSError:
            continue
    return results


def _get_vscode_recent_files(limit: int = 25) -> list[dict[str, Any]]:
    """Lee archivos y carpetas recientes de Visual Studio Code desde state.vscdb."""
    db_path = Path(os.environ.get("APPDATA", "")) / "Code" / "User" / "globalStorage" / "state.vscdb"
    if not db_path.exists():
        return []
    results: list[dict[str, Any]] = []
    try:
        import json

        uri_path = urllib.parse.quote(str(db_path.resolve()).replace("\\", "/"))
        conn = sqlite3.connect(f"file:///{uri_path}?mode=ro", uri=True, timeout=2.0)
        try:
            row = conn.execute(
                "SELECT value FROM ItemTable WHERE key = 'history.recentlyOpenedPathsList'"
            ).fetchone()
        finally:
            conn.close()
        if not row or not row[0]:
            return []
        data = json.loads(row[0])
        for entry in (data.get("entries") or [])[:limit]:
            uri = entry.get("fileUri") or entry.get("folderUri") or ""
            if not uri.startswith("file:///"):
                continue
            raw_path = urllib.parse.unquote(uri[len("file:///") :]).replace("/", "\\")
            p = Path(raw_path)
            if p.exists():
                results.append(
                    {
                        "name": p.name,
                        "path": str(p),
                        "exists": True,
                        "source": "VS Code Recent",
                        "ext": p.suffix.lower() if p.is_file() else "folder",
                    }
                )
    except Exception as exc:
        logger.debug("Error leyendo VS Code recent: %s", exc)
    return results


def _fuzzy_score_file(query: str, filename: str, full_path: str) -> float:
    """Puntúa coincidencia difusa (soporta 'chassis B4X' -> 'Chasis 2026 - V4 - X.SLDPRT')."""
    qn = _norm(query)
    qc = _compact(query)
    fn = _norm(filename)
    fc = _compact(filename)
    pc = _compact(full_path)
    if not qc:
        return 1.0

    # Ignorar palabras de relleno comunes al dictar por voz
    stop_words = {"archivo", "de", "el", "la", "los", "las", "solidworks", "reciente", "abre", "abrir", "en", "mi", "un"}
    raw_tokens = [t for t in qn.split() if t and t not in stop_words]
    if not raw_tokens:
        raw_tokens = qn.split()

    score = 0.0
    if fc == qc or fn == qn:
        score = 100.0
    elif qc in fc:
        score = 88.0
    else:
        # Coincidencia por tokens + tolerancia fonética (chasis/chassis, b4/v4)
        matched = 0
        for tok in raw_tokens:
            variants = {tok}
            if tok.startswith("b") and len(tok) >= 2:
                variants.add("v" + tok[1:])
            if tok.startswith("v") and len(tok) >= 2:
                variants.add("b" + tok[1:])
            if "ss" in tok:
                variants.add(tok.replace("ss", "s"))
            if any(v in fc for v in variants):
                matched += 2
            elif any(v in pc for v in variants):
                matched += 1
            else:
                # Separar letras+dígitos pegados como "2026v4x" -> ["2026", "v4", "x"]
                subparts = re.findall(r"[a-z]+|\d+", tok)
                if len(subparts) > 1:
                    sub_hits = sum(
                        1
                        for sp in subparts
                        if sp in fc or (sp.startswith("b") and ("v" + sp[1:]) in fc)
                    )
                    if sub_hits >= max(2, len(subparts) - 1):
                        matched += 2
        if matched > 0:
            score = (matched / (len(raw_tokens) * 2.0)) * 82.0

    # Penalizar copias temporales en AppData\Local\Temp frente a originales en OneDrive/Desktop/Downloads
    if "\\temp\\" in full_path.lower():
        score -= 18.0
    return score


def list_recent_files(query: str = "", app: str = "") -> ToolResult:
    """Lista archivos recientes de TODAS las apps (Windows Recent, Office Word/Excel/PPT, VS Code y SolidWorks)."""
    app_l = app.strip().lower()
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add_all(src_list: list[dict[str, Any]]) -> None:
        for f in src_list:
            key = f["path"].lower()
            if f.get("exists", True) and key not in seen:
                seen.add(key)
                items.append(f)

    if not app_l or "solid" in app_l or "cad" in app_l:
        _add_all(_get_solidworks_recent_files())
    if not app_l or any(k in app_l for k in ("word", "excel", "powerpoint", "office")):
        _add_all(_get_office_recent_files(only_app=app_l))
    if not app_l or any(k in app_l for k in ("code", "vscode", "visual studio")):
        _add_all(_get_vscode_recent_files())
    if not app_l or "solid" not in app_l:
        _add_all(_get_windows_recent_files(limit=50))

    if query.strip():
        scored = []
        for idx, it in enumerate(items):
            sc = _fuzzy_score_file(query, it["name"], it["path"])
            if sc >= 35.0:
                scored.append((sc + max(0.0, 5.0 - idx * 0.15), it))
        scored.sort(key=lambda x: x[0], reverse=True)
        items = [it for _, it in scored[:15]]
    else:
        items = items[:25]

    return ToolResult(ok=True, output={"count": len(items), "files": items})


def open_file(query: str, app: str = "") -> ToolResult:
    """Busca y abre directamente un archivo reciente de cualquier app (SolidWorks, Word, Excel, PowerPoint, VS Code, PDF, etc.)."""
    q = query.strip()
    if not q:
        return ToolResult(ok=False, output="Indica el nombre o la ruta del archivo a abrir.")

    # 1. Si ya es una ruta directa existente (o resuelta sin acentos / OneDrive KFM)
    direct = resolve_path_accent_insensitive(q)
    if direct is not None and direct.exists() and direct.is_file():
        try:
            os.startfile(str(direct))  # type: ignore[attr-defined]
            return ToolResult(ok=True, output=f"Archivo abierto directamente: {direct}")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude abrir '{direct}': {exc}")

    # 2. Buscar en recientes universales (SolidWorks + Office + VS Code + Windows Recent)
    candidates: list[tuple[float, str, str, str]] = []
    seen: set[str] = set()
    app_l = app.strip().lower()

    def _collect(entries: list[dict[str, Any]], app_bonus: float = 0.0) -> None:
        for idx, f in enumerate(entries):
            if not f.get("exists", True):
                continue
            fpath = str(f["path"])
            key = fpath.lower()
            if key in seen:
                continue
            seen.add(key)
            sc = _fuzzy_score_file(q, f["name"], fpath)
            if sc >= 35.0:
                bonus = max(0.0, 6.0 - idx * 0.2) + app_bonus
                candidates.append((sc + bonus, fpath, f["name"], f["source"]))

    _collect(_get_solidworks_recent_files(), app_bonus=6.0 if "solid" in app_l else 1.5)
    _collect(_get_office_recent_files(), app_bonus=6.0 if any(k in app_l for k in ("word", "excel", "powerpoint", "office")) else 1.5)
    _collect(_get_vscode_recent_files(), app_bonus=6.0 if "code" in app_l else 1.0)
    _collect(_get_windows_recent_files(limit=60), app_bonus=2.0)

    # 3. Si no apareció con alta confianza en recientes, buscar en carpetas recientes y Known Folders del usuario
    if not candidates or max(c[0] for c in candidates) < 60.0:
        search_roots = list(_get_solidworks_recent_folders()[:8]) + list(get_user_search_roots())

        checked_dirs: set[str] = set()
        for root in search_roots:
            if not root.exists() or not root.is_dir():
                continue
            rk = str(root).lower()
            if rk in checked_dirs:
                continue
            checked_dirs.add(rk)
            try:
                for dirpath, dirnames, filenames in os.walk(root):
                    rel_depth = len(Path(dirpath).relative_to(root).parts)
                    if rel_depth >= 3:
                        dirnames[:] = []
                    for fn in filenames:
                        fp = Path(dirpath) / fn
                        # Nunca abrir accesos directos (.lnk/.url) desde open_file: eso corresponde a open_app
                        # (evita lanzar scripts auxiliares tipo 'Activar Guardián Prioridad SOLIDWORKS.lnk').
                        if fp.suffix.lower() in (".lnk", ".url", ".exe", ".bat", ".cmd"):
                            continue
                        if str(fp).lower() in seen:
                            continue
                        sc = _fuzzy_score_file(q, fn, str(fp))
                        if sc >= 45.0:
                            seen.add(str(fp).lower())
                            candidates.append((sc, str(fp), fn, "Carpeta local"))
            except Exception:
                continue

    if not candidates:
        # Si el LLM llamó por error open_file con el nombre de un programa (ej. 'SolidWorks'),
        # delegar de forma segura a open_app (que sí rankea la app principal sobre scripts auxiliares).
        try:
            from jarvis.tools.windows_apps import open_app as _open_app, resolve_app_match
            matches = resolve_app_match(q)
            if matches and float(matches[0].get("score", 0)) >= 75.0:
                return _open_app(q)
        except Exception:
            pass
        return ToolResult(
            ok=False,
            output=f"No encontré ningún archivo reciente o local que coincida con '{q}'. Si querías abrir un programa, usa open_app.",
        )

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_score, best_path, best_name, best_src = candidates[0]
    try:
        os.startfile(best_path)  # type: ignore[attr-defined]
        return ToolResult(
            ok=True,
            output={
                "opened": best_path,
                "name": best_name,
                "source": best_src,
                "match_score": round(best_score, 1),
            },
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"Encontré '{best_path}', pero falló al abrirlo: {exc}")


def list_directory(path: str = "") -> ToolResult:
    if path.strip():
        resolved = resolve_path_accent_insensitive(path)
        target = resolved if resolved is not None else Path(path).expanduser()
    else:
        desk = get_known_folder("desktop")
        target = desk if desk is not None else (Path.home() / "Desktop")
    if not target.exists() or not target.is_dir():
        return ToolResult(ok=False, output=f"La carpeta '{target}' no existe.")
    items = []
    for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:60]:
        try:
            sz = entry.stat().st_size if entry.is_file() else None
        except OSError:
            sz = None
        items.append(
            {
                "name": entry.name,
                "type": "dir" if entry.is_dir() else "file",
                "size_bytes": sz,
            }
        )
    return ToolResult(ok=True, output={"path": str(target), "items": items})


def read_text_file(path: str, max_chars: int = 4000) -> ToolResult:
    resolved = resolve_path_accent_insensitive(path)
    target = resolved if resolved is not None else Path(path).expanduser()
    if not target.exists() or not target.is_file():
        return ToolResult(ok=False, output=f"El archivo '{target}' no existe.")
    if is_sensitive_file(target):
        return ToolResult(
            ok=False,
            output=f"Lectura bloqueada por política de privacidad sobre archivo sensible: '{target.name}'.",
        )
    limit = max(200, min(50000, int(max_chars)))
    try:
        # Lectura acotada en streaming (evita cargar archivos de varios GB en RAM)
        with target.open("r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read(limit + 1)
        truncated = len(raw) > limit
        content = redact_secrets(raw[:limit])
        if truncated:
            content += "\n... [truncado]"
        return ToolResult(ok=True, output={"path": str(target), "content": content, "truncated": truncated})
    except Exception as exc:
        return ToolResult(ok=False, output=f"No se pudo leer '{target}': {exc}")


def delete_file(path: str) -> ToolResult:
    """Elimina un archivo o carpeta (protegido por ConfirmationGuard y raíces críticas de Windows)."""
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return ToolResult(ok=False, output=f"No existe la ruta '{target}'.")
    t_norm = os.path.normcase(str(target))
    protected_roots = {
        os.path.normcase(str(Path(os.environ.get("WINDIR", r"C:\Windows")).resolve())),
        os.path.normcase(str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")).resolve())),
        os.path.normcase(str(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")).resolve())),
        os.path.normcase(str(Path.home().resolve())),
        os.path.normcase(str(PROJECT_ROOT.resolve())),
    }
    for alias in ("desktop", "documents", "downloads", "pictures", "music", "videos"):
        kf = get_known_folder(alias)
        if kf is not None:
            protected_roots.add(os.path.normcase(str(kf.resolve())))
    if len(target.parts) <= 2 or t_norm in protected_roots:
        return ToolResult(ok=False, output=f"Operación bloqueada por seguridad sobre ruta crítica: {target}")
    sys_dir = os.path.normcase(str(Path(os.environ.get("WINDIR", r"C:\Windows")).resolve()))
    if t_norm.startswith(sys_dir + os.sep):
        return ToolResult(ok=False, output=f"Operación bloqueada por seguridad dentro de Windows: {target}")
    try:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return ToolResult(ok=True, output=f"Eliminado correctamente: {target}")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error al eliminar '{target}': {exc}")


def register_file_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="list_recent_files",
            description="Lista los archivos recientes de SolidWorks (piezas .SLDPRT, ensamblajes .SLDASM, planos .SLDDRW) y de Windows (Word, Excel, PDF, etc.).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filtro opcional por nombre (ej. 'Chasis', 'Engranaje')."},
                    "app": {"type": "string", "description": "Opcional: 'SolidWorks' para listar solo archivos recientes de SolidWorks."},
                },
                "required": [],
            },
            handler=list_recent_files,
        )
    )
    registry.register(
        ToolSpec(
            name="open_file",
            description="Abre un DOCUMENTO o archivo reciente (.SLDPRT, .SLDASM, .PDF, .DOCX, .XLSX, .TXT). NO uses open_file para abrir programas/apps (para apps como SolidWorks, Spotify o WhatsApp usa SIEMPRE open_app).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Nombre aproximado o ruta del archivo (ej. 'Chasis 2026 V4 X', 'Probeta.SLDPRT')."},
                    "app": {"type": "string", "description": "Aplicación asociada opcional (ej. 'SolidWorks')."},
                },
                "required": ["query"],
            },
            handler=open_file,
        )
    )
    registry.register(
        ToolSpec(
            name="list_directory",
            description="Lista archivos y carpetas en una ruta local (por defecto el Escritorio).",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta de carpeta local."}
                },
                "required": [],
            },
            handler=list_directory,
        )
    )
    registry.register(
        ToolSpec(
            name="read_text_file",
            description="Lee el contenido de un archivo de texto local.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta del archivo de texto."},
                    "max_chars": {"type": "integer", "description": "Máximo de caracteres (por defecto 4000)."},
                },
                "required": ["path"],
            },
            handler=read_text_file,
        )
    )
    registry.register(
        ToolSpec(
            name="delete_file",
            description="Elimina un archivo o carpeta local. SIEMPRE requiere confirmación verbal explícita del usuario.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta exacta del archivo o carpeta a borrar."}
                },
                "required": ["path"],
            },
            handler=delete_file,
            sensitive=True,
            confirmation_template="Voy a eliminar permanentemente '{path}'. ¿Confirmas que lo borre? Di 'sí, confirma' o 'cancela'.",
        )
    )
