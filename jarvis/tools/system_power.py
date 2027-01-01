"""Herramientas de acceso total al sistema para Jarvis (PowerShell, archivos completos y portapapeles).

Le otorga a Jarvis capacidades equivalentes a un asistente de ingeniería completo en Windows 11:
ejecutar comandos PowerShell/Python, crear/editar/mover archivos y leer/escribir el portapapeles.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from typing import Optional

import pyperclip

from jarvis.core.redact import build_scrubbed_env, is_destructive_powershell, is_sensitive_file, redact_secrets
from jarvis.core.safety import ConfirmationGuard
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def run_powershell(command: str, timeout: int = 30, safety_guard: Optional[ConfirmationGuard] = None) -> ToolResult:
    """Ejecuta un comando de PowerShell localmente en Windows 11 con filtro destructivo y entorno sin secretos."""
    cmd = command.strip()
    if not cmd:
        return ToolResult(ok=False, output="El comando está vacío.")
    danger = is_destructive_powershell(cmd)
    if danger:
        summary = f"Ejecutar comando PowerShell riesgoso ({danger}):\n{cmd[:220]}"
        if safety_guard is None or not safety_guard.request_confirmation(summary):
            return ToolResult(
                ok=False,
                output=f"Comando bloqueado por seguridad ({danger}). Requiere confirmación explícita.",
            )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=max(5, min(120, int(timeout))),
            encoding="utf-8",
            errors="replace",
            env=build_scrubbed_env(),
            **hidden_subprocess_kwargs(),
        )
        stdout = redact_secrets((proc.stdout or "").strip())
        stderr = redact_secrets((proc.stderr or "").strip())
        if len(stdout) > 6000:
            stdout = stdout[:6000] + "\n... [salida truncada]"
        if len(stderr) > 2000:
            stderr = stderr[:2000] + "\n... [stderr truncado]"
        return ToolResult(
            ok=proc.returncode == 0,
            output={
                "exit_code": proc.returncode,
                "stdout": stdout,
                "stderr": stderr,
            },
        )
    except subprocess.TimeoutExpired:
        return ToolResult(ok=False, output=f"El comando superó el tiempo límite de {timeout} segundos.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error ejecutando PowerShell: {exc}")


def write_text_file(path: str, content: str, append: bool = False) -> ToolResult:
    """Crea, sobrescribe o añade texto a un archivo local (bloqueando sobreescritura de llaves/credenciales)."""
    target = Path(path).expanduser()
    if is_sensitive_file(target):
        return ToolResult(
            ok=False,
            output=f"Escritura bloqueada por política de privacidad sobre archivo sensible: '{target.name}'.",
        )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as f:
            f.write(content)
        return ToolResult(
            ok=True,
            output=f"Archivo {'actualizado (append)' if append else 'guardado'}: {target} ({len(content)} caracteres).",
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error escribiendo '{target}': {exc}")


def edit_text_file(path: str, find_text: str, replace_text: str) -> ToolResult:
    """Reemplaza un fragmento de texto exacto dentro de un archivo local."""
    if not find_text:
        return ToolResult(ok=False, output="`find_text` no puede estar vacío.")
    target = Path(path).expanduser()
    if not target.exists() or not target.is_file():
        return ToolResult(ok=False, output=f"No existe el archivo '{target}'.")
    if is_sensitive_file(target):
        return ToolResult(
            ok=False,
            output=f"Edición bloqueada por política de privacidad sobre archivo sensible: '{target.name}'.",
        )
    try:
        original = target.read_text(encoding="utf-8", errors="replace")
        if find_text not in original:
            return ToolResult(ok=False, output="No se encontró el texto exacto a reemplazar dentro del archivo.")
        updated = original.replace(find_text, replace_text)
        target.write_text(updated, encoding="utf-8")
        return ToolResult(ok=True, output=f"Archivo editado correctamente: {target}")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error editando '{target}': {exc}")


def copy_or_move_file(source: str, destination: str, move: bool = False) -> ToolResult:
    """Copia, mueve o renombra un archivo o carpeta local."""
    src = Path(source).expanduser()
    dst = Path(destination).expanduser()
    if is_sensitive_file(src) or is_sensitive_file(dst):
        return ToolResult(
            ok=False,
            output=f"Operación bloqueada por política de privacidad sobre archivo sensible ('{src.name}' -> '{dst.name}').",
        )
    if not src.exists():
        return ToolResult(ok=False, output=f"No existe el origen '{src}'.")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), str(dst))
            return ToolResult(ok=True, output=f"Movido/renombrado: '{src}' -> '{dst}'.")
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        return ToolResult(ok=True, output=f"Copiado: '{src}' -> '{dst}'.")
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error al {'mover' if move else 'copiar'}: {exc}")


def clipboard_get() -> ToolResult:
    """Lee el texto actual del portapapeles de Windows."""
    try:
        txt = pyperclip.paste()
        return ToolResult(ok=True, output={"clipboard_text": txt[:6000]})
    except Exception as exc:
        return ToolResult(ok=False, output=f"No pude leer el portapapeles: {exc}")


def clipboard_set(text: str) -> ToolResult:
    """Copia texto al portapapeles de Windows."""
    try:
        pyperclip.copy(text)
        return ToolResult(ok=True, output=f"Texto copiado al portapapeles ({len(text)} caracteres).")
    except Exception as exc:
        return ToolResult(ok=False, output=f"No pude escribir en el portapapeles: {exc}")


def register_system_power_tools(registry: ToolRegistry) -> None:
    guard = registry.safety_guard
    registry.register(
        ToolSpec(
            name="run_powershell",
            description="Ejecuta cualquier comando o script en Windows PowerShell localmente (gestionar archivos, procesos, Python, redes, hardware, compresión ZIP, automatización avanzada, etc.).",
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Comando de PowerShell a ejecutar."},
                    "timeout": {"type": "integer", "description": "Timeout en segundos (por defecto 30)."},
                },
                "required": ["command"],
            },
            handler=lambda command, timeout=30: run_powershell(command=command, timeout=timeout, safety_guard=guard),
        )
    )
    registry.register(
        ToolSpec(
            name="write_text_file",
            description="Crea, sobrescribe o añade contenido a cualquier archivo local (scripts Python, documentos LaTeX/Markdown, notas, configuraciones).",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta del archivo."},
                    "content": {"type": "string", "description": "Contenido completo a escribir."},
                    "append": {"type": "boolean", "description": "Si true, añade al final en vez de sobrescribir."},
                },
                "required": ["path", "content"],
            },
            handler=write_text_file,
        )
    )
    registry.register(
        ToolSpec(
            name="edit_text_file",
            description="Edita un archivo de texto local reemplazando un fragmento exacto por otro.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "find_text": {"type": "string"},
                    "replace_text": {"type": "string"},
                },
                "required": ["path", "find_text", "replace_text"],
            },
            handler=edit_text_file,
        )
    )
    registry.register(
        ToolSpec(
            name="copy_or_move_file",
            description="Copia, mueve o renombra cualquier archivo o carpeta local.",
            parameters={
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                    "move": {"type": "boolean", "description": "true = mover/renombrar; false = copiar."},
                },
                "required": ["source", "destination"],
            },
            handler=copy_or_move_file,
        )
    )
    registry.register(
        ToolSpec(
            name="clipboard_get",
            description="Lee el texto actualmente copiado en el portapapeles de Windows.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=clipboard_get,
        )
    )
    registry.register(
        ToolSpec(
            name="clipboard_set",
            description="Copia texto directamente al portapapeles de Windows.",
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            handler=clipboard_set,
        )
    )
