"""Punto de entrada principal de Jarvis (Asistente Local 24/7)."""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import traceback
from pathlib import Path

# En pythonw.exe (sin consola), sys.stdout y sys.stderr son None; redirigir a devnull
# evita que librerías como phonemizer/onnxruntime fallen al escribir logs.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from jarvis.app import JarvisApplication
from jarvis.config import PROJECT_ROOT, load_config
from jarvis.voice.audio import list_audio_devices

_MUTEX_HANDLE = None


def _acquire_single_instance_mutex(name: str = "Local\\JarvisLocalAssistantSingleton") -> bool:
    """Evita abrir múltiples instancias simultáneas de Jarvis en segundo plano."""
    global _MUTEX_HANDLE
    ERROR_ALREADY_EXISTS = 183
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return True
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _MUTEX_HANDLE = handle
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Jarvis - Asistente personal 24/7 100% local para Windows 11")
    parser.add_argument("--config", type=str, default=None, help="Ruta a config.yaml alternativo")
    parser.add_argument("--cli", action="store_true", help="Ejecutar en modo texto interactivo en consola")
    parser.add_argument("--chat", action="store_true", help="Abrir ventana de chat por texto y panel de control")
    parser.add_argument("--no-tray", action="store_true", help="Ejecutar modo voz en consola sin ícono de bandeja")
    parser.add_argument(
        "--setup-browser",
        action="store_true",
        help="Abrir Microsoft Edge con el perfil persistente de Jarvis para iniciar sesión en webmail y tiendas",
    )
    parser.add_argument("--list-mics", action="store_true", help="Listar micrófonos y salidas de audio disponibles")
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
    app = JarvisApplication(config=config, cli_mode=args.cli)

    if args.setup_browser:
        app.run_setup_browser()
        return 0

    if args.chat:
        if not _acquire_single_instance_mutex("Local\\JarvisChatWindowSingleton"):
            print("La ventana de chat de Jarvis ya está abierta.")
            return 0
        app.run_chat_gui(config_path=args.config)
        return 0

    if args.cli:
        app.run_cli()
        return 0

    if not _acquire_single_instance_mutex():
        print("Jarvis ya se encuentra ejecutándose en segundo plano (revisa el ícono en la bandeja del sistema).")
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
