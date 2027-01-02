"""Herramientas para controlar aplicaciones de Windows (escritorio, accesos directos y Microsoft Store / UWP)."""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

import psutil
import win32con
import win32gui
import win32process

from jarvis.core.known_folders import get_known_folder
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

# Caché en memoria de apps del menú Inicio (escritorio + Microsoft Store + .lnk)
_START_CACHE_LOCK = threading.Lock()
_START_APPS_CACHE: list[dict[str, str]] = []
_START_LNK_CACHE: list[dict[str, str]] = []
_START_CACHE_TS: float = 0.0
_START_CACHE_FAIL_TS: float = 0.0

# Palabras de herramientas secundarias/instaladores que deben quedar detrás de la app principal
_AUXILIARY_WORDS = {
    "asistente",
    "gestor",
    "instalacion",
    "descargas",
    "programador",
    "prueba",
    "rendimiento",
    "monitor",
    "manager",
    "library",
    "routing",
    "composer",
    "electrical",
    "inspection",
    "visualize",
    "treehouse",
    "boost",
    "viewer",
    "client",
    "license",
    "uninstall",
    "desinstalar",
    "configuraciones",
    "ayuda",
    "help",
    "rx",
    "fast start",
    "guardian",
    "optimizar",
    "optimizacion",
    "activar",
    "desactivar",
    "prioridad",
    "script",
    "server",
    "install",
    "remove",
    "patch",
    "repair",
    "fix",
}


def _norm_text(text: str) -> str:
    # Quitar extensiones de acceso directo (.url, .lnk, .exe), símbolos de marca (™, ®, ©) y acentos
    t = re.sub(r"\.(url|lnk|exe)\b", " ", text.strip(), flags=re.IGNORECASE)
    t = t.replace("™", " ").replace("®", " ").replace("©", " ")
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^\w\s]", " ", t)
    roman_map = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8"}
    tokens = [roman_map.get(tok, tok) for tok in t.split()]
    return " ".join(tokens).strip()


def _compact(text: str) -> str:
    return _norm_text(text).replace(" ", "")


def _refresh_app_caches(force_refresh: bool = False) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    global _START_APPS_CACHE, _START_LNK_CACHE, _START_CACHE_TS, _START_CACHE_FAIL_TS
    with _START_CACHE_LOCK:
        now = time.time()
        if _START_APPS_CACHE and not force_refresh and (now - _START_CACHE_TS) < 300:
            return _START_APPS_CACHE, _START_LNK_CACHE
        if not _START_APPS_CACHE and not force_refresh and (now - _START_CACHE_FAIL_TS) < 30:
            return _START_APPS_CACHE, _START_LNK_CACHE

        # 1. Get-StartApps (incluye apps de Microsoft Store y Win32 registradas)
        ps_cmd = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=15,
                encoding="utf-8",
                errors="replace",
                **hidden_subprocess_kwargs(),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if isinstance(data, dict):
                    data = [data]
                _START_APPS_CACHE = [
                    {"name": str(item.get("Name", "")), "app_id": str(item.get("AppID", "")), "source": "startapp"}
                    for item in data
                    if item.get("Name") and item.get("AppID")
                ]
            else:
                _START_CACHE_FAIL_TS = time.time()
        except Exception as exc:
            _START_CACHE_FAIL_TS = time.time()
            logger.warning("Error obteniendo Get-StartApps: %s", exc)

        # 2. Accesos directos .lnk y .url del Escritorio (incluye OneDrive) y Menú Inicio
        desktop_kf = get_known_folder("desktop")
        lnk_dirs = [
            desktop_kf if desktop_kf is not None else (Path.home() / "Desktop"),
            Path.home() / "Desktop",
            Path(r"C:\Users\Public\Desktop"),
            Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        ]
        lnks: list[dict[str, str]] = []
        seen_paths: set[str] = set()
        for base in lnk_dirs:
            if not base.exists():
                continue
            is_desktop = "desktop" in str(base).lower() or "escritorio" in str(base).lower()
            try:
                iterator = base.iterdir() if is_desktop else base.rglob("*")
                for p in iterator:
                    if not p.is_file() or p.suffix.lower() not in (".lnk", ".url"):
                        continue
                    sp = str(p).lower()
                    if sp in seen_paths or "\\startup\\" in sp:
                        continue
                    seen_paths.add(sp)
                    lnks.append(
                        {
                            "name": p.stem,
                            "path": str(p),
                            "source": "desktop_shortcut" if is_desktop else "lnk",
                        }
                    )
            except Exception:
                continue

        _START_LNK_CACHE = lnks
        _START_CACHE_TS = time.time()
        return _START_APPS_CACHE, _START_LNK_CACHE


