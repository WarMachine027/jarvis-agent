"""Crea o actualiza los accesos directos de escritorio con el ícono mandala y AppUserModelID en Windows 11."""

from __future__ import annotations

import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICO_PATH = PROJECT_ROOT / "jarvis" / "ui" / "jarvis_mandala.ico"
APP_ID_STUDIO = "Jarvis.Agent.Studio.1"
APP_ID_VOICE = "Jarvis.Agent.Voice.1"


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
    ico = str(ICO_PATH) if ICO_PATH.exists() else ""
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
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=True)
    ok = _stamp_shortcut_aumid(lnk_path, app_id)
    print(f"OK: {lnk_path} | icon={ico} | AUMID={app_id} ({'estampado' if ok else 'sin estampar'})")


def main() -> int:
    desktop = Path.home() / "Desktop"
    if not desktop.exists():
        print(f"[ERROR] No existe carpeta Escritorio: {desktop}")
        return 1

    _create_shortcut(
        desktop / "Jarvis.lnk",
        PROJECT_ROOT / "start_jarvis.vbs",
        "Jarvis - Asistente personal 24/7 por voz (bandeja del sistema)",
        APP_ID_VOICE,
    )
    _create_shortcut(
        desktop / "Jarvis Chat.lnk",
        PROJECT_ROOT / "start_jarvis_chat.vbs",
        "Jarvis Studio - Chat, consola y panel de control local",
        APP_ID_STUDIO,
    )

    # Notificar al Shell de Windows para refrescar caché de íconos
    try:
        subprocess.run(["ie4uinit.exe", "-show"], check=False)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, wintypes.LPCVOID(0), wintypes.LPCVOID(0))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
