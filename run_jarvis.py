"""Punto de entrada principal de Jarvis (Asistente Local 24/7)."""

from __future__ import annotations

import argparse
import atexit
import ctypes
from ctypes import wintypes
import hashlib
import os
import subprocess
import sys
import traceback
from pathlib import Path

# Evitar que OpenBLAS/MKL reserven ~950 MB de memoria privada en pools de hilos (16 hilos por defecto en Ryzen/i5).
# Whisper/RVC/PyTorch controlan su propio paralelismo independientemente de OpenBLAS.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

# Conciencia DPI Per-Monitor v2 antes de crear cualquier ventana Tkinter/Win32
if sys.platform == "win32":
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

# Fijar AppUserModelID propio ANTES de inicializar cualquier UI/COM para que Windows 11
# muestre el ícono mandala en la barra de tareas y nunca el ícono genérico de Python.
try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Jarvis.Agent.Studio.1")
except Exception:
    pass

# En pythonw.exe (sin consola), sys.stdout y sys.stderr son None; redirigir a devnull
# evita que librerías como phonemizer/onnxruntime fallen al escribir logs.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from jarvis.app import JarvisApplication
from jarvis.config import PROJECT_ROOT, load_config
from jarvis.voice.audio import list_audio_devices

_MUTEX_HANDLES: list[int] = []
_KERNEL32 = None
if sys.platform == "win32":
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _KERNEL32.CreateMutexW.restype = wintypes.HANDLE
    _KERNEL32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _KERNEL32.OpenMutexW.restype = wintypes.HANDLE
    _KERNEL32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    _KERNEL32.ReleaseMutex.restype = wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    _KERNEL32.CloseHandle.restype = wintypes.BOOL


def release_instance_mutexes() -> None:
    """Libera y cierra todos los mutex de instancia única (evita bloqueos en reinicios)."""
    if _KERNEL32 is None:
        return
    while _MUTEX_HANDLES:
        h = _MUTEX_HANDLES.pop()
        try:
            _KERNEL32.ReleaseMutex(h)
        except Exception:
            pass
        try:
            _KERNEL32.CloseHandle(h)
        except Exception:
            pass


atexit.register(release_instance_mutexes)


def _acquire_single_instance_mutex(name: str = "Local\\JarvisLocalAssistantSingleton") -> bool:
    """Evita abrir múltiples instancias simultáneas de Jarvis en segundo plano."""
    if _KERNEL32 is None:
        return True
    ERROR_ALREADY_EXISTS = 183
    handle = _KERNEL32.CreateMutexW(None, False, name)
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _KERNEL32.CloseHandle(handle)
        return False
    _MUTEX_HANDLES.append(int(handle))
    return True


def _is_mutex_held(name: str) -> bool:
    """Comprueba si otro proceso ya mantiene el mutex indicado (sin bloquear)."""
    if _KERNEL32 is None:
        return False
    SYNCHRONIZE = 0x00100000
    h = _KERNEL32.OpenMutexW(SYNCHRONIZE, False, name)
    if h:
        _KERNEL32.CloseHandle(h)
        return True
    return False


def _instance_mutex_suffix(config_arg: str | None) -> str:
    """Genera un sufijo único por archivo config.yaml para permitir múltiples instancias independientes en el mismo PC."""
    if not config_arg:
        return ""
    resolved = str(Path(config_arg).expanduser().resolve()).lower()
    default_cfg = str((PROJECT_ROOT / "config.yaml").resolve()).lower()
    if resolved == default_cfg:
        return ""
    return "_" + hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:10]