def _score_candidate(query: str, cand_name: str, is_lnk: bool) -> float:
    """Calcula una puntuación de coincidencia (mayor = mejor). 0 = no coincide."""
    qn = _norm_text(query)
    qc = _compact(query)
    cn = _norm_text(cand_name)
    cc = _compact(cand_name)
    if not qc or not cc:
        return 0.0

    score = 0.0
    if cn == qn or cc == qc:
        score = 100.0
    elif cc.startswith(qc):
        # Ej. "solidworks" -> "solidworks 2025" (excelente coincidencia)
        score = 88.0 - min(20.0, (len(cc) - len(qc)) * 0.6)
    elif qc in cc:
        score = 70.0 - min(20.0, (len(cc) - len(qc)) * 0.4)
    else:
        # Coincidencia por tokens o similitud difusa (tolera errores de voz como "serverpunk" -> "cyberpunk")
        q_tokens = [t for t in qn.split() if len(t) >= 2]
        c_tokens = [t for t in cn.split() if len(t) >= 2]
        if q_tokens and all(t in cc for t in q_tokens):
            score = 65.0 - min(18.0, len(cc) * 0.2)
        elif q_tokens and c_tokens:
            # Contar cuántos tokens coinciden exacta o difusamente (>=0.72)
            hits = 0.0
            for qt in q_tokens:
                if qt in cc:
                    hits += 1.0
                else:
                    best_tok = max((difflib.SequenceMatcher(None, qt, ct).ratio() for ct in c_tokens), default=0.0)
                    if best_tok >= 0.72:
                        hits += best_tok
            token_ratio = hits / len(q_tokens)
            seq_ratio = difflib.SequenceMatcher(None, qc, cc).ratio()
            combined = max(token_ratio, seq_ratio)
            if combined >= 0.68:
                score = combined * 78.0
            else:
                return 0.0
        else:
            return 0.0

    # Penalizar herramientas auxiliares/instaladores salvo que el usuario haya pedido esa palabra explícitamente
    for aux in _AUXILIARY_WORDS:
        if aux in cn and aux not in qn:
            score -= 22.0

    # Ligera preferencia por .lnk directos en programas Win32 (evitan fallos de ProgID/shell:AppsFolder)
    if is_lnk:
        score += 3.0

    return score


