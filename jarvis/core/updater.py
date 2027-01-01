"""Auto-actualizador integrado para Jarvis (detecta cambios en GitHub y actualiza en 1 clic)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import yaml

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

REPO_OWNER = "WarMachine027"
REPO_NAME = "jarvis-agent"
REPO_BRANCH = "main"
GITHUB_COMMITS_API = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits"
GITHUB_ZIP_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{REPO_BRANCH}.zip"
VERSION_STAMP_FILE = PROJECT_ROOT / "data" / ".installed_commit"


@dataclass
class UpdateInfo:
    ok: bool
    has_update: bool = False
    local_sha: str = ""
    local_summary: str = ""
    remote_sha: str = ""
    remote_summary: str = ""
    behind_count: int = 0
    commits: list[dict[str, str]] = field(default_factory=list)
    method: str = "git"  # "git" | "zip"
    error: str = ""


def find_git_executable() -> tuple[Optional[str], Optional[str]]:
    """Localiza git.exe (en PATH, Git for Windows o GitHub Desktop) y su ca-bundle.crt si aplica."""
    found = shutil.which("git")
    if found:
        return found, None

    candidates = [
        Path(r"C:\Program Files\Git\cmd\git.exe"),
        Path(r"C:\Program Files (x86)\Git\cmd\git.exe"),
    ]
    gh_desktop = Path(os.environ.get("LOCALAPPDATA", "")) / "GitHubDesktop"
    if gh_desktop.exists():
        for app_dir in sorted(gh_desktop.glob("app-*"), reverse=True):
            candidates.append(app_dir / "resources" / "app" / "git" / "cmd" / "git.exe")

    for c in candidates:
        if c.exists():
            # Buscar ca-bundle oficial junto a mingw64 (evita errores de schannel en algunos equipos)
            root = c.parent.parent
            for rel in (
                Path("mingw64/etc/ssl/certs/ca-bundle.crt"),
                Path("mingw64/ssl/certs/ca-bundle.crt"),
            ):
                ca = root / rel
                if ca.exists():
                    return str(c), str(ca)
            return str(c), None

    return None, None


def _run_git(args: list[str], timeout: float = 35.0) -> subprocess.CompletedProcess[str]:
    git_exe, ca_bundle = find_git_executable()
    if not git_exe:
        raise FileNotFoundError("No se encontró git.exe en el sistema.")
    cmd = [git_exe]
    if ca_bundle:
        cmd.extend(["-c", "http.sslBackend=openssl", "-c", f"http.sslCAInfo={ca_bundle}"])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=0x08000000,
    )


def _deep_merge_config(base_new: dict[str, Any], user_old: dict[str, Any]) -> dict[str, Any]:
    """Conserva todos los ajustes personales del usuario añadiendo cualquier clave nueva de la actualización."""
    merged = dict(base_new)
    for k, v in user_old.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_config(merged[k], v)
        else:
            merged[k] = v
    return merged


def get_local_version_label() -> str:
    """Devuelve el hash corto actual (ej. '5bd090e') para mostrar en la interfaz."""
    if (PROJECT_ROOT / ".git").exists() and find_git_executable()[0]:
        try:
            r = _run_git(["rev-parse", "--short=7", "HEAD"], timeout=5.0)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except Exception:
            pass
    if VERSION_STAMP_FILE.exists():
        try:
            return VERSION_STAMP_FILE.read_text(encoding="utf-8").strip()[:7]
        except Exception:
            pass
    return "local"


def check_for_updates() -> UpdateInfo:
    """Comprueba en GitHub si existen commits nuevos respecto a la versión local."""
    has_git_repo = (PROJECT_ROOT / ".git").exists() and (find_git_executable()[0] is not None)

    if has_git_repo:
        try:
            fetch = _run_git(["fetch", "origin", REPO_BRANCH], timeout=25.0)
            if fetch.returncode != 0:
                err = (fetch.stderr or fetch.stdout or "Error en git fetch").strip()
                return UpdateInfo(ok=False, error=err)

            loc = _run_git(["log", "-1", "--format=%h|%s (%cr)", "HEAD"], timeout=5.0)
            rem = _run_git(["log", "-1", "--format=%h|%s (%cr)", f"origin/{REPO_BRANCH}"], timeout=5.0)
            cnt = _run_git(["rev-list", "--count", f"HEAD..origin/{REPO_BRANCH}"], timeout=5.0)

            loc_parts = (loc.stdout.strip().split("|", 1) + [""])[:2]
            rem_parts = (rem.stdout.strip().split("|", 1) + [""])[:2]
            behind = int((cnt.stdout or "0").strip() or "0")

            commits: list[dict[str, str]] = []
            if behind > 0:
                clog = _run_git(
                    ["log", f"HEAD..origin/{REPO_BRANCH}", "--format=%h|%ad|%s", "--date=short", "-n", "15"],
                    timeout=6.0,
                )
                for line in (clog.stdout or "").splitlines():
                    parts = line.split("|", 2)
                    if len(parts) == 3:
                        commits.append({"sha": parts[0], "date": parts[1], "message": parts[2]})

            return UpdateInfo(
                ok=True,
                has_update=behind > 0,
                local_sha=loc_parts[0],
                local_summary=loc_parts[1],
                remote_sha=rem_parts[0],
                remote_summary=rem_parts[1],
                behind_count=behind,
                commits=commits,
                method="git",
            )
        except Exception as exc:
            logger.warning("Fallo comprobando actualizaciones por Git (%s); intentando API HTTP...", exc)

    # Respaldo HTTP directo (por si se instaló desde ZIP sin carpeta .git)
    try:
        r = httpx.get(
            GITHUB_COMMITS_API,
            params={"sha": REPO_BRANCH, "per_page": 10},
            headers={"Accept": "application/vnd.github+json", "User-Agent": "JarvisUpdater/1.0"},
            timeout=15.0,
        )
        r.raise_for_status()
        items = r.json()
        if not isinstance(items, list) or not items:
            return UpdateInfo(ok=False, error="Respuesta vacía de GitHub API.")

        latest = items[0]
        rem_sha = str(latest.get("sha", ""))[:7]
        rem_msg = str(latest.get("commit", {}).get("message", "")).splitlines()[0]
        loc_sha = get_local_version_label()

        commits = []
        behind = 0
        for it in items:
            c_sha = str(it.get("sha", ""))[:7]
            if c_sha == loc_sha:
                break
            behind += 1
            c_date = str(it.get("commit", {}).get("author", {}).get("date", ""))[:10]
            c_msg = str(it.get("commit", {}).get("message", "")).splitlines()[0]
            commits.append({"sha": c_sha, "date": c_date, "message": c_msg})

        has_upd = (loc_sha == "local") or (loc_sha != rem_sha and behind > 0)
        return UpdateInfo(
            ok=True,
            has_update=has_upd,
            local_sha=loc_sha,
            local_summary="Instalación local",
            remote_sha=rem_sha,
            remote_summary=rem_msg,
            behind_count=behind if has_upd else 0,
            commits=commits,
            method="zip",
        )
    except Exception as exc:
        return UpdateInfo(ok=False, error=f"No se pudo conectar con GitHub: {exc}")


_PRESERVE_TOP_LEVEL = {
    ".venv", "data", "models", "logs", ".git",
    "config.yaml", "config.yaml.bak", "config.yaml.gpu_bak", ".env",
}
_SYNC_CLEAN_DIRS = ("jarvis", "scripts", "assets")
_OBSOLETE_PATHS = (
    Path("bin") / "WebView2Loader.dll",
    Path("bin") / ".WebView2Loader.dll.etag",
    Path("bin") / "WebView2Loader.dll.old",
    Path("bin") / "WebView2Loader.dll.part",
    Path("ui_tauri"),
)


def _cleanup_obsolete_project_artifacts(new_tree_root: Optional[Path] = None) -> int:
    """Elimina archivos de código/UI/scripts ya inexistentes, cachés .pyc huérfanos, .tmp/.part y carpetas vacías."""
    removed = 0

    # 0. Eliminar artefactos explícitamente obsoletos (ej. WebView2Loader.dll y ui_tauri al migrar a Rust nativo)
    for rel_obs in _OBSOLETE_PATHS:
        obs_path = PROJECT_ROOT / rel_obs
        if obs_path.is_file():
            try:
                obs_path.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
        elif obs_path.is_dir():
            try:
                shutil.rmtree(obs_path, ignore_errors=True)
                removed += 1
            except OSError:
                pass

    # 1. En actualizaciones ZIP: borrar cualquier archivo dentro de jarvis/, scripts/, assets/ que ya no exista en la nueva versión
    if new_tree_root is not None and new_tree_root.exists():
        for rel_dir in _SYNC_CLEAN_DIRS:
            local_dir = PROJECT_ROOT / rel_dir
            remote_dir = new_tree_root / rel_dir
            if not local_dir.exists():
                continue
            valid_rel: set[Path] = set()
            if remote_dir.exists():
                for rp in remote_dir.rglob("*"):
                    if rp.is_file():
                        valid_rel.add(rp.relative_to(new_tree_root))
            for lp in sorted(local_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if lp.is_file():
                    rel = lp.relative_to(PROJECT_ROOT)
                    if rel not in valid_rel:
                        try:
                            lp.unlink(missing_ok=True)
                            removed += 1
                        except OSError:
                            pass

    # 2. Limpiar __pycache__, .pyc y .pyo huérfanos en carpetas de código (evita cargar módulos/ventanas borradas)
    for rel_dir in _SYNC_CLEAN_DIRS:
        base = PROJECT_ROOT / rel_dir
        if not base.exists():
            continue
        for pc in list(base.rglob("__pycache__")):
            if pc.is_dir():
                try:
                    shutil.rmtree(pc, ignore_errors=True)
                    removed += 1
                except OSError:
                    pass
        for ext in ("*.pyc", "*.pyo", "*.tmp", "*.part"):
            for fp in list(base.rglob(ext)):
                if fp.is_file():
                    try:
                        fp.unlink(missing_ok=True)
                        removed += 1
                    except OSError:
                        pass

    # 3. Limpiar directorios vacíos dentro de jarvis/, scripts/, assets/
    for rel_dir in _SYNC_CLEAN_DIRS:
        base = PROJECT_ROOT / rel_dir
        if not base.exists():
            continue
        for dp in sorted(base.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if dp.is_dir():
                try:
                    if not any(dp.iterdir()):
                        dp.rmdir()
                        removed += 1
                except OSError:
                    pass

    return removed


def sync_native_ui_binary(report_cb: Optional[Callable[[str, int], None]] = None, timeout: float = 20.0) -> tuple[bool, str]:
    """Limpia artefactos obsoletos de Tauri/WebView2 y descarga/actualiza el binario único Rust nativo (`native-ui-v1`)."""
    def _rep(msg: str, pct: int) -> None:
        if report_cb is not None:
            try:
                report_cb(msg, pct)
            except Exception:
                pass

    bin_dir = PROJECT_ROOT / "bin"
    # Limpiar DLLs obsoletas de Tauri/WebView2 y carpeta ui_tauri si quedaron de versiones anteriores
    for stale_name in ("WebView2Loader.dll", ".WebView2Loader.dll.etag", "WebView2Loader.dll.old", "WebView2Loader.dll.part"):
        stale_p = bin_dir / stale_name
        if stale_p.exists():
            try:
                stale_p.unlink(missing_ok=True)
            except OSError:
                pass
    old_tauri_dir = PROJECT_ROOT / "ui_tauri"
    if old_tauri_dir.is_dir():
        try:
            shutil.rmtree(old_tauri_dir, ignore_errors=True)
        except OSError:
            pass

    base_native_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/download/native-ui-v1"
    asset_name = "AsistenteIALocal-UI.exe"
    dest = bin_dir / asset_name
    stamp = bin_dir / f".{asset_name}.etag"
    url = f"{base_native_url}/{asset_name}"
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            head = client.head(url)
            if head.status_code != 200:
                return False, f"Release no disponible (HTTP {head.status_code})"
            exp_len = int(head.headers.get("content-length") or 0)
            exp_etag = (head.headers.get("etag") or "").strip('"')
            cur_etag = stamp.read_text(encoding="utf-8").strip() if stamp.exists() else ""
            up_to_date = (
                dest.exists()
                and (exp_len <= 0 or dest.stat().st_size == exp_len)
                and (not exp_etag or cur_etag == exp_etag)
            )
            if not up_to_date:
                _rep(f"Descargando {asset_name} (Rust nativo, 0 Chromium)...", 91)
                bin_dir.mkdir(parents=True, exist_ok=True)
                tmp_f = dest.with_suffix(dest.suffix + ".part")
                with client.stream("GET", url, timeout=max(30.0, timeout)) as resp:
                    resp.raise_for_status()
                    with tmp_f.open("wb") as out:
                        for chunk in resp.iter_bytes(chunk_size=131072):
                            out.write(chunk)
                if dest.exists():
                    old_f = dest.with_suffix(dest.suffix + ".old")
                    old_f.unlink(missing_ok=True)
                    try:
                        dest.rename(old_f)
                    except OSError:
                        pass
                tmp_f.replace(dest)
                # Intentar limpiar el .old inmediatamente si no está bloqueado en memoria
                try:
                    dest.with_suffix(dest.suffix + ".old").unlink(missing_ok=True)
                except OSError:
                    pass
                if exp_etag:
                    stamp.write_text(exp_etag, encoding="utf-8")
            _rep("Interfaz nativa Rust lista ✓", 92)
            return True, "ok"
    except Exception as exc:
        logger.debug("Interfaz nativa Rust aún no disponible o sin red (%s); se conserva fallback Tkinter.", exc)
        return False, str(exc)


def apply_update(progress_cb: Optional[Callable[[str, int], None]] = None) -> tuple[bool, str]:
    """Descarga y aplica la última actualización conservando config.yaml, data/, models/ y .venv/."""
    def _report(msg: str, pct: int) -> None:
        logger.info("[Updater %d%%] %s", pct, msg)
        if progress_cb is not None:
            try:
                progress_cb(msg, pct)
            except Exception:
                pass

    cfg_path = PROJECT_ROOT / "config.yaml"
    bak_path = PROJECT_ROOT / "config.yaml.bak"
    user_cfg_data: dict[str, Any] = {}

    # 1. Respaldar config.yaml del usuario
    _report("Respaldando tu configuración personal (config.yaml)...", 10)
    if cfg_path.exists():
        try:
            shutil.copy2(cfg_path, bak_path)
            user_cfg_data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            logger.warning("No se pudo parsear config.yaml previo: %s", exc)

    has_git_repo = (PROJECT_ROOT / ".git").exists() and (find_git_executable()[0] is not None)

    # 2. Actualizar código desde GitHub
    if has_git_repo:
        _report("Descargando últimos cambios desde GitHub (git pull)...", 35)
        try:
            stash_before = _run_git(["rev-parse", "--verify", "refs/stash"], timeout=5.0).stdout.strip()
            _run_git(["stash", "push", "-m", "jarvis-auto-updater"], timeout=15.0)
            stash_after = _run_git(["rev-parse", "--verify", "refs/stash"], timeout=5.0).stdout.strip()
            created_stash = bool(stash_after) and (stash_after != stash_before)

            pull = _run_git(["pull", "--ff-only", "origin", REPO_BRANCH], timeout=45.0)
            if pull.returncode != 0:
                # Si la historia divergió localmente, alinear limpio con origin/main (config.yaml y data/ están a salvo)
                _run_git(["fetch", "origin", REPO_BRANCH], timeout=30.0)
                reset = _run_git(["reset", "--hard", f"origin/{REPO_BRANCH}"], timeout=15.0)
                if reset.returncode != 0:
                    err = (pull.stderr or reset.stderr or "Fallo git pull").strip()
                    return False, f"Error al actualizar con Git: {err}"
                if created_stash:
                    _run_git(["stash", "drop"], timeout=8.0)
            elif created_stash:
                pop = _run_git(["stash", "pop"], timeout=15.0)
                if pop.returncode != 0:
                    # Si un parche local viejo choca con el código nuevo oficial, priorizar el código nuevo limpio
                    _run_git(["reset", "--hard", f"origin/{REPO_BRANCH}"], timeout=15.0)
                    _run_git(["stash", "drop"], timeout=8.0)
        except Exception as exc:
            return False, f"Error ejecutando Git: {exc}"
    else:
        _report("Descargando paquete actualizado desde GitHub...", 35)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
                tmp_dir = Path(td)
                zip_path = tmp_dir / "update.zip"
                with httpx.stream("GET", GITHUB_ZIP_URL, follow_redirects=True, timeout=60.0) as resp:
                    resp.raise_for_status()
                    with zip_path.open("wb") as out:
                        for chunk in resp.iter_bytes(chunk_size=131072):
                            out.write(chunk)
                _report("Extrayendo archivos nuevos...", 55)
                with zipfile.ZipFile(zip_path, "r") as zf:
                    zf.extractall(tmp_dir / "extracted")
                roots = list((tmp_dir / "extracted").iterdir())
                if not roots:
                    return False, "El archivo ZIP descargado estaba vacío."
                src_root = roots[0]
                preserve = set(_PRESERVE_TOP_LEVEL)
                for item in src_root.iterdir():
                    if item.name in preserve:
                        continue
                    dest = PROJECT_ROOT / item.name
                    if item.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dest)
                # Borrar módulos/ventanas/scripts/assets que ya no existan en la nueva versión
                _cleaned_zip = _cleanup_obsolete_project_artifacts(new_tree_root=src_root)
                if _cleaned_zip:
                    _report(f"Eliminados {_cleaned_zip} archivo(s)/caché(s) obsoleto(s) del código.", 60)
            # Guardar hash instalado
            info = check_for_updates()
            if info.remote_sha:
                VERSION_STAMP_FILE.parent.mkdir(parents=True, exist_ok=True)
                VERSION_STAMP_FILE.write_text(info.remote_sha, encoding="utf-8")
        except Exception as exc:
            return False, f"Error descargando actualización ZIP: {exc}"

    # 3. Restaurar ajustes personales del usuario fusionados con cualquier clave nueva
    _report("Restaurando tus preferencias personales...", 65)
    if user_cfg_data and cfg_path.exists():
        try:
            new_default_cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            merged_cfg = _deep_merge_config(new_default_cfg, user_cfg_data)
            with cfg_path.open("w", encoding="utf-8") as f:
                yaml.safe_dump(merged_cfg, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
        except Exception as exc:
            logger.warning("Error fusionando config.yaml; restaurando respaldo directo: %s", exc)
            if bak_path.exists():
                shutil.copy2(bak_path, cfg_path)

    # 4. Sincronizar dependencias de Python (usando python.exe -m pip para evitar bloqueos de Device Guard)
    _report("Sincronizando dependencias de Python (.venv)...", 78)
    venv_py = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    py_exe = str(venv_py) if venv_py.exists() else sys.executable
    try:
        pip_proc = subprocess.run(
            [py_exe, "-m", "pip", "install", "-r", "requirements.txt", "--quiet"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=240,
            creationflags=0x08000000,
        )
        if pip_proc.returncode != 0:
            logger.warning("Aviso en pip install: %s", pip_proc.stderr)
    except Exception as exc:
        logger.warning("No se pudo ejecutar pip install: %s", exc)

    # 5. Limpiar archivos obsoletos del proyecto (módulos/ventanas/cachés .pyc) y sincronizar voces RVC
    _report("Limpiando módulos/cachés obsoletos y revisando voces RVC...", 84)
    try:
        cleaned_code = _cleanup_obsolete_project_artifacts(new_tree_root=None)
        if cleaned_code:
            _report(f"Liberado espacio: {cleaned_code} caché(s)/archivo(s) obsoleto(s) eliminado(s).", 85)
    except Exception as exc:
        logger.debug("Aviso limpiando cachés obsoletos: %s", exc)
    try:
        import importlib
        import jarvis.voice.tts_installer as _ti

        _ti = importlib.reload(_ti)
        local_manifest = _ti.load_local_rvc_manifest()
        rvc_items = [
            it for it in _ti.VOICE_CATALOG
            if it.engine == "rvc" and it.id.startswith("rvc_actor_") and it.files
        ]
        # Detectar personajes instalados ANTES de purgar pesos legacy, para que si se borra un .pth viejo
        # se descargue automáticamente el nuevo modelo v2 en lugar de dejar la carpeta vacía.
        had_installed_ids: set[str] = set()
        for it in rvc_items:
            char_dir = (PROJECT_ROOT / it.files[0][1]).parent
            if char_dir.exists() and any(f.is_file() and f.suffix.lower() in (".pth", ".index", ".onnx") for f in char_dir.iterdir()):
                had_installed_ids.add(it.id)

        removed = _ti.prune_obsolete_rvc_files()
        if removed:
            _report(f"Liberado espacio: {len(removed)} archivo(s) obsoleto(s) eliminado(s).", 85)

        to_update = []
        for it in rvc_items:
            if it.id not in had_installed_ids:
                continue
            needs_sync = any(
                not _ti.is_rvc_asset_up_to_date(PROJECT_ROOT / rel, local_manifest)
                for _, rel in it.files
            )
            if needs_sync:
                to_update.append(it)

        for idx_it, it in enumerate(to_update, start=1):
            base_pct = 85 + int((idx_it - 1) * 6 / max(1, len(to_update)))
            _report(f"Actualizando voz ({idx_it}/{len(to_update)}): {it.label.split('(')[0].strip()}...", base_pct)
            _ti.install_voice_item(
                it,
                progress_cb=lambda m, p, bp=base_pct: _report(m, min(91, bp + int((p or 0) * 0.05))),
            )
    except Exception as exc:
        logger.warning("No se pudo sincronizar automáticamente las voces RVC: %s", exc)

    # 5c. Limpiar artefactos obsoletos de Tauri/WebView2. NO descargar ni activar la UI Rust experimental automáticamente
    #     hasta alcanzar paridad visual 1:1 completa con Tkinter (que ya usa solo ~129 MB WS / ~77 MB Priv con OPENBLAS=1).
    _report("Limpiando restos obsoletos de WebView2/Tauri...", 90)
    try:
        bin_dir = PROJECT_ROOT / "bin"
        for stale_name in ("WebView2Loader.dll", ".WebView2Loader.dll.etag", "WebView2Loader.dll.old", "WebView2Loader.dll.part"):
            stale_p = bin_dir / stale_name
            if stale_p.exists():
                stale_p.unlink(missing_ok=True)
        old_tauri_dir = PROJECT_ROOT / "ui_tauri"
        if old_tauri_dir.is_dir():
            shutil.rmtree(old_tauri_dir, ignore_errors=True)
        # Si el usuario eligió explícitamente Rust nativo (`ui.engine: native`), mantener su binario actualizado
        cur_engine = str(((user_cfg_data.get("ui") or {}).get("engine")) or "tkinter").strip().lower()
        if cur_engine == "native":
            sync_native_ui_binary(report_cb=_report)
    except OSError:
        pass

    # 6. Borrar shortcut viejo y recrear únicamente el nuevo en el Escritorio
    _report("Actualizando acceso directo en el Escritorio...", 93)
    shortcuts_script = PROJECT_ROOT / "scripts" / "setup_shortcuts.py"
    if shortcuts_script.exists():
        try:
            _sc_env = os.environ.copy()
            _sc_env["JARVIS_NATIVE_UI_SYNCED"] = "1"
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            subprocess.run(
                [py_exe, str(shortcuts_script)],
                cwd=str(PROJECT_ROOT),
                env=_sc_env,
                capture_output=True,
                text=True,
                timeout=25,
                **hidden_subprocess_kwargs(),
            )
        except Exception as exc:
            logger.warning("No se pudo refrescar acceso directo: %s", exc)

    new_sha = get_local_version_label()
    _report(f"¡Actualización completada ({new_sha})!", 100)
    return True, new_sha


def restart_updated_application(wait_pid: Optional[int] = None) -> None:
    """Detiene procesos antiguos en segundo plano y relanza Jarvis Studio + Voz 24/7."""
    from jarvis.core.win_hidden import hidden_subprocess_kwargs

    my_pid = int(wait_pid or os.getpid())
    ps_kill = (
        f"Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.ProcessId -ne {my_pid} -and $_.CommandLine -match 'run_jarvis\\.py' }} | "
        f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_kill],
            capture_output=True,
            timeout=8,
            **hidden_subprocess_kwargs(),
        )
    except Exception:
        pass

    # Escapar comillas simples para PowerShell (ej. rutas con apóstrofes)
    vbs_chat = PROJECT_ROOT / "start_jarvis_chat.vbs"
    ps_root = str(PROJECT_ROOT).replace("'", "''")
    if vbs_chat.exists():
        ps_vbs = str(vbs_chat).replace("'", "''")
        launch_cmd = f"Start-Process -FilePath 'wscript.exe' -ArgumentList '\"{ps_vbs}\"' -WorkingDirectory '{ps_root}'"
    else:
        py_exe = sys.executable.replace("python.exe", "pythonw.exe")
        if not Path(py_exe).exists():
            py_exe = sys.executable
        ps_py = str(py_exe).replace("'", "''")
        ps_script = str(PROJECT_ROOT / "run_jarvis.py").replace("'", "''")
        launch_cmd = f"Start-Process -FilePath '{ps_py}' -ArgumentList '\"{ps_script}\" --chat' -WorkingDirectory '{ps_root}'"

    ps_relaunch = (
        f"Wait-Process -Id {my_pid} -Timeout 25 -ErrorAction SilentlyContinue; "
        f"Start-Sleep -Milliseconds 350; "
        f"{launch_cmd}"
    )
    subprocess.Popen(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_relaunch],
        cwd=str(PROJECT_ROOT),
        **hidden_subprocess_kwargs(),
    )
