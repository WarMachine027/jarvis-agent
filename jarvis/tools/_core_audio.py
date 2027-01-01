"""Control exacto de volumen maestro y silencio en Windows vía Core Audio COM (OpenUltron #546).

Usa `comtypes` (ya instalado en `.venv`) directamente sobre `IMMDeviceEnumerator` -> `IAudioEndpointVolume`:
- Lee el porcentaje real (0..100%) y el estado real de silencio (`muted: bool`).
- Ajusta el volumen exacto sin pulsar 50 teclas virtuales.
- `set_master_mute(True)` y `set_master_mute(False)` son idempotentes (desilenciar jamás vuelve a silenciar).
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import POINTER, byref, cast, c_float, c_int
from typing import Optional

logger = logging.getLogger(__name__)


def _get_endpoint_volume():
    """Devuelve `(IAudioEndpointVolume, co_initialized)` o lanza excepción si no está disponible."""
    if sys.platform != "win32":
        raise RuntimeError("Core Audio solo está disponible en Windows.")

    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes.wintypes import BOOL, DWORD, LPCWSTR

    CLSCTX_ALL = 23
    eRender = 0
    eConsole = 0

    CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    IID_IAudioEndpointVolume = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")

    class IAudioEndpointVolume(IUnknown):
        _iid_ = IID_IAudioEndpointVolume
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(ctypes.c_uint), "pnChannelCount")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "pfLevelDB")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "pfLevel")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(c_float), "pfLevelDB")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(c_float), "pfLevel")),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "pbMute")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"), (["in"], ctypes.c_void_p, "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "dataFlow"), (["in"], DWORD, "dwStateMask"), (["out"], POINTER(ctypes.c_void_p), "ppDevices")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "dataFlow"), (["in"], c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
        ]

    co_init = False
    try:
        comtypes.CoInitialize()
        co_init = True
    except OSError:
        # El hilo ya tenía modo COM (ej. STA/MTA); continuar sin desinicializar
        co_init = False

    enumerator = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)
    device = enumerator.GetDefaultAudioEndpoint(eRender, eConsole)
    iface = device.Activate(byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None)
    vol = cast(iface, POINTER(IAudioEndpointVolume))
    # Mantener referencias vivas hasta liberar explícitamente antes de CoUninitialize
    return (vol, iface, device, enumerator), co_init


def _release_com(refs) -> None:
    if refs is None:
        return
    for obj in refs:
        try:
            del obj
        except Exception:
            pass


def _co_cleanup(co_init: bool) -> None:
    if co_init:
        try:
            import comtypes

            comtypes.CoUninitialize()
        except Exception:
            pass


def get_master_volume() -> tuple[Optional[int], Optional[bool]]:
    """Devuelve `(porcentaje_0_100, silenciado)` o `(None, None)` si Core Audio falla."""
    co_init = False
    refs = None
    try:
        refs, co_init = _get_endpoint_volume()
        vol = refs[0]
        scalar = float(vol.GetMasterVolumeLevelScalar())
        muted = bool(vol.GetMute())
        return int(round(max(0.0, min(1.0, scalar)) * 100.0)), muted
    except Exception as exc:
        logger.debug("Core Audio get_master_volume fallo: %s", exc)
        return None, None
    finally:
        vol = None
        refs = None
        import gc

        gc.collect()
        _co_cleanup(co_init)


def set_master_volume(percent: int) -> tuple[Optional[int], Optional[bool]]:
    """Fija exactamente el volumen maestro de Windows (0..100%) vía Core Audio."""
    target = max(0, min(100, int(percent)))
    co_init = False
    refs = None
    try:
        refs, co_init = _get_endpoint_volume()
        vol = refs[0]
        vol.SetMasterVolumeLevelScalar(ctypes.c_float(target / 100.0), None)
        if target > 0:
            try:
                if bool(vol.GetMute()):
                    vol.SetMute(0, None)
            except Exception:
                pass
        return int(round(float(vol.GetMasterVolumeLevelScalar()) * 100.0)), bool(vol.GetMute())
    except Exception as exc:
        logger.debug("Core Audio set_master_volume fallo: %s", exc)
        return None, None
    finally:
        vol = None
        refs = None
        import gc

        gc.collect()
        _co_cleanup(co_init)


def adjust_master_volume(delta_percent: int) -> tuple[Optional[int], Optional[bool]]:
    """Ajusta el volumen maestro de Windows en ±delta_percent."""
    cur, _ = get_master_volume()
    if cur is None:
        return None, None
    return set_master_volume(cur + int(delta_percent))


def set_master_mute(mute: bool) -> Optional[bool]:
    """Silencia (`True`) o desilencia (`False`) de forma idempotente (sin toggle ciego)."""
    co_init = False
    refs = None
    try:
        refs, co_init = _get_endpoint_volume()
        vol = refs[0]
        vol.SetMute(1 if mute else 0, None)
        return bool(vol.GetMute())
    except Exception as exc:
        logger.debug("Core Audio set_master_mute fallo: %s", exc)
        return None
    finally:
        vol = None
        refs = None
        import gc

        gc.collect()
        _co_cleanup(co_init)