def _ensure_background_voice_running(config_arg: str | None = None) -> None:
    """Garantiza que el servicio de voz 24/7 con bandeja del sistema esté activo en segundo plano."""
    sfx = _instance_mutex_suffix(config_arg)
    if _is_mutex_held(f"Local\\JarvisLocalAssistantSingleton{sfx}"):
        return
    try:
        pyw = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
        exe = str(pyw) if pyw.exists() else sys.executable
        cmd = [exe, str(PROJECT_ROOT / "run_jarvis.py")]
        if config_arg:
            cmd.extend(["--config", config_arg])
        subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), creationflags=0x08000000)
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Jarvis - Asistente personal 24/7 100% local para Windows 11")
    parser.add_argument("--config", type=str, default=None, help="Ruta a config.yaml alternativo")
    parser.add_argument("--cli", action="store_true", help="Ejecutar en modo texto interactivo en consola")
    parser.add_argument("--chat", action="store_true", help="Abrir ventana de chat por texto y panel de control")
    parser.add_argument(
        "--ui",
        type=str,
        choices=("auto", "tkinter", "native", "tauri"),
        default="auto",
        help="Interfaz gráfica del panel de control: auto (Tkinter optimizado completo, 100%% paridad), o native (Rust egui experimental)",
    )
    parser.add_argument("--no-tray", action="store_true", help="Ejecutar modo voz en consola sin ícono de bandeja")
    parser.add_argument(
        "--setup-browser",
        action="store_true",
        help="Abrir Microsoft Edge con el perfil persistente de Jarvis para iniciar sesión en webmail y tiendas",
    )
    parser.add_argument("--list-mics", action="store_true", help="Listar micrófonos y salidas de audio disponibles")
    parser.add_argument("--doctor", action="store_true", help="Ejecutar diagnóstico completo del sistema y hardware")
    parser.add_argument("--serve", action="store_true", help="Iniciar servidor HTTP local OpenAI-compatible en 127.0.0.1")
    parser.add_argument("--port", type=int, default=None, help="Puerto opcional para --serve (predeterminado 8765)")
    args = parser.parse_args()

    if args.list_mics:
        devs = list_audio_devices()
        print("\n=== MICRÓFONOS (input_device) ===")
        for d in devs["inputs"]:
            mark = " [PREDETERMINADO]" if d.get("is_default") else ""
            print(f"  [{d['index']}] {d['name']} ({int(d['default_samplerate'])} Hz){mark}")
        print("\n=== ALTAVOCES / AUDÍFONOS (output_device) ===")
        for d in devs["outputs"]:
            mark = " [PREDETERMINADO]" if d.get("is_default") else ""
            print(f"  [{d['index']}] {d['name']} ({int(d['default_samplerate'])} Hz){mark}")
        return 0

    config = load_config(args.config)
    if args.doctor:
        from jarvis.core.doctor import run_doctor

        print(run_doctor(config).format_text())
        return 0

    sfx = _instance_mutex_suffix(args.config)

    # Comprobar mutex de instancia única y señal .show_panel_signal ANTES de inicializar JarvisApplication
    if args.chat:
        ui_mode = args.ui
        if ui_mode == "auto":
            ui_mode = str(getattr(config.ui, "engine", "tkinter") or "tkinter").strip().lower()
        native_candidates = [
            PROJECT_ROOT / "bin" / "AsistenteIALocal-UI.exe",
            PROJECT_ROOT / "ui_rust" / "target" / "release" / "asistente-ia-local-ui.exe",
        ]
        native_exe = next((p for p in native_candidates if p.exists()), None)
        if ui_mode in ("native", "tauri") and native_exe is not None:
            if not _acquire_single_instance_mutex(f"Local\\JarvisChatWindowSingleton{sfx}"):
                print("La ventana de chat de esta instancia ya está abierta.")
                return 0
            app = JarvisApplication(config=config, cli_mode=args.cli, config_path=args.config)
            _ensure_background_voice_running(args.config)
            import secrets
            import socket

            def _free_port(preferred: int) -> int:
                for p in (preferred, 0):
                    try:
                        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                            s.bind(("127.0.0.1", p))
                            return int(s.getsockname()[1])
                    except OSError:
                        continue
                return 0

            port = _free_port(int(app.config.api_server.port or 8765))
            token = secrets.token_hex(24)
            os.environ["JARVIS_STUDIO_TOKEN"] = token
            from jarvis.core.api_server import LocalOpenAIAPIServer

            srv = LocalOpenAIAPIServer(app, host="127.0.0.1", port=port, phone_link_enabled=bool(app.config.api_server.phone_link_enabled))
            srv.studio_token = token
            ok, msg = srv.start()
            if ok:
                env = os.environ.copy()
                env["JARVIS_STUDIO_URL"] = f"http://127.0.0.1:{port}"
                env["JARVIS_STUDIO_TOKEN"] = token
                try:
                    proc = subprocess.Popen([str(native_exe)], cwd=str(PROJECT_ROOT), env=env)
                    proc.wait()
                finally:
                    srv.stop()
                    app.shutdown()
                return 0
            print(f"No se pudo iniciar servidor Studio ({msg}); usando fallback Tkinter.")
            app.shutdown()

        # MODO UNIFICADO (1 SOLO proceso Python)
        if not _acquire_single_instance_mutex(f"Local\\JarvisLocalAssistantSingleton{sfx}"):
            if _is_mutex_held(f"Local\\JarvisUnifiedGUISingleton{sfx}"):
                try:
                    sig = PROJECT_ROOT / "data" / ".show_panel_signal"
                    sig.parent.mkdir(parents=True, exist_ok=True)
                    sig.write_text(str(os.getpid()), encoding="utf-8")
                except Exception:
                    pass
                print("La instancia unificada ya está activa; abriendo panel de control.")
                return 0
            if not _acquire_single_instance_mutex(f"Local\\JarvisChatWindowSingleton{sfx}"):
                print("La ventana de chat de esta instancia ya está abierta.")
                return 0
            app = JarvisApplication(config=config, cli_mode=args.cli, config_path=args.config)
            app.run_chat_gui(config_path=args.config)
            return 0
        _acquire_single_instance_mutex(f"Local\\JarvisUnifiedGUISingleton{sfx}")
        app = JarvisApplication(config=config, cli_mode=args.cli, config_path=args.config)
        app.run_unified_gui(config_path=args.config)
        return 0

    if not args.cli and not args.serve and not args.setup_browser:
        if not _acquire_single_instance_mutex(f"Local\\JarvisLocalAssistantSingleton{sfx}"):
            print("Esta instancia ya se encuentra ejecutándose en segundo plano (revisa el ícono en la bandeja del sistema).")
            return 0

    app = JarvisApplication(config=config, cli_mode=args.cli, config_path=args.config)

    if args.serve:
        import time

        if args.port:
            app.config.api_server.port = args.port
        ok, msg = app.start_api_server()
        print(f"Servidor API local OpenAI-compatible: {msg}")
        if not ok:
            return 1
        print("Endpoints: /health | /v1/models | /v1/chat/completions (Ctrl+C para detener)")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            app.shutdown()
        return 0

    if args.setup_browser:
        app.run_setup_browser()
        return 0

    if args.cli:
        app.run_cli()
        return 0

    app.run_voice_tray(use_tray=not args.no_tray)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        crash_file = PROJECT_ROOT / "logs" / "crash.log"
        crash_file.parent.mkdir(parents=True, exist_ok=True)
        crash_file.write_text(traceback.format_exc(), encoding="utf-8")
        raise
