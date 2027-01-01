"""Herramientas instantáneas de cuidado del PC, volumen/brillo, energía, recordatorios y visión privada por cámara web.

Inspirado en `pc_control.py`, `assistant_tools.py` y `vision_mode.py` de OpenUltron (Apache 2.0),
con una diferencia crítica de privacidad:
- `webcam_look` captura 1 solo fotograma local, lo borra de inmediato y lo analiza 100% en tu PC
  con tu modelo de visión local en Ollama (JAMÁS sube fotos de tu cámara a servidores externos).
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import winreg
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import psutil

from jarvis.config import PROJECT_ROOT
from jarvis.core.safety import ConfirmationGuard
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

REMINDERS_FILE = PROJECT_ROOT / "data" / "reminders.json"
_REM_LOCK = threading.RLock()
PROTECTED_PROCESSES = {
    "system", "registry", "smss", "csrss", "wininit", "winlogon", "services",
    "lsass", "svchost", "dwm", "explorer", "audiodg", "python", "pythonw",
    "pythonw3.13", "ollama", "ollama app", "msmpeng",
}


# ---- 1. Volumen, silencio y brillo de pantalla ----

def pc_volume_brightness(action: str, level: Optional[int] = None) -> ToolResult:
    """Controla en <0.2s el volumen del sistema (get/up/down/mute/unmute/set) vía Core Audio o brillo (0-100)."""
    from jarvis.tools._core_audio import adjust_master_volume, get_master_volume, set_master_mute, set_master_volume

    act = (action or "").strip().lower()
    user32 = ctypes.windll.user32
    VK_VOLUME_MUTE = 0xAD
    VK_VOLUME_DOWN = 0xAE
    VK_VOLUME_UP = 0xAF

    def _tap_vk(vk: int, times: int = 1) -> None:
        for _ in range(max(1, times)):
            user32.keybd_event(vk, 0, 1, 0)  # KEYEVENTF_EXTENDEDKEY
            user32.keybd_event(vk, 0, 3, 0)  # KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP
            time.sleep(0.015)

    if act in ("get_volume", "get", "status", "consultar_volumen"):
        pct, muted = get_master_volume()
        if pct is not None:
            return ToolResult(ok=True, output={"volume_percent": pct, "muted": bool(muted)})
        return ToolResult(ok=False, output="No pude consultar el volumen maestro vía Core Audio.")
    if act in ("mute", "silencio", "silenciar"):
        if set_master_mute(True) is not None:
            return ToolResult(ok=True, output="Audio silenciado.")
        _tap_vk(VK_VOLUME_MUTE, 1)
        return ToolResult(ok=True, output="Silencio de audio alternado (respaldo de teclado).")
    if act in ("unmute", "activar_audio", "quitar_silencio"):
        if set_master_mute(False) is not None:
            return ToolResult(ok=True, output="Silencio desactivado.")
        _tap_vk(VK_VOLUME_MUTE, 1)
        return ToolResult(ok=True, output="Silencio de audio alternado (respaldo de teclado).")
    if act in ("volume_up", "up", "subir_volumen"):
        delta = max(2, min(50, int(level or 10)))
        new_pct, _muted = adjust_master_volume(+delta)
        if new_pct is not None:
            return ToolResult(ok=True, output=f"Volumen subido a {new_pct}% (+{delta}%).")
        steps = max(1, min(25, delta // 2))
        _tap_vk(VK_VOLUME_UP, steps)
        return ToolResult(ok=True, output=f"Volumen subido (+{steps * 2}%).")
    if act in ("volume_down", "down", "bajar_volumen"):
        delta = max(2, min(50, int(level or 10)))
        new_pct, _muted = adjust_master_volume(-delta)
        if new_pct is not None:
            return ToolResult(ok=True, output=f"Volumen bajado a {new_pct}% (-{delta}%).")
        steps = max(1, min(25, delta // 2))
        _tap_vk(VK_VOLUME_DOWN, steps)
        return ToolResult(ok=True, output=f"Volumen bajado (-{steps * 2}%).")
    if act in ("set_volume", "volume") and level is not None:
        target = max(0, min(100, int(level)))
        new_pct, _muted = set_master_volume(target)
        if new_pct is not None:
            return ToolResult(ok=True, output=f"Volumen ajustado exactamente al {new_pct}%.")
        _tap_vk(VK_VOLUME_DOWN, 50)
        if target > 0:
            _tap_vk(VK_VOLUME_UP, max(1, round(target / 2)))
        return ToolResult(ok=True, output=f"Volumen ajustado aproximadamente al {target}%.")
    if act in ("set_brightness", "brightness", "brillo") and level is not None:
        val = max(0, min(100, int(level)))
        ps = (
            f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
            f".WmiSetBrightness(1, {val})"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            **hidden_subprocess_kwargs(),
        )
        if proc.returncode == 0:
            return ToolResult(ok=True, output=f"Brillo de pantalla ajustado al {val}%.")
        return ToolResult(
            ok=False,
            output="No se pudo cambiar el brillo por WMI (común en monitores de escritorio externos sin DDC/CI).",
        )
    return ToolResult(
        ok=False,
        output=f"Acción no reconocida: '{action}'. Usa get_volume, mute, unmute, volume_up, volume_down, set_volume o set_brightness.",
    )


# ---- 2. Estado de salud del PC, apps al inicio y limpieza de temporales ----

def pc_system_health() -> ToolResult:
    """Devuelve CPU, RAM, batería, espacio libre en disco y las 8 aplicaciones que más memoria consumen."""
    cpu_pct = psutil.cpu_percent(interval=0.25)
    vm = psutil.virtual_memory()
    du = shutil.disk_usage(PROJECT_ROOT)
    batt = psutil.sensors_battery()

    by_name: dict[str, float] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            nm = (p.info.get("name") or "").strip()
            mem = p.info.get("memory_info")
            if nm and mem:
                by_name[nm] = by_name.get(nm, 0.0) + (mem.rss / (1024**2))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    top_apps = [
        {"app": k, "ram_mb": round(v, 1)}
        for k, v in sorted(by_name.items(), key=lambda x: x[1], reverse=True)[:8]
    ]

    batt_info: Optional[dict[str, Any]] = None
    if batt is not None:
        batt_info = {"percent": round(batt.percent, 0), "plugged": bool(batt.power_plugged)}

    return ToolResult(
        ok=True,
        output={
            "cpu_percent": cpu_pct,
            "ram_used_gb": round(vm.used / (1024**3), 1),
            "ram_total_gb": round(vm.total / (1024**3), 1),
            "ram_percent": vm.percent,
            "disk_free_gb": round(du.free / (1024**3), 1),
            "disk_total_gb": round(du.total / (1024**3), 1),
            "battery": batt_info,
            "top_memory_apps": top_apps,
        },
    )


def pc_startup_apps() -> ToolResult:
    """Lista los programas configurados para iniciarse automáticamente con Windows."""
    apps: list[dict[str, str]] = []
    run_keys = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "Usuario (HKCU)"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "Sistema (HKLM)"),
    ]
    for hive, subkey, scope in run_keys:
        try:
            with winreg.OpenKey(hive, subkey) as k:
                idx = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(k, idx)
                        idx += 1
                        apps.append({"name": name, "command": str(val)[:180], "scope": scope})
                    except OSError:
                        break
        except OSError:
            continue

    startup_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    if startup_dir.exists():
        for p in startup_dir.iterdir():
            if p.name.lower() != "desktop.ini":
                apps.append({"name": p.stem, "command": str(p), "scope": "Carpeta Inicio"})

    return ToolResult(ok=True, output={"count": len(apps), "startup_apps": apps[:40]})


def pc_clean_temp_files(safety_guard: Optional[ConfirmationGuard] = None, min_age_hours: int = 24) -> ToolResult:
    """Calcula y limpia archivos temporales antiguos (>24h) de %TEMP% pidiendo confirmación primero."""
    tmp_dir = Path(tempfile.gettempdir())
    cutoff = time.time() - max(1, int(min_age_hours)) * 3600
    candidates: list[tuple[Path, int]] = []
    total_bytes = 0

    for p in tmp_dir.rglob("*"):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                sz = p.stat().st_size
                candidates.append((p, sz))
                total_bytes += sz
        except OSError:
            continue

    mb = round(total_bytes / (1024**2), 1)
    if not candidates:
        return ToolResult(ok=True, output=f"No hay archivos temporales antiguos (>{min_age_hours} h) por limpiar.")

    if safety_guard is None:
        return ToolResult(ok=False, output="Limpieza temporal bloqueada: no hay guardia de confirmación activa.")
    ok = safety_guard.request_confirmation(
        f"Voy a eliminar {len(candidates)} archivos temporales antiguos ({mb} MB) de tu carpeta Temp. ¿Confirmas que proceda?"
    )
    if not ok:
        return ToolResult(ok=False, output=f"Limpieza temporal cancelada ({mb} MB conservados).")

    deleted = 0
    freed = 0
    for p, sz in candidates:
        try:
            p.unlink()
            deleted += 1
            freed += sz
        except OSError:
            continue
    return ToolResult(
        ok=True,
        output=f"Limpieza completada: {deleted} archivos temporales eliminados ({round(freed / (1024**2), 1)} MB liberados).",
    )


def pc_lock_or_power(action: str, safety_guard: Optional[ConfirmationGuard] = None) -> ToolResult:
    """Bloquea el PC al instante ('lock') o suspende/reinicia/apaga pidiendo confirmación explícita."""
    act = (action or "").strip().lower()
    if act in ("lock", "bloquear"):
        ctypes.windll.user32.LockWorkStation()
        return ToolResult(ok=True, output="Equipo bloqueado.")

    labels = {
        "sleep": ("suspender el equipo", None),
        "suspender": ("suspender el equipo", None),
        "restart": ("reiniciar Windows", ["shutdown", "/r", "/t", "5"]),
        "reiniciar": ("reiniciar Windows", ["shutdown", "/r", "/t", "5"]),
        "shutdown": ("apagar Windows", ["shutdown", "/s", "/t", "5"]),
        "apagar": ("apagar Windows", ["shutdown", "/s", "/t", "5"]),
    }
    if act not in labels:
        return ToolResult(ok=False, output="Acción inválida. Usa: lock, sleep, restart o shutdown.")

    desc, cmd = labels[act]
    if safety_guard is None:
        return ToolResult(ok=False, output=f"Acción '{desc}' bloqueada: no hay guardia de confirmación activa.")
    if not safety_guard.request_confirmation(f"Voy a {desc}. ¿Confirmas que proceda?"):
        return ToolResult(ok=False, output=f"Acción '{desc}' cancelada por el usuario.")

    if cmd is None:
        # API nativa Win32 (evita que rundll32 SetSuspendState hiberne en vez de suspender)
        ok_sleep = bool(ctypes.windll.powrprof.SetSuspendState(0, 0, 0))
        return ToolResult(ok=ok_sleep, output=f"Ejecutando: {desc}." if ok_sleep else "No se pudo suspender el equipo.")

    subprocess.Popen(cmd, **hidden_subprocess_kwargs())
    return ToolResult(ok=True, output=f"Ejecutando: {desc}.")


# ---- 3. Recordatorios y temporizadores locales (data/reminders.json) ----

def _load_reminders() -> list[dict[str, Any]]:
    if not REMINDERS_FILE.exists():
        return []
    try:
        data = json.loads(REMINDERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_reminders(items: list[dict[str, Any]]) -> None:
    REMINDERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = REMINDERS_FILE.with_name(f"{REMINDERS_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(items, ensure_ascii=False, indent=2))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, REMINDERS_FILE)


def set_reminder(text: str, in_minutes: Optional[int] = None, at_time: str = "") -> ToolResult:
    """Crea un recordatorio o temporizador local ('in_minutes=20' o 'at_time=19:30' / 'YYYY-MM-DD HH:MM')."""
    msg = (text or "").strip()
    if not msg:
        return ToolResult(ok=False, output="Indica el texto del recordatorio.")
    now = datetime.now()
    due: Optional[datetime] = None

    if in_minutes is not None and int(in_minutes) > 0:
        due = now + timedelta(minutes=int(in_minutes))
    elif at_time.strip():
        raw = at_time.strip()
        for fmt in ("%Y-%m-%d %H:%M", "%H:%M"):
            try:
                parsed = datetime.strptime(raw, fmt)
                if fmt == "%H:%M":
                    due = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
                    if due <= now:
                        due += timedelta(days=1)
                else:
                    due = parsed
                break
            except ValueError:
                continue

    if due is None:
        return ToolResult(ok=False, output="Indica `in_minutes` (ej. 15) o `at_time` (ej. '18:30' o '2026-12-27 09:00').")

    with _REM_LOCK:
        items = _load_reminders()
        rid = f"rem_{int(time.time() * 1000) % 1000000}"
        entry = {
            "id": rid,
            "text": msg,
            "due_iso": due.isoformat(timespec="seconds"),
            "fired": False,
        }
        items.append(entry)
        _save_reminders(items[-100:])
    return ToolResult(ok=True, output=f"Recordatorio guardado para {due.strftime('%Y-%m-%d %H:%M')}: '{msg}' (id={rid}).")


def list_reminders() -> ToolResult:
    with _REM_LOCK:
        items = [r for r in _load_reminders() if not r.get("fired")]
    return ToolResult(ok=True, output={"count": len(items), "reminders": items})


def cancel_reminder(id_or_text: str) -> ToolResult:
    q = (id_or_text or "").strip().lower()
    if not q:
        return ToolResult(ok=False, output="Indica el ID o texto del recordatorio a cancelar.")
    with _REM_LOCK:
        items = _load_reminders()
        kept = [r for r in items if not (q == str(r.get("id", "")).lower() or q in str(r.get("text", "")).lower())]
        removed = len(items) - len(kept)
        if removed:
            _save_reminders(kept)
            return ToolResult(ok=True, output=f"Cancelados {removed} recordatorio(s).")
    return ToolResult(ok=False, output=f"No encontré ningún recordatorio que coincida con '{id_or_text}'.")


def pop_due_reminders(now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Extrae y marca como disparados los recordatorios vencidos (llamado por BackgroundScheduler)."""
    ts = now or datetime.now()
    with _REM_LOCK:
        items = _load_reminders()
        fired: list[dict[str, Any]] = []
        changed = False
        for r in items:
            if r.get("fired"):
                continue
            try:
                due = datetime.fromisoformat(str(r["due_iso"]))
                if ts >= due:
                    r["fired"] = True
                    fired.append(r)
                    changed = True
            except Exception:
                continue
        if changed:
            _save_reminders([r for r in items if not r.get("fired")][-60:])
        return fired


