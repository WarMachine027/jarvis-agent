"""Motor de rutinas por voz multi-frase (data/routines.json) con ejecución instantánea (<0.5s)."""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from jarvis.config import PROJECT_ROOT
from jarvis.core.state import AgentState, StateManager
from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

ROUTINES_FILE = PROJECT_ROOT / "data" / "routines.json"


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").strip().lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^\w\s]", " ", t).strip()


@dataclass
class RoutineAction:
    kind: str  # "release_vram" | "open_app" | "open_url" | "close_app" | "powershell" | "wait" | "hotkey" | "type"
    target: str = ""


@dataclass
class VoiceRoutine:
    id: str
    name: str
    phrases: list[str] = field(default_factory=list)
    actions: list[dict[str, str]] = field(default_factory=list)
    reply: str = "Rutina ejecutada."
    enabled: bool = True


DEFAULT_ROUTINES: list[VoiceRoutine] = [
    VoiceRoutine(
        id="modo_juego",
        name="Modo Juego",
        phrases=[
            "modo juego",
            "activa modo juego",
            "activar modo juego",
            "voy a jugar",
            "libera la vram",
            "liberar vram",
        ],
        actions=[{"kind": "release_vram", "target": ""}],
        reply="Modo juego activado. Liberando VRAM a 0 MB.",
        enabled=True,
    ),
]


def load_routines() -> list[VoiceRoutine]:
    """Carga las rutinas del usuario (creando el ejemplo 'Modo Juego' si aún no existe el archivo)."""
    if not ROUTINES_FILE.exists():
        save_routines(DEFAULT_ROUTINES)
        return list(DEFAULT_ROUTINES)
    try:
        raw = json.loads(ROUTINES_FILE.read_text(encoding="utf-8"))
        out: list[VoiceRoutine] = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            out.append(
                VoiceRoutine(
                    id=str(item.get("id") or re.sub(r"\W+", "_", _norm(item["name"]))).strip("_") or "rutina",
                    name=str(item["name"]).strip(),
                    phrases=[str(p).strip() for p in (item.get("phrases") or []) if str(p).strip()],
                    actions=[
                        {"kind": str(a.get("kind", "")).strip(), "target": str(a.get("target", "")).strip()}
                        for a in (item.get("actions") or [])
                        if isinstance(a, dict) and a.get("kind")
                    ],
                    reply=str(item.get("reply") or f"Rutina '{item['name']}' ejecutada.").strip(),
                    enabled=bool(item.get("enabled", True)),
                )
            )
        return out
    except Exception as exc:
        logger.warning("No se pudo leer routines.json: %s", exc)
        return list(DEFAULT_ROUTINES)


