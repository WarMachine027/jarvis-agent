"""Soporte nativo de arrastrar y soltar archivos (Drag & Drop Win32 WM_DROPFILES) para Tkinter en Windows 11 (64 bits)."""

from __future__ import annotations

import ctypes
import logging
import tkinter as tk
from ctypes import wintypes
from typing import Callable

logger = logging.getLogger(__name__)

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
MSGFLT_ALLOW = 1
WM_COPYGLOBALDATA = 0x0049

LRESULT = ctypes.c_ssize_t
WNDPROC_TYPE = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

# Mantener referencias vivas para que el recolector de basura nunca libere un WNDPROC activo
_ACTIVE_HOOKS: dict[int, tuple[WNDPROC_TYPE, int]] = {}


class Win32DropTarget:
    """Registra una ventana Tkinter para recibir archivos arrastrados desde el Explorador de Windows."""

    def __init__(self, window: tk.Misc, on_drop: Callable[[list[str]], None]) -> None:
        self.window = window
        self.on_drop = on_drop
        self.hwnd: int = 0
        self._installed = False

    def install(self) -> bool:
        if self._installed:
            return True
        try:
            self.window.update_idletasks()
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)

            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            wid = int(self.window.winfo_id())
            root_hwnd = int(user32.GetAncestor(wid, 2) or wid)
            self.hwnd = root_hwnd

            if root_hwnd in _ACTIVE_HOOKS:
                self._installed = True
                return True

            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragAcceptFiles.restype = None

            shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
            shell32.DragQueryFileW.restype = wintypes.UINT

            shell32.DragFinish.argtypes = [wintypes.HANDLE]
            shell32.DragFinish.restype = None

            set_wnd_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            set_wnd_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_wnd_long.restype = ctypes.c_void_p

            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallWindowProcW.restype = LRESULT

            # Permitir arrastrar desde el Explorador incluso si hubiese diferencia de privilegios UIPI
            try:
                user32.ChangeWindowMessageFilterEx.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.DWORD, ctypes.c_void_p]
                user32.ChangeWindowMessageFilterEx.restype = wintypes.BOOL
                user32.ChangeWindowMessageFilterEx(root_hwnd, WM_DROPFILES, MSGFLT_ALLOW, None)
                user32.ChangeWindowMessageFilterEx(root_hwnd, WM_COPYGLOBALDATA, MSGFLT_ALLOW, None)
            except Exception:
                pass

            def _wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
                hook = _ACTIVE_HOOKS.get(root_hwnd)
                old_proc = hook[1] if hook else 0
                if msg == WM_DROPFILES:
                    hdrop = wintypes.HANDLE(wparam)
                    paths: list[str] = []
                    try:
                        count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                        for idx in range(count):
                            chars = shell32.DragQueryFileW(hdrop, idx, None, 0)
                            if chars > 0:
                                buf = ctypes.create_unicode_buffer(chars + 2)
                                shell32.DragQueryFileW(hdrop, idx, buf, chars + 1)
                                if buf.value:
                                    paths.append(buf.value)
                    except Exception as exc:
                        logger.debug("Error leyendo WM_DROPFILES: %s", exc)
                    finally:
                        shell32.DragFinish(hdrop)
                    if paths and self.window.winfo_exists():
                        self.window.after(0, self.on_drop, paths)
                    return 0
                if old_proc:
                    return int(user32.CallWindowProcW(ctypes.c_void_p(old_proc), hwnd, msg, wparam, lparam))
                return 0

            cb = WNDPROC_TYPE(_wnd_proc)
            cb_ptr = ctypes.cast(cb, ctypes.c_void_p).value or 0
            prev = set_wnd_long(root_hwnd, GWLP_WNDPROC, ctypes.c_void_p(cb_ptr))
            if not prev:
                return False

            _ACTIVE_HOOKS[root_hwnd] = (cb, int(prev))
            shell32.DragAcceptFiles(root_hwnd, True)
            self._installed = True
            return True
        except Exception as exc:
            logger.warning("No se pudo activar Drag & Drop Win32: %s", exc)
            return False

    def uninstall(self) -> None:
        if not self._installed or not self.hwnd:
            return
        hook = _ACTIVE_HOOKS.pop(self.hwnd, None)
        self._installed = False
        if not hook:
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragAcceptFiles.restype = None
            shell32.DragAcceptFiles(self.hwnd, False)
            set_wnd_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            set_wnd_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_wnd_long.restype = ctypes.c_void_p
            set_wnd_long(self.hwnd, GWLP_WNDPROC, ctypes.c_void_p(hook[1]))
        except Exception:
            pass