# ---- 4. Visión privada 100% local por cámara web (sin nube, fotograma efímero) ----

def _capture_webcam_jpeg_bytes() -> tuple[Optional[bytes], str]:
    """Captura un único fotograma de la cámara web local y elimina cualquier archivo temporal de inmediato."""
    # Opción 1: OpenCV si el usuario lo tiene instalado
    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        try:
            if cap.isOpened():
                for _ in range(4):
                    cap.read()  # Estabilizar exposición automática
                ok, frame = cap.read()
                if ok and frame is not None:
                    ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                    if ok_enc:
                        return bytes(buf.tobytes()), ""
        finally:
            cap.release()
    except Exception:
        pass

    # Opción 2: ffmpeg local si está en PATH (DirectShow)
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        tmp_jpg = Path(tempfile.gettempdir()) / f"jarvis_cam_{os.getpid()}_{int(time.time()*1000)}.jpg"
        try:
            dev_list = subprocess.run(
                [ffmpeg_bin, "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                capture_output=True,
                text=True,
                timeout=5,
                **hidden_subprocess_kwargs(),
            )
            stderr_txt = (dev_list.stderr or "") + (dev_list.stdout or "")
            m = re.search(r'"([^"]+)"\s*\(video\)', stderr_txt)
            if m:
                cam_name = m.group(1)
                subprocess.run(
                    [ffmpeg_bin, "-y", "-f", "dshow", "-i", f"video={cam_name}", "-frames:v", "1", str(tmp_jpg)],
                    capture_output=True,
                    timeout=8,
                    **hidden_subprocess_kwargs(),
                )
                if tmp_jpg.exists() and tmp_jpg.stat().st_size > 500:
                    data = tmp_jpg.read_bytes()
                    return data, ""
        except Exception as exc:
            return None, f"Error capturando cámara con ffmpeg: {exc}"
        finally:
            tmp_jpg.unlink(missing_ok=True)

    return None, (
        "No se pudo capturar la cámara web (instala `opencv-python-headless` o `ffmpeg`, "
        "o verifica permisos de cámara en Windows)."
    )


def webcam_look(question: str, analyze_fn: Callable[[bytes, str], str]) -> ToolResult:
    """Captura 1 fotograma efímero de la cámara web y lo analiza con el modelo de visión local."""
    img_bytes, err = _capture_webcam_jpeg_bytes()
    if not img_bytes:
        return ToolResult(ok=False, output=err)
    q = (question or "").strip() or "Describe con precisión qué objeto, texto o escena ves frente a la cámara."
    prompt = (
        f"Estás viendo 1 fotograma privado de la cámara web local del usuario. "
        f"Pregunta del usuario: «{q}». "
        "Responde directamente en español conciso, nombrando marca, modelo, texto legible o detalles útiles."
    )
    try:
        answer = analyze_fn(img_bytes, prompt)
        return ToolResult(ok=True, output={"question": q, "vision_answer": answer, "stored_on_disk": False})
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error analizando imagen de cámara en local: {exc}")


def register_pc_care_tools(
    registry: ToolRegistry,
    safety_guard: ConfirmationGuard,
    webcam_analyzer: Optional[Callable[[bytes, str], str]] = None,
) -> None:
    registry.register(
        ToolSpec(
            name="pc_volume_brightness",
            description="Consulta o controla el volumen de Windows vía Core Audio (get_volume, mute, unmute, volume_up, volume_down, set_volume con level 0-100) o brillo de pantalla (set_brightness con level 0-100).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["get_volume", "mute", "unmute", "volume_up", "volume_down", "set_volume", "set_brightness"],
                    },
                    "level": {"type": "integer", "description": "Nivel 0-100 (para set_volume o set_brightness)."},
                },
                "required": ["action"],
            },
            handler=pc_volume_brightness,
        )
    )
    registry.register(
        ToolSpec(
            name="pc_system_health",
            description="Consulta uso actual de CPU, RAM, batería, espacio libre en disco y las aplicaciones que más memoria consumen.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=pc_system_health,
        )
    )
    registry.register(
        ToolSpec(
            name="pc_startup_apps",
            description="Lista las aplicaciones configuradas para arrancar con Windows.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=pc_startup_apps,
        )
    )
    registry.register(
        ToolSpec(
            name="pc_clean_temp_files",
            description="Libera espacio limpiando archivos temporales antiguos (>24h) de %TEMP% (pide confirmación al usuario).",
            parameters={
                "type": "object",
                "properties": {"min_age_hours": {"type": "integer", "description": "Antigüedad mínima en horas (por defecto 24)."}},
                "required": [],
            },
            handler=lambda min_age_hours=24: pc_clean_temp_files(safety_guard=safety_guard, min_age_hours=min_age_hours),
        )
    )
    registry.register(
        ToolSpec(
            name="pc_lock_or_power",
            description="Bloquea el PC de inmediato ('lock') o suspende/reinicia/apaga ('sleep', 'restart', 'shutdown', pidiendo confirmación).",
            parameters={
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["lock", "sleep", "restart", "shutdown"]}},
                "required": ["action"],
            },
            handler=lambda action: pc_lock_or_power(action=action, safety_guard=safety_guard),
        )
    )
    registry.register(
        ToolSpec(
            name="set_reminder",
            description="Crea un recordatorio o alarma hablada local (`in_minutes` para cuenta regresiva o `at_time` 'HH:MM' / 'YYYY-MM-DD HH:MM').",
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Qué recordar al usuario."},
                    "in_minutes": {"type": "integer", "description": "Minutos a partir de ahora (ej. 20)."},
                    "at_time": {"type": "string", "description": "Hora exacta 'HH:MM' o 'YYYY-MM-DD HH:MM'."},
                },
                "required": ["text"],
            },
            handler=set_reminder,
        )
    )
    registry.register(
        ToolSpec(
            name="list_reminders",
            description="Lista los recordatorios y alarmas pendientes.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=list_reminders,
        )
    )
    registry.register(
        ToolSpec(
            name="cancel_reminder",
            description="Cancela un recordatorio pendiente por ID o texto.",
            parameters={
                "type": "object",
                "properties": {"id_or_text": {"type": "string"}},
                "required": ["id_or_text"],
            },
            handler=cancel_reminder,
        )
    )
    if webcam_analyzer is not None:
        registry.register(
            ToolSpec(
                name="webcam_look",
                description="Mira a través de la cámara web del PC (1 fotograma local privado que no se guarda ni sube a la nube) y responde qué objeto, texto o escena muestra el usuario.",
                parameters={
                    "type": "object",
                    "properties": {"question": {"type": "string", "description": "Qué observar o leer en la cámara."}},
                    "required": [],
                },
                handler=lambda question="": webcam_look(question=question, analyze_fn=webcam_analyzer),
            )
        )