def resolve_app_match(app_name: str) -> list[dict[str, Any]]:
    """Devuelve los mejores candidatos ordenados para un nombre de aplicación."""
    aliases = {
        "calculadora": "Calculator",
        "bloc de notas": "Notepad",
        "blog de notas": "Notepad",
        "explorador": "File Explorer",
        "explorador de archivos": "File Explorer",
        "configuracion": "Settings",
        "configuración": "Settings",
        "edge": "Microsoft Edge",
        "navegador": "Microsoft Edge",
        "paint": "Paint",
        "terminal": "Terminal",
        "cmd": "Command Prompt",
        "correo": "Outlook",
        "solid works": "SOLIDWORKS",
        "soliworks": "SOLIDWORKS",
        "solidwork": "SOLIDWORKS",
    }
    raw_q = app_name.strip()
    norm_q = aliases.get(_norm_text(raw_q), raw_q)

    start_apps, lnks = _refresh_app_caches()
    scored: list[tuple[float, dict[str, Any]]] = []

    for item in lnks:
        sc = _score_candidate(norm_q, item["name"], is_lnk=True)
        if sc > 0:
            scored.append((sc, item))

    for item in start_apps:
        sc = _score_candidate(norm_q, item["name"], is_lnk=False)
        if sc > 0:
            scored.append((sc, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [dict(item, score=round(sc, 1)) for sc, item in scored[:10]]


def list_apps(query: str = "") -> ToolResult:
    """Lista aplicaciones instaladas (escritorio y Microsoft Store), filtrando opcionalmente por nombre."""
    start_apps, _ = _refresh_app_caches()
    q = query.strip()
    if q:
        matches = resolve_app_match(q)
        return ToolResult(ok=True, output={"count": len(matches), "apps": matches})
    return ToolResult(ok=True, output={"count": len(start_apps), "apps": start_apps[:40]})


def _has_matching_window_or_process(query: str, prev_hwnds: Optional[set[int]] = None) -> tuple[bool, str]:
    """Verifica rápidamente si existe una ventana visible o proceso activo que coincida con `query`."""
    terms = _expand_close_terms(query)
    if not terms:
        return False, ""
    if any(k in query.lower() for k in ("explorador de archivos", "file explorer", "explorador")):
        for w in _enum_visible_windows():
            try:
                cls_name = win32gui.GetClassName(w["hwnd"])
            except Exception:
                cls_name = ""
            if cls_name in ("CabinetWClass", "ExploreWClass"):
                if prev_hwnds is None or w["hwnd"] not in prev_hwnds:
                    return True, f"ventana '{w['title']}'"
        return False, ""

    for w in _enum_visible_windows():
        if prev_hwnds is not None and w["hwnd"] in prev_hwnds:
            continue
        t_low = w["title"].lower()
        p_low = w["process"].lower()
        if any(_term_matches(term, t_low) or _term_matches(term, p_low) for term in terms):
            return True, f"ventana '{w['title']}' ({w['process']})"
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name and any(_term_matches(term, name) for term in terms):
                return True, f"proceso {proc.info.get('name')}"
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False, ""


def _wait_for_open(query: str, prev_hwnds: set[int], timeout_s: float = 2.4) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ok_win, desc = _has_matching_window_or_process(query, prev_hwnds=prev_hwnds)
        if ok_win:
            return True, desc
        time.sleep(0.25)
    # Respaldo: quizá ya estaba abierto/cargando y trajo su ventana existente
    return _has_matching_window_or_process(query, prev_hwnds=None)


def open_app(app_name: str) -> ToolResult:
    """Abre cualquier aplicación o juego instalado en Windows y verifica si su ventana/proceso inició."""
    query = app_name.strip()
    if not query:
        return ToolResult(ok=False, output="Debes indicar el nombre de la aplicación o juego.")

    prev_hwnds = {w["hwnd"] for w in _enum_visible_windows()}
    candidates = resolve_app_match(query)

    for chosen in candidates[:3]:
        if chosen["source"] in ("lnk", "desktop_shortcut") and chosen.get("path"):
            try:
                # os.startfile usa ShellExecute de Windows: abre .lnk, .url (Steam/Epic/web) y maneja UAC sin abrir CMD
                os.startfile(chosen["path"])  # type: ignore[attr-defined]
                verified, v_desc = _wait_for_open(query, prev_hwnds, timeout_s=2.4)
                if verified:
                    return ToolResult(
                        ok=True,
                        output=f"Abierto y verificado '{chosen['name']}' ({v_desc}).",
                    )
                return ToolResult(
                    ok=True,
                    output=f"Se lanzó '{chosen['name']}' ({Path(chosen['path']).name}), pero aún está cargando (sin ventana visible todavía).",
                )
            except OSError as exc:
                logger.warning("Falló os.startfile('%s'): %s", chosen["path"], exc)
                continue

        if chosen["source"] == "startapp" and chosen.get("app_id"):
            try:
                os.startfile(f"shell:AppsFolder\\{chosen['app_id']}")  # type: ignore[attr-defined]
                verified, v_desc = _wait_for_open(query, prev_hwnds, timeout_s=2.4)
                if verified:
                    return ToolResult(ok=True, output=f"Abierto y verificado '{chosen['name']}' ({v_desc}).")
                return ToolResult(
                    ok=True,
                    output=f"Aplicación '{chosen['name']}' lanzada vía shell:AppsFolder, pero aún está cargando.",
                )
            except Exception:
                try:
                    subprocess.Popen(
                        ["explorer.exe", f"shell:AppsFolder\\{chosen['app_id']}"],
                        **hidden_subprocess_kwargs(),
                    )
                    verified, v_desc = _wait_for_open(query, prev_hwnds, timeout_s=2.4)
                    if verified:
                        return ToolResult(ok=True, output=f"Abierto y verificado '{chosen['name']}' ({v_desc}).")
                    return ToolResult(
                        ok=True,
                        output=f"Aplicación '{chosen['name']}' lanzada vía shell:AppsFolder, pero aún está cargando.",
                    )
                except Exception as exc:
                    logger.warning("Falló shell:AppsFolder para %s: %s", chosen["name"], exc)
                    continue

    # Solo intentar os.startfile directo si es un comando/ejecutable real en PATH o ruta existente (NUNCA cmd /c start a ciegas)
    import shutil

    if Path(query).exists() or shutil.which(query):
        try:
            os.startfile(query)  # type: ignore[attr-defined]
            verified, v_desc = _wait_for_open(query, prev_hwnds, timeout_s=2.0)
            if verified:
                return ToolResult(ok=True, output=f"Abierto y verificado '{query}' ({v_desc}).")
            return ToolResult(ok=True, output=f"Iniciado '{query}' (verificación pendiente: aún cargando).")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude iniciar '{query}': {exc}")

    return ToolResult(
        ok=False,
        output=(
            f"No encontré ningún acceso directo (.lnk/.url) en Escritorio/Inicio ni app en shell:AppsFolder "
            f"que coincida con '{app_name}'. Usa list_apps o desktop_screenshot para verificar el nombre exacto."
        ),
    )


def _is_window_cloaked(hwnd: int) -> bool:
    """Detecta ventanas 'cloaked' (DWMWA_CLOAKED=14), como CoreWindow vacías de apps UWP/Store minimizadas (OpenUltron #516)."""
    try:
        import ctypes
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _enum_visible_windows() -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if _is_window_cloaked(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc_name = ""
        try:
            proc_name = psutil.Process(pid).name()
        except Exception:
            pass
        windows.append({"hwnd": hwnd, "title": title, "pid": pid, "process": proc_name})
        return True

    win32gui.EnumWindows(_cb, None)
    return windows


def focus_window(title_or_app: str) -> ToolResult:
    """Trae al frente una ventana abierta (insensible a acentos; prioriza el proceso real sobre pestañas de navegador)."""
    q = _norm_text(title_or_app)
    if not q:
        return ToolResult(ok=False, output="Especifica el nombre o título de la ventana.")

    browser_procs = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe"}
    matches: list[tuple[int, dict[str, Any]]] = []
    for w in _enum_visible_windows():
        p_norm = _norm_text(w["process"])
        t_norm = _norm_text(w["title"])
        p_hit = q in p_norm
        t_hit = q in t_norm
        if not (p_hit or t_hit):
            continue
        is_browser = w["process"].lower() in browser_procs
        # Priorizar coincidencia en nombre de proceso real > título de app nativa > pestaña de navegador
        if p_hit:
            prio = 30
        elif not is_browser:
            prio = 20
        else:
            prio = 5
        matches.append((prio, w))

    matches.sort(key=lambda item: item[0], reverse=True)
    for _prio, w in matches:
        hwnd = w["hwnd"]
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            else:
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            win32gui.BringWindowToTop(hwnd)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            return ToolResult(ok=True, output=f"Ventana enfocada: '{w['title']}' ({w['process']}).")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude enfocar '{w['title']}': {exc}")

    return ToolResult(ok=False, output=f"No encontré ninguna ventana abierta que coincida con '{title_or_app}'.")


_CLOSE_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "edge": ("msedge", "edge"),
    "navegador": ("msedge", "chrome", "brave", "firefox", "opera", "edge"),
    "microsoft edge": ("msedge", "edge"),
    "chrome": ("chrome",),
    "google chrome": ("chrome",),
    "solidworks": ("sldworks", "solidworks"),
    "solid works": ("sldworks", "solidworks"),
    "solid": ("sldworks", "solidworks"),
    "word": ("winword", "word"),
    "excel": ("excel",),
    "powerpoint": ("powerpnt", "powerpoint"),
    "calculadora": ("calculator", "calculatorapp", "calc"),
    "bloc de notas": ("notepad", "bloc de notas"),
    "notepad": ("notepad",),
    "paint": ("mspaint", "paint"),
    "vs code": ("code.exe", "visual studio code", "vscode"),
    "vscode": ("code.exe", "visual studio code", "vscode"),
    "visual studio code": ("code.exe", "visual studio code"),
    "spotify": ("spotify",),
    "whatsapp": ("whatsapp",),
    "discord": ("discord",),
    "steam": ("steam",),
    "telegram": ("telegram",),
    "youtube music": ("youtube music",),
    "configuracion": ("systemsettings", "configuración", "settings"),
    "configuración": ("systemsettings", "configuración", "settings"),
    "ajustes": ("systemsettings", "configuración", "settings"),
    "administrador de tareas": ("taskmgr", "administrador de tareas"),
    "terminal": ("windowsterminal", "terminal"),
    "cmd": ("cmd.exe", "símbolo del sistema"),
    "vlc": ("vlc",),
    "explorador de archivos": ("cabinetwclass", "explorador de archivos", "file explorer", "explorador"),
    "explorador": ("cabinetwclass", "explorador de archivos", "file explorer", "explorador"),
    "file explorer": ("cabinetwclass", "explorador de archivos", "file explorer"),
}


def _expand_close_terms(raw_query: str) -> list[str]:
    q = (raw_query or "").strip().lower()
    terms: list[str] = [q] if q else []
    for k, vals in _CLOSE_APP_ALIASES.items():
        if q == k or k in q:
            for v in vals:
                if v not in terms:
                    terms.append(v)
    return terms


def _term_matches(term: str, text: str) -> bool:
    tl = term.strip().lower()
    tx = text.strip().lower()
    if not tl or not tx:
        return False
    if tl.endswith(".exe"):
        return tx == tl or tl in tx
    if len(tl) <= 4:
        return re.search(rf"\b{re.escape(tl)}\b", tx) is not None
    return tl in tx


def close_app(title_or_app: str, force: bool = False) -> ToolResult:
    """Cierra una ventana o aplicación abierta (soporta alias en español, ventanas en bandeja y UWP)."""
    q = title_or_app.strip().lower()
    if not q:
        return ToolResult(ok=False, output="Especifica el nombre de la aplicación a cerrar.")

    terms = _expand_close_terms(q)
    protected = {
        "explorer.exe", "svchost.exe", "csrss.exe", "wininit.exe", "dwm.exe",
        "ollama.exe", "pythonw.exe", "python.exe", "asistenteialocal-ui.exe",
    }
    closed: list[str] = []
    matched_hwnds: set[int] = set()

    # 1. Caso especial seguro: Explorador de archivos (ventanas CabinetWClass de explorer.exe)
    #    Solo coincide si piden explícitamente el explorador o una carpeta específica
    if any(k in q for k in ("explorador de archivos", "file explorer", "explorador")):
        exp_closed: list[str] = []
        folder_filter = re.sub(r"\b(explorador de archivos|file explorer|explorador|carpeta|de|el|la)\b", "", q).strip()
        for w in _enum_visible_windows():
            try:
                cls_name = win32gui.GetClassName(w["hwnd"])
            except Exception:
                cls_name = ""
            if cls_name in ("CabinetWClass", "ExploreWClass"):
                if folder_filter and _norm_text(folder_filter) not in _norm_text(w["title"]):
                    continue
                try:
                    win32gui.PostMessage(w["hwnd"], win32con.WM_CLOSE, 0, 0)
                    matched_hwnds.add(w["hwnd"])
                    exp_closed.append(w["title"] or "Explorador de archivos")
                except Exception:
                    pass
        if exp_closed:
            deadline = time.monotonic() + 1.6
            still_open: list[int] = list(matched_hwnds)
            while time.monotonic() < deadline and still_open:
                still_open = [h for h in still_open if win32gui.IsWindow(h) and win32gui.IsWindowVisible(h)]
                if still_open:
                    time.sleep(0.2)
            if still_open:
                return ToolResult(
                    ok=False,
                    output=f"Envié cierre al Explorador de archivos, pero {len(still_open)} ventana(s) siguen abiertas.",
                )
            return ToolResult(ok=True, output=f"Cerrado y verificado Explorador de archivos: {', '.join(exp_closed[:5])}.")
        if "explorador" in q or "file explorer" in q:
            return ToolResult(ok=False, output="No hay ventanas abiertas del Explorador de archivos que coincidan.")

    # 2. Cierre limpio por ventana visible (WM_CLOSE) + verificación real
    for w in _enum_visible_windows():
        t_low = w["title"].lower()
        p_low = w["process"].lower()
        if p_low in protected:
            continue
        if any(_term_matches(term, t_low) or _term_matches(term, p_low) for term in terms):
            try:
                win32gui.PostMessage(w["hwnd"], win32con.WM_CLOSE, 0, 0)
                matched_hwnds.add(w["hwnd"])
                closed.append(f"{w['title']} ({w['process']})")
            except Exception:
                pass

    if closed:
        deadline = time.monotonic() + 1.8
        still_hwnds: list[int] = list(matched_hwnds)
        while time.monotonic() < deadline and still_hwnds:
            still_hwnds = [h for h in still_hwnds if win32gui.IsWindow(h) and win32gui.IsWindowVisible(h)]
            if still_hwnds:
                time.sleep(0.25)
        if not still_hwnds and not force:
            return ToolResult(ok=True, output=f"Cerrado y verificado: {', '.join(closed[:5])}.")
        if still_hwnds and not force:
            return ToolResult(
                ok=False,
                output=(
                    f"Se envió cierre a {', '.join(closed[:4])}, pero SIGUE ABIERTO "
                    f"(posible diálogo de guardar cambios o proceso lento). Puedes pedirme cerrarlo con force=True."
                ),
            )

    # 3. Buscar procesos en segundo plano / bandeja del sistema / apps UWP
    procs_closed: list[str] = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if not name or name in protected:
                continue
            if any(_term_matches(term, name) for term in terms):
                proc.terminate()
                procs_closed.append(proc.info.get("name") or name)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    if procs_closed:
        time.sleep(0.45)
        still_alive = []
        for proc in psutil.process_iter(["name"]):
            try:
                nm = (proc.info.get("name") or "").lower()
                if nm and nm not in protected and any(_term_matches(term, nm) for term in terms):
                    still_alive.append(proc.info.get("name") or nm)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        uniq = sorted(set(procs_closed))
        if still_alive:
            return ToolResult(
                ok=False,
                output=f"Se intentó cerrar {', '.join(uniq[:6])}, pero sigue activo: {', '.join(sorted(set(still_alive))[:4])}.",
            )
        return ToolResult(ok=True, output=f"Cerrado y verificado (proceso): {', '.join(uniq[:6])}.")
    if closed:
        return ToolResult(ok=True, output=f"Cerrado y verificado: {', '.join(closed[:5])}.")

    # Dar pistas útiles de qué ventanas sí están abiertas ahora mismo
    open_now = sorted({f"{w['title'][:36]} ({w['process']})" for w in _enum_visible_windows() if w["process"].lower() not in protected})
    hint = f" Ventanas abiertas ahora: {', '.join(open_now[:6])}." if open_now else ""
    return ToolResult(ok=False, output=f"No encontré una ventana o proceso abierto para '{title_or_app}'.{hint}")


def register_windows_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="list_apps",
            description="Lista aplicaciones instaladas en Windows (escritorio y Microsoft Store).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filtro opcional por nombre."}
                },
                "required": [],
            },
            handler=list_apps,
        )
    )
    registry.register(
        ToolSpec(
            name="open_app",
            description="Abre cualquier programa o app instalada en Windows (ej. SolidWorks, Spotify, WhatsApp, Edge, Calculadora, Word, Explorador de archivos).",
            parameters={
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Nombre de la app a abrir."}
                },
                "required": ["app_name"],
            },
            handler=open_app,
        )
    )
    registry.register(
        ToolSpec(
            name="focus_window",
            description="Trae al frente una ventana abierta.",
            parameters={
                "type": "object",
                "properties": {
                    "title_or_app": {"type": "string", "description": "Título o nombre de la ventana."}
                },
                "required": ["title_or_app"],
            },
            handler=focus_window,
        )
    )
    registry.register(
        ToolSpec(
            name="close_app",
            description="Cierra una ventana o aplicación abierta (incluyendo WhatsApp, Spotify, Edge, SolidWorks y ventanas/pestañas del Explorador de archivos o carpetas).",
            parameters={
                "type": "object",
                "properties": {
                    "title_or_app": {"type": "string", "description": "Nombre de la app o ventana a cerrar (ej. 'WhatsApp', 'Explorador de archivos')."},
                    "force": {"type": "boolean", "description": "Forzar cierre si no responde."},
                },
                "required": ["title_or_app"],
            },
            handler=close_app,
        )
    )
