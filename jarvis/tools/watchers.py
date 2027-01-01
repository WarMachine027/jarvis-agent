"""Vigilantes en segundo plano 'Avísame cuando termine' (OpenUltron #577).

Permite monitorear con 0% LLM:
- `process_exit`: avisa cuando un programa o PID termina de ejecutarse (ej. compilación, render, instalador).
- `download_complete`: vigila la carpeta real de Descargas (Known Folder) hasta que termine una descarga (.crdownload/.part/.tmp).
- `window_change`: avisa cuando aparece, se cierra o cambia de título una ventana específica.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import psutil

from jarvis.core.known_folders import get_known_folder
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

_PARTIAL_EXTS = (".crdownload", ".part", ".tmp", ".opdownload", ".download")


@dataclass
class WatchItem:
    id: str
    kind: str  # "process_exit" | "download_complete" | "window_change"
    target: str
    message: str
    created_at: float = field(default_factory=time.time)
    last_seen: str = ""
    stable_ticks: int = 0
    seen_active: bool = False


class BackgroundWatcherManager:
    """Gestor thread-safe de vigilantes locales (poll ligero cada 3 s solo si hay watchers activos)."""

    def __init__(self, on_notify: Optional[Callable[[str], None]] = None) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, WatchItem] = {}
        self._on_notify = on_notify
        self._stop = threading.Event()
        self._has_work = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_notify_callback(self, cb: Callable[[str], None]) -> None:
        self._on_notify = cb

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="JarvisWatchers", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._has_work.set()
        self._thread = None

    def add_watch(self, kind: str, target: str = "", message: str = "") -> WatchItem:
        k = (kind or "").strip().lower()
        if k not in ("process_exit", "download_complete", "window_change"):
            raise ValueError(f"Tipo de vigilancia no válido: '{kind}'. Usa process_exit, download_complete o window_change.")
        tgt = (target or "").strip()
        msg = (message or "").strip()
        if not msg:
            if k == "process_exit":
                msg = f"El proceso '{tgt}' ha terminado."
            elif k == "download_complete":
                msg = f"La descarga {f'de {tgt} ' if tgt else ''}se ha completado."
            else:
                msg = f"La ventana '{tgt}' cambió."
        wid = f"w_{uuid.uuid4().hex[:6]}"
        item = WatchItem(id=wid, kind=k, target=tgt, message=msg)
        if k == "process_exit":
            item.seen_active = self._is_process_running(tgt)
        elif k == "window_change":
            item.last_seen = self._find_window_title(tgt)
            item.seen_active = bool(item.last_seen)
        with self._lock:
            self._items[wid] = item
            self._has_work.set()
        self.start()
        return item

    def list_watches(self) -> list[dict[str, Any]]:
        with self._lock:
            return [asdict(w) for w in self._items.values()]

    def cancel_watch(self, watch_id: str) -> bool:
        wid = (watch_id or "").strip()
        with self._lock:
            if wid in ("all", "*"):
                had = bool(self._items)
                self._items.clear()
                self._has_work.clear()
                return had
            removed = self._items.pop(wid, None) is not None
            if not self._items:
                self._has_work.clear()
            return removed

    @staticmethod
    def _is_process_running(target: str) -> bool:
        t = (target or "").strip().lower()
        if not t:
            return False
        if t.isdigit():
            try:
                p = psutil.Process(int(t))
                return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return False
        for proc in psutil.process_iter(["name"]):
            try:
                nm = str(proc.info.get("name") or "").lower()
                if t in nm:
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return False

    @staticmethod
    def _find_window_title(target: str) -> str:
        t = (target or "").strip().lower()
        if not t:
            return ""
        try:
            from jarvis.tools.windows_apps import _enum_visible_windows

            for w in _enum_visible_windows():
                title = str(w.get("title") or "")
                proc = str(w.get("process") or "")
                if t in title.lower() or t in proc.lower():
                    return title
        except Exception:
            pass
        return ""

    @staticmethod
    def _check_download_done(item: WatchItem) -> Optional[str]:
        dl_dir = get_known_folder("downloads")
        if not dl_dir.exists():
            return None
        needle = item.target.lower()
        active_partials: list[Path] = []
        newest_done: Optional[tuple[float, Path]] = None
        try:
            for p in dl_dir.iterdir():
                if not p.is_file():
                    continue
                low = p.name.lower()
                if needle and needle not in low:
                    continue
                if any(low.endswith(ext) for ext in _PARTIAL_EXTS):
                    active_partials.append(p)
                else:
                    mt = p.stat().st_mtime
                    if mt >= item.created_at - 3.0:
                        if newest_done is None or mt > newest_done[0]:
                            newest_done = (mt, p)
        except OSError:
            return None
        if active_partials:
            item.seen_active = True
            item.stable_ticks = 0
            return None
        if newest_done is not None:
            item.stable_ticks += 1
            if item.stable_ticks >= 2:
                return f"{item.message} ({newest_done[1].name})"
        elif item.seen_active:
            item.stable_ticks += 1
            if item.stable_ticks >= 2:
                return item.message
        return None

    def check_once(self) -> list[str]:
        triggered: list[str] = []
        with self._lock:
            snapshot = list(self._items.values())
        for item in snapshot:
            notice: Optional[str] = None
            if item.kind == "process_exit":
                running = self._is_process_running(item.target)
                if running:
                    item.seen_active = True
                elif item.seen_active or (time.time() - item.created_at) >= 2.0:
                    notice = item.message
            elif item.kind == "download_complete":
                notice = self._check_download_done(item)
            elif item.kind == "window_change":
                cur_title = self._find_window_title(item.target)
                if cur_title != item.last_seen:
                    if not item.seen_active and cur_title:
                        notice = f"{item.message} (apareció: {cur_title})"
                    elif item.seen_active and not cur_title:
                        notice = f"{item.message} (se cerró: {item.last_seen})"
                    else:
                        notice = f"{item.message} (ahora: {cur_title})"
            if notice:
                with self._lock:
                    if item.id not in self._items:
                        continue
                    self._items.pop(item.id, None)
                    if not self._items:
                        self._has_work.clear()
                triggered.append(notice)
                logger.info("Watcher disparado [%s]: %s", item.id, notice)
                if self._on_notify is not None:
                    try:
                        self._on_notify(notice)
                    except Exception:
                        logger.debug("Error notificando watcher", exc_info=True)
        return triggered

    def _loop(self) -> None:
        while not self._stop.is_set():
            # 0% CPU cuando no hay vigilantes activos
            self._has_work.wait(timeout=10.0)
            if self._stop.is_set():
                break
            if not self._has_work.is_set():
                continue
            try:
                self.check_once()
            except Exception:
                logger.debug("Error en ciclo BackgroundWatcherManager", exc_info=True)
            self._stop.wait(3.0)


def register_watcher_tools(registry: ToolRegistry, manager: BackgroundWatcherManager) -> None:
    def _watch(kind: str, target: str = "", message: str = "") -> ToolResult:
        try:
            it = manager.add_watch(kind=kind, target=target, message=message)
            return ToolResult(ok=True, output={"id": it.id, "kind": it.kind, "target": it.target, "message": it.message})
        except Exception as exc:
            return ToolResult(ok=False, output=str(exc))

    def _list() -> ToolResult:
        return ToolResult(ok=True, output={"watchers": manager.list_watches()})

    def _cancel(watch_id: str) -> ToolResult:
        ok = manager.cancel_watch(watch_id)
        return ToolResult(
            ok=ok,
            output=f"Vigilante '{watch_id}' cancelado." if ok else f"No encontré el vigilante '{watch_id}'.",
        )

    registry.register(
        ToolSpec(
            name="watch_until_done",
            description="Vigila en segundo plano y avisa al usuario cuando termine un proceso (`process_exit`), una descarga (`download_complete`) o cambie una ventana (`window_change`).",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["process_exit", "download_complete", "window_change"],
                        "description": "Tipo de evento a vigilar.",
                    },
                    "target": {"type": "string", "description": "Nombre/PID de proceso, filtro de descarga o título de ventana."},
                    "message": {"type": "string", "description": "Aviso personalizado cuando ocurra el evento."},
                },
                "required": ["kind"],
            },
            handler=_watch,
        )
    )
    registry.register(
        ToolSpec(
            name="list_watchers",
            description="Lista las vigilancias activas ('avísame cuando termine').",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=_list,
        )
    )
    registry.register(
        ToolSpec(
            name="cancel_watcher",
            description="Cancela una vigilancia activa por su ID o 'all' para cancelar todas.",
            parameters={
                "type": "object",
                "properties": {"watch_id": {"type": "string"}},
                "required": ["watch_id"],
            },
            handler=_cancel,
        )
    )
