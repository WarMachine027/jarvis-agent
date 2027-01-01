"""Herramientas avanzadas inspiradas en Stanford OpenJarvis y OpenUltron (100% locales).

Incluye:
1. `run_python_sandbox`: Intérprete Python científico/datos aislado con timeout (NumPy, SciPy, estadísticas, CSV/Excel) respetando permisos y bloqueo de archivos sensibles (`.env`, `*.key`).
2. `apply_code_patch`: Parcheo exacto de bloques de código (`old_text` -> `new_text`) con validación de unicidad y verificación opcional de sintaxis Python (`py_compile`).
3. `universal_media_control`: Control universal multimedia de Windows 11 (Play/Pause, Siguiente, Anterior, Stop y consulta WinRT GSMTC de qué canción/video está sonando en YouTube Music, Spotify, Edge o VLC).
"""

from __future__ import annotations

import ast
import ctypes
import json
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from jarvis.core.redact import build_scrubbed_env, is_sensitive_file, redact_secrets
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

_BLOCKED_CODE_PATTERNS = (
    ".env",
    "id_rsa",
    "id_ed25519",
    "phone_pair.key",
    "login data",
    "cookies.sqlite",
    "os.remove(",
    "shutil.rmtree(",
)
_BLOCKED_IMPORTS = {
    "ctypes",
    "winreg",
    "subprocess",
    "socket",
    "http",
    "urllib",
    "ftplib",
    "paramiko",
}
_BLOCKED_CALLS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "remove"),
    ("os", "unlink"),
    ("shutil", "rmtree"),
}


def _check_sandbox_ast(tree: ast.AST) -> Optional[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod in _BLOCKED_IMPORTS:
                    return f"Import bloqueado en sandbox: '{alias.name}'."
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".", 1)[0]
            if root_mod in _BLOCKED_IMPORTS:
                return f"Import bloqueado en sandbox: '{node.module}'."
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
                if (fn.value.id, fn.attr) in _BLOCKED_CALLS:
                    return f"Llamada bloqueada en sandbox: '{fn.value.id}.{fn.attr}()'."
    return None


def run_python_sandbox(code: str, timeout_sec: int = 15) -> ToolResult:
    """Ejecuta un script corto de Python local (cálculo científico, análisis de datos, álgebra, gráficas) con timeout."""
    script = (code or "").strip()
    if not script:
        return ToolResult(ok=False, output="Código Python vacío.")
    low = script.lower()
    for pat in _BLOCKED_CODE_PATTERNS:
        if pat in low:
            return ToolResult(
                ok=False,
                output=f"Bloqueado por política de seguridad local: patrón restringido '{pat}' en sandbox.",
            )
    try:
        tree = ast.parse(script)
    except SyntaxError as exc:
        return ToolResult(ok=False, output=f"Error de sintaxis en Python (línea {exc.lineno}): {exc.msg}")
    ast_err = _check_sandbox_ast(tree)
    if ast_err:
        return ToolResult(ok=False, output=f"Bloqueado por política de seguridad local: {ast_err}")

    timeout = max(2, min(45, int(timeout_sec or 15)))
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as tf:
        tf.write(script)
        tmp_path = Path(tf.name)
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            env=build_scrubbed_env(),
            **hidden_subprocess_kwargs(),
        )
        stdout = redact_secrets((proc.stdout or "").strip())[:6000]
        stderr = redact_secrets((proc.stderr or "").strip())[:3000]
        if proc.returncode != 0:
            return ToolResult(
                ok=False,
                output={"returncode": proc.returncode, "stdout": stdout, "stderr": stderr or "Fallo de ejecución."},
            )
        return ToolResult(
            ok=True,
            output={"stdout": stdout or "(Ejecutado sin salida impresa; usa print(...) para ver valores)", "stderr": stderr},
        )
    except subprocess.TimeoutExpired:
        return ToolResult(ok=False, output=f"Tiempo agotado tras {timeout} s ejecutando script Python.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error ejecutando Python local: {exc}")
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass


def apply_code_patch(
    file_path: str,
    old_text: str,
    new_text: str,
    replace_all: bool = False,
) -> ToolResult:
    """Aplica un parche exacto (`old_text` -> `new_text`) en un archivo de código/texto verificando sintaxis si es `.py`."""
    raw = (file_path or "").strip()
    if not raw:
        return ToolResult(ok=False, output="Indica `file_path`.")
    sens = is_sensitive_file(raw)
    if sens:
        return ToolResult(ok=False, output=f"Bloqueado por privacidad: archivo protegido ({sens}).")

    target = Path(raw).expanduser().resolve()
    if not target.exists() or not target.is_file():
        return ToolResult(ok=False, output=f"No existe el archivo: {target}")
    if not old_text:
        return ToolResult(ok=False, output="`old_text` no puede estar vacío.")

    with open(target, "r", encoding="utf-8", errors="replace", newline="") as fh:
        content = fh.read()
    # Normalizar saltos CRLF/LF si hace falta
    use_crlf = "\r\n" in content and "\r\n" not in old_text
    needle = old_text.replace("\n", "\r\n") if use_crlf else old_text
    repl = new_text.replace("\n", "\r\n") if use_crlf else new_text

    count = content.count(needle)
    if count == 0:
        return ToolResult(ok=False, output="No se encontró `old_text` exacto en el archivo. Léelo primero con `read_text_file`.")
    if count > 1 and not replace_all:
        return ToolResult(
            ok=False,
            output=f"`old_text` aparece {count} veces. Incluye más líneas de contexto o activa `replace_all=True`.",
        )

    updated = content.replace(needle, repl) if replace_all else content.replace(needle, repl, 1)
    if target.suffix.lower() == ".py":
        try:
            ast.parse(updated)
        except SyntaxError as exc:
            return ToolResult(
                ok=False,
                output=f"Parche rechazado para evitar romper el archivo Python (SyntaxError línea {exc.lineno}: {exc.msg}).",
            )

    with open(target, "w", encoding="utf-8", newline="") as fh:
        fh.write(updated)
    return ToolResult(
        ok=True,
        output={
            "file": str(target),
            "replacements": count if replace_all else 1,
            "syntax_verified": target.suffix.lower() == ".py",
        },
    )