def save_routines(routines: list[VoiceRoutine]) -> None:
    import os
    import threading

    ROUTINES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ROUTINES_FILE.with_name(f"{ROUTINES_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(
            json.dumps([asdict(r) for r in routines], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, ROUTINES_FILE)
    finally:
        if tmp.exists():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def match_routine(user_text: str) -> Optional[VoiceRoutine]:
    """Compara la frase del usuario contra todas las frases de cada rutina activa."""
    q = _norm(user_text)
    if not q or len(q) < 2:
        return None
    best: Optional[tuple[int, VoiceRoutine]] = None
    for r in load_routines():
        if not r.enabled:
            continue
        for phrase in r.phrases:
            p = _norm(phrase)
            if not p:
                continue
            if q == p:
                score = 100 + len(p)
            elif p in q and len(q) <= len(p) + 28:
                score = 60 + len(p)
            else:
                continue
            if best is None or score > best[0]:
                best = (score, r)
    return best[1] if best else None


def execute_routine(
    routine: VoiceRoutine,
    tools: ToolRegistry,
    state: StateManager,
    emit: Callable[[str, dict[str, Any]], None],
) -> str:
    """Ejecuta todos los pasos de la rutina al instante, restaurando siempre el estado previo."""
    prev_state = state.state
    prev_detail = state.detail
    state.set_state(AgentState.EXECUTING, f"Rutina: {routine.name}")
    ok_count = 0
    try:
        for act in routine.actions:
            kind = act.get("kind", "").strip().lower()
            target = act.get("target", "").strip()
            try:
                if kind == "release_vram":
                    emit("tool_call", {"name": "release_vram", "arguments": {}})
                    res = tools.execute("release_vram", {})
                    emit("tool_result", {"name": "release_vram", "ok": res.ok, "preview": str(res.output)[:180]})
                elif kind == "open_app" and target:
                    emit("tool_call", {"name": "open_app", "arguments": {"app_name": target}})
                    res = tools.execute("open_app", {"app_name": target})
                    emit("tool_result", {"name": "open_app", "ok": res.ok, "preview": str(res.output)[:180]})
                elif kind == "close_app" and target:
                    emit("tool_call", {"name": "close_app", "arguments": {"title_or_app": target}})
                    res = tools.execute("close_app", {"title_or_app": target})
                    emit("tool_result", {"name": "close_app", "ok": res.ok, "preview": str(res.output)[:180]})
                elif kind == "open_url" and target:
                    m_sp = re.search(r"open\.spotify\.com/(playlist|track|album|artist)/([A-Za-z0-9]+)", target, re.I)
                    if m_sp:
                        sp_uri = f"spotify:{m_sp.group(1).lower()}:{m_sp.group(2)}"
                        emit("tool_call", {"name": "run_powershell", "arguments": {"command": f"Start-Process '{sp_uri}'"}})
                        res = tools.execute("run_powershell", {"command": f"Start-Process '{sp_uri}'"})
                    else:
                        emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url_or_query": target}})
                        res = tools.execute("open_in_my_edge", {"url_or_query": target})
                    emit("tool_result", {"name": "open_url", "ok": res.ok, "preview": target})
                elif kind == "powershell" and target:
                    emit("tool_call", {"name": "run_powershell", "arguments": {"command": target}})
                    res = tools.execute("run_powershell", {"command": target})
                    emit("tool_result", {"name": "run_powershell", "ok": res.ok, "preview": str(res.output)[:180]})
                elif kind == "wait":
                    try:
                        secs = max(0.1, min(15.0, float(target or "1")))
                    except ValueError:
                        secs = 1.0
                    emit("tool_call", {"name": "desktop_wait", "arguments": {"seconds": secs}})
                    time.sleep(secs)
                    emit("tool_result", {"name": "desktop_wait", "ok": True, "preview": f"{secs:.1f}s"})
                    ok_count += 1
                    continue
                elif kind == "hotkey" and target:
                    keys = [k.strip().lower() for k in re.split(r"[+,]", target) if k.strip()]
                    emit("tool_call", {"name": "desktop_hotkey", "arguments": {"keys": keys}})
                    res = tools.execute("desktop_hotkey", {"keys": keys})
                    emit("tool_result", {"name": "desktop_hotkey", "ok": res.ok, "preview": "+".join(keys)})
                elif kind == "type" and target:
                    emit("tool_call", {"name": "desktop_type", "arguments": {"text": target}})
                    res = tools.execute("desktop_type", {"text": target, "press_enter": False})
                    emit("tool_result", {"name": "desktop_type", "ok": res.ok, "preview": f"{len(target)} chars"})
                else:
                    continue
                if res.ok:
                    ok_count += 1
            except Exception as exc:
                logger.warning("Error ejecutando acción %s(%s) en rutina %s: %s", kind, target, routine.name, exc)
    finally:
        if not state.should_stop:
            if state.is_paused:
                state.set_state(AgentState.PAUSED, "Escucha pausada por el usuario")
            elif prev_state in (AgentState.LISTENING, AgentState.PAUSED):
                state.set_state(prev_state, prev_detail)
            else:
                state.set_state(AgentState.LISTENING, "Esperando activación...")
    return routine.reply or f"Rutina '{routine.name}' completada ({ok_count}/{len(routine.actions)} acciones)."
