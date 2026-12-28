"""Limpia accesos directos anteriores de Jarvis y crea el nuevo acceso directo único en el Escritorio (ícono mandala + AppUserModelID)."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
ICO_PATH = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_mandala.ico"
APP_ID_STUDIO = "Jarvis.Agent.Studio.1"


def _resolve_themed_icon() -> Path:
    """Genera/obtiene el ícono del modelo matemático y acento activos en config.yaml."""
    try:
        import yaml
        from jarvis.ui.logo_theme import ensure_themed_icon_file

        cfg_path = PROJECT_ROOT / "config.yaml"
        accent = "#f59e0b"
        mandala_mode = "jarvis_ultron"
        if cfg_path.exists():
            data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            accent = str((data.get("theme") or {}).get("accent") or "#f59e0b")
            mandala_mode = str((data.get("ui") or {}).get("mandala_mode") or "jarvis_ultron")
        return ensure_themed_icon_file(accent, force=True, mode=mandala_mode)
    except Exception:
        return ICO_PATH


def _hidden_kw() -> dict:
    """Evita por completo que Windows muestre consolas negras (ni por 1 ms)."""
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {"creationflags": 0x08000000, "startupinfo": si}


def _get_real_desktop() -> Path:
    """Obtiene la carpeta real del Escritorio en Windows (incluso si está redirigida por OneDrive) sin abrir consola."""
    try:
        CSIDL_DESKTOPDIRECTORY = 0x0010
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_DESKTOPDIRECTORY, None, 0, buf) == 0 and buf.value:
            p = Path(buf.value)
            if p.exists():
                return p
    except Exception:
        pass
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", '[Environment]::GetFolderPath("Desktop")'],
            capture_output=True,
            text=True,
            timeout=5,
            **_hidden_kw(),
        )
        p = Path(res.stdout.strip())
        if res.returncode == 0 and p.exists():
            return p
    except Exception:
        pass
    return Path.home() / "Desktop"


def _remove_old_shortcuts(desktop: Path) -> None:
    """Elimina cualquier acceso directo viejo antes de crear el nuevo para evitar duplicados o íconos en caché."""
    old_names = (
        "Jarvis.lnk",
        "Jarvis Chat.lnk",
        "Jarvis Studio.lnk",
        "Jarvis Local Agent.lnk",
        "Asistente de IA Local.lnk",
    )
    for name in old_names:
        target = desktop / name
        if target.exists():
            try:
                target.unlink()
                print(f"Eliminado acceso directo anterior: {target}")
            except Exception as exc:
                print(f"[WARN] No se pudo borrar {target}: {exc}")


def _stamp_shortcut_aumid(lnk_path: Path, app_id: str) -> bool:
    """Escribe System.AppUserModel.ID directamente en el .lnk usando COM (IShellLinkW + IPersistFile + IPropertyStore)."""
    try:
        import pythoncom  # type: ignore
        from win32com.propsys import propsys, pscon  # type: ignore
        from win32com.shell import shell  # type: ignore

        pythoncom.CoInitialize()
        sl = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
        )
        pf = sl.QueryInterface(pythoncom.IID_IPersistFile)
        pf.Load(str(lnk_path), 2)  # STGM_READWRITE
        ps = sl.QueryInterface(propsys.IID_IPropertyStore)
        pv = propsys.PROPVARIANTType(app_id, pythoncom.VT_LPWSTR)
        ps.SetValue(pscon.PKEY_AppUserModel_ID, pv)
        ps.Commit()
        pf.Save(str(lnk_path), True)
        return True
    except Exception as exc:
        print(f"[WARN] No se pudo estampar AUMID en {lnk_path.name}: {exc}")
        return False


def _create_shortcut(lnk_path: Path, vbs_path: Path, description: str, app_id: str) -> None:
    themed_ico = _resolve_themed_icon()
    ico = str(themed_ico) if themed_ico.exists() else ""
    ps_cmd = (
        f"$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{lnk_path}'); "
        f"$s.TargetPath = 'C:\\Windows\\System32\\wscript.exe'; "
        f"$s.Arguments = '\"{vbs_path}\"'; "
        f"$s.WorkingDirectory = '{PROJECT_ROOT}'; "
        f"$s.IconLocation = '{ico},0'; "
        f"$s.Description = '{description}'; "
        f"$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **_hidden_kw(),
    )
    ok = _stamp_shortcut_aumid(lnk_path, app_id)
    print(f"OK: {lnk_path} | icon={ico} | AUMID={app_id} ({'estampado' if ok else 'sin estampar'})")


def main() -> int:
    desktop = _get_real_desktop()
    if not desktop.exists():
        print(f"[ERROR] No existe carpeta Escritorio: {desktop}")
        return 1

    # 1. Borrar todos los shortcuts viejos primero
    _remove_old_shortcuts(desktop)

    # 2. Crear ÚNICAMENTE el nuevo acceso directo unificado "Asistente de IA Local.lnk" (abre Studio + activa voz 24/7)
    _create_shortcut(
        desktop / "Asistente de IA Local.lnk",
        PROJECT_ROOT / "start_jarvis_chat.vbs",
        "Asistente de IA Local — Studio + Voz 24/7 (100% Local)",
        APP_ID_STUDIO,
    )

    # 2b. Garantizar descarga de interfaz nativa Rust (`native-ui-v1`) y limpieza de WebView2/ui_tauri
    #     incluso si el equipo se actualizó desde una versión vieja con `updater.py` antiguo en memoria.
    import os
    if os.environ.get("JARVIS_NATIVE_UI_SYNCED") != "1":
        try:
            from jarvis.core.updater import sync_native_ui_binary

            ok_ui, msg_ui = sync_native_ui_binary(timeout=15.0)
            if ok_ui:
                print("OK: Interfaz nativa Rust (bin/AsistenteIALocal-UI.exe) sincronizada.")
            else:
                print(f"[INFO] UI nativa Rust no sincronizada ({msg_ui}); se mantiene fallback Tkinter.")
        except Exception as exc:
            print(f"[WARN] No se pudo sincronizar UI nativa Rust: {exc}")

    # 3. Notificar al Shell de Windows para refrescar caché de íconos (oculto)
    try:
        subprocess.run(
            ["ie4uinit.exe", "-show"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **_hidden_kw(),
        )
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, wintypes.LPCVOID(0), wintypes.LPCVOID(0))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