def _query_windows_now_playing() -> dict[str, str]:
    """Consulta la sesión multimedia global de Windows 11 (GSMTC) para saber canción, artista y app activa."""
    ps = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $type) {
    $netTask = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    $netTask.Wait(3000) | Out-Null
    return $netTask.Result
}
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$sess = $mgr.GetCurrentSession()
if ($null -eq $sess) {
    Write-Output '{}'
    exit 0
}
$props = Await ($sess.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
$pb = $sess.GetPlaybackInfo()
$out = @{
    title = [string]$props.Title
    artist = [string]$props.Artist
    album = [string]$props.AlbumTitle
    source_app = [string]$sess.SourceAppUserModelId
    status = [string]$pb.PlaybackStatus
}
$out | ConvertTo-Json -Compress
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="replace",
            **hidden_subprocess_kwargs(),
        )
        raw = (proc.stdout or "").strip()
        if raw.startswith("{"):
            return json.loads(raw)
    except Exception as exc:
        logger.debug("GSMTC now_playing no disponible: %s", exc)
    return {}


def universal_media_control(action: str = "now_playing") -> ToolResult:
    """Controla cualquier reproductor multimedia en Windows 11 (YouTube Music, Spotify, Edge, VLC) o lee qué suena."""
    act = (action or "now_playing").strip().lower()
    vk_map = {
        "play_pause": 0xB3,
        "pause": 0xB3,
        "play": 0xB3,
        "next": 0xB0,
        "siguiente": 0xB0,
        "previous": 0xB1,
        "prev": 0xB1,
        "anterior": 0xB1,
        "stop": 0xB2,
    }
    if act in vk_map:
        vk = vk_map[act]
        user32 = ctypes.windll.user32
        # KEYEVENTF_EXTENDEDKEY = 0x0001 | KEYEVENTF_KEYUP = 0x0002 (instantáneo sin lanzar PowerShell WinRT)
        user32.keybd_event(vk, 0, 1, 0)
        user32.keybd_event(vk, 0, 3, 0)
        return ToolResult(ok=True, output={"action": act, "dispatched": True})

    if act in ("now_playing", "status", "info", "que_suena"):
        info = _query_windows_now_playing()
        if not info or not info.get("title"):
            return ToolResult(ok=True, output="No hay ninguna sesión multimedia activa reportada por Windows en este momento.")
        return ToolResult(ok=True, output=info)

    return ToolResult(
        ok=False,
        output=f"Acción '{action}' no válida. Usa: now_playing, play_pause, next, previous o stop.",
    )


def register_openjarvis_dev_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="run_python_sandbox",
            description=(
                "Ejecuta código Python local aislado (NumPy, SciPy, álgebra, análisis de datos CSV/JSON, ecuaciones de ingeniería) "
                "y devuelve la salida impresa con print()."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Código Python completo con print(...) del resultado."},
                    "timeout_sec": {"type": "integer", "description": "Tiempo máximo en segundos (por defecto 15)."},
                },
                "required": ["code"],
            },
            handler=run_python_sandbox,
        )
    )
    registry.register(
        ToolSpec(
            name="apply_code_patch",
            description=(
                "Aplica un parche exacto de búsqueda y reemplazo (`old_text` -> `new_text`) sobre un archivo local, "
                "validando automáticamente la sintaxis si es `.py`."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Ruta del archivo a modificar."},
                    "old_text": {"type": "string", "description": "Bloque exacto existente que se reemplazará."},
                    "new_text": {"type": "string", "description": "Nuevo bloque de reemplazo."},
                    "replace_all": {"type": "boolean", "description": "Reemplazar todas las coincidencias (false por defecto)."},
                },
                "required": ["file_path", "old_text", "new_text"],
            },
            handler=apply_code_patch,
        )
    )
    registry.register(
        ToolSpec(
            name="universal_media_control",
            description=(
                "Controla CUALQUIER música o video reproduciéndose en Windows 11 (YouTube Music, Spotify, navegador, VLC) "
                "o consulta qué canción/artista está sonando ahora mismo (`now_playing`)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["now_playing", "play_pause", "next", "previous", "stop"],
                        "description": "'now_playing' para ver qué suena, o 'play_pause'/'next'/'previous'/'stop'.",
                    }
                },
                "required": [],
            },
            handler=universal_media_control,
        )
    )
