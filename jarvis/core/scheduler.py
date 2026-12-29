"""Programador de automatizaciones en segundo plano (`data/schedules.json`).

Inspirado en `scheduler/` de Stanford OpenJarvis, en Python puro sin cron externo:
- Soporta horarios diarios (`daily:HH:MM`, con filtro opcional de días `mon..sun`)
- Soporta intervalos (`interval:Nm`, ej. cada 60 minutos)
- Ejecuta rutinas cero-LLM (`routine:<id>`), prompts del agente (`prompt:<texto>`),
  liberación de VRAM (`release_vram`) o chequeos rápidos (`health_check`).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from jarvis.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

SCHEDULES_FILE = PROJECT_ROOT / "data" / "schedules.json"
_DAY_MAP = {0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat", 6: "sun"}


@dataclass
class ScheduledTask:
    id: str
    name: str
    trigger: str  # "daily:08:30" | "interval:60m"
    action: str   # "routine:modo_juego" | "prompt:..." | "release_vram" | "health_check"
    days: list[str] = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    enabled: bool = False
    last_run_iso: str = ""


DEFAULT_SCHEDULES: list[ScheduledTask] = [
    ScheduledTask(
        id="resumen_matutino",
        name="Resumen matutino (ejemplo)",
        trigger="daily:08:30",
        action="prompt:Dame un saludo breve de buenos días y recuérdame revisar mi agenda.",
        days=["mon", "tue", "wed", "thu", "fri"],
        enabled=False,
    ),
    ScheduledTask(
        id="vram_nocturno",
        name="Liberar VRAM nocturno (ejemplo)",
        trigger="daily:23:00",
        action="release_vram",
        enabled=False,
    ),
]


def validate_trigger(trigger: str) -> tuple[bool, str]:
    """Valida que el trigger sea sintáctica y lógicamente válido (OpenUltron #526)."""
    trig = (trigger or "").strip().lower()
    if not trig:
        return False, "Trigger vacío."
    m_daily = re.match(r"^daily:(\d{1,2}):(\d{2})$", trig)
    if m_daily:
        hh, mm = int(m_daily.group(1)), int(m_daily.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return True, ""
        return False, f"Hora inválida en trigger diario '{trigger}' (usa HH:MM 00:00-23:59)."
    m_int = re.match(r"^interval:(-?\d+)m$", trig)
    if m_int:
        minutes = int(m_int.group(1))
        if 1 <= minutes <= 10080:  # 1 min a 7 días
            return True, ""
        return False, f"Intervalo inválido '{trigger}' (debe estar entre 1m y 10080m)."
    return False, f"Formato de trigger no soportado: '{trigger}' (usa 'daily:HH:MM' o 'interval:Nm')."


def load_schedules() -> list[ScheduledTask]:
    if not SCHEDULES_FILE.exists():
        save_schedules(DEFAULT_SCHEDULES)
        return list(DEFAULT_SCHEDULES)
    try:
        raw = json.loads(SCHEDULES_FILE.read_text(encoding="utf-8"))
        out: list[ScheduledTask] = []
        auto_paused = False
        for it in raw if isinstance(raw, list) else []:
            if not isinstance(it, dict) or not it.get("name"):
                continue
            trig = str(it.get("trigger") or "").strip()
            enabled = bool(it.get("enabled", False))
            ok_trig, reason = validate_trigger(trig)
            if not ok_trig and enabled:
                logger.warning("Auto-pausando tarea programada inválida '%s': %s", it.get("name"), reason)
                enabled = False
                auto_paused = True
            out.append(
                ScheduledTask(
                    id=str(it.get("id") or re.sub(r"\W+", "_", it["name"].lower())).strip("_") or "tarea",
                    name=str(it["name"]).strip(),
                    trigger=trig or "daily:09:00",
                    action=str(it.get("action") or "health_check").strip(),
                    days=[str(d).lower()[:3] for d in (it.get("days") or list(_DAY_MAP.values()))],
                    enabled=enabled,
                    last_run_iso=str(it.get("last_run_iso") or ""),
                )
            )
        if auto_paused:
            save_schedules(out)
        return out
    except Exception as exc:
        logger.warning("No se pudo leer schedules.json: %s", exc)
        return []


def save_schedules(tasks: list[ScheduledTask]) -> None:
    import os

    SCHEDULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SCHEDULES_FILE.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps([asdict(t) for t in tasks], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, SCHEDULES_FILE)


def is_task_due(task: ScheduledTask, now: datetime) -> bool:
    """Evalúa de forma determinista si `task` debe dispararse en el instante `now`."""
    if not task.enabled:
        return False
    ok_trig, _ = validate_trigger(task.trigger)
    if not ok_trig:
        return False
    trig = (task.trigger or "").strip().lower()
    last_dt: Optional[datetime] = None
    if task.last_run_iso:
        try:
            last_dt = datetime.fromisoformat(task.last_run_iso)
        except Exception:
            last_dt = None

    # Disparo diario HH:MM
    m_daily = re.match(r"^daily:(\d{1,2}):(\d{2})$", trig)
    if m_daily:
        hh, mm = int(m_daily.group(1)), int(m_daily.group(2))
        day_code = _DAY_MAP[now.weekday()]
        if task.days and day_code not in {d.lower()[:3] for d in task.days}:
            return False
        if now.hour == hh and now.minute == mm:
            if last_dt and last_dt.date() == now.date() and last_dt.hour == hh and last_dt.minute == mm:
                return False
            return True
        return False

    # Disparo por intervalo en minutos
    m_int = re.match(r"^interval:(\d+)m$", trig)
    if m_int:
        minutes = int(m_int.group(1))
        if last_dt is None:
            return True
        elapsed = (now - last_dt).total_seconds()
        return elapsed >= minutes * 60.0

    return False


class BackgroundScheduler:
    """Hilo ligero (chequeo cada 15s) que ejecuta tareas programadas sin consumir CPU en reposo."""

    def __init__(self, on_execute: Callable[[ScheduledTask], None], poll_seconds: float = 15.0) -> None:
        self.on_execute = on_execute
        self.poll_seconds = max(1.0, float(poll_seconds))
        self.extra_tick: Optional[Callable[[], None]] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="JarvisScheduler", daemon=True)
        self._thread.start()
        logger.info("Programador en segundo plano iniciado.")

    def stop(self) -> None:
        self._stop_event.set()
        self._thread = None

    def check_once(self, now: Optional[datetime] = None) -> list[str]:
        """Revisa una vez todas las tareas y revalida cada una antes de despachar (OpenUltron #527)."""
        ts = now or datetime.now()
        tasks = load_schedules()
        due_ids = [t.id for t in tasks if is_task_due(t, ts)]
        fired: list[str] = []
        for tid in due_ids:
            # Rechequear estado real en disco justo antes de despachar (pudo deshabilitarse o borrarse)
            fresh_tasks = load_schedules()
            target = next((ft for ft in fresh_tasks if ft.id == tid), None)
            if target is None or not is_task_due(target, ts):
                logger.info("Tarea programada '%s' omitida tras revalidación previa al despacho.", tid)
                continue
            target.last_run_iso = ts.isoformat(timespec="seconds")
            save_schedules(fresh_tasks)
            fired.append(target.id)
            try:
                logger.info("Ejecutando tarea programada: %s (%s)", target.name, target.action)
                self.on_execute(target)
            except Exception:
                logger.exception("Error ejecutando tarea programada '%s'", target.name)
        return fired

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.check_once()
                if self.extra_tick is not None:
                    self.extra_tick()
            except Exception:
                logger.debug("Error en ciclo de scheduler", exc_info=True)
            self._stop_event.wait(self.poll_seconds)
