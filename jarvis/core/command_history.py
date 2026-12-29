"""Historial estructurado y exportable de comandos ejecutados y errores (data/command_history.jsonl)."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config import PROJECT_ROOT
from jarvis.core.redact import redact_secrets

logger = logging.getLogger(__name__)

HISTORY_FILE = PROJECT_ROOT / "data" / "command_history.jsonl"
MAX_ENTRIES = 300


def record_command_event(
    user_query: str,
    tool_name: str,
    ok: bool,
    args_preview: str = "",
    output_preview: str = "",
) -> None:
    """Agrega una ejecución de herramienta/rutina al historial JSONL."""
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "query": redact_secrets(user_query or "")[:180],
            "tool": tool_name,
            "ok": bool(ok),
            "args": redact_secrets(args_preview or "")[:200],
            "output": redact_secrets(output_preview or "")[:360],
        }
        with HISTORY_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.debug("No se pudo guardar historial de comandos: %s", exc)


def load_command_history(limit: int = 200) -> list[dict[str, Any]]:
    """Carga el historial saltando líneas truncadas/corruptas y preservando orden estable en empates de timestamp (#525)."""
    if not HISTORY_FILE.exists():
        return []
    try:
        lines = HISTORY_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        parsed: list[tuple[str, int, dict[str, Any]]] = []
        for idx, ln in enumerate(lines[-max(1, limit * 2) :]):
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            parsed.append((str(obj.get("ts") or ""), idx, obj))
        parsed.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [it[2] for it in parsed[:limit]]
    except Exception:
        return []


def clear_command_history() -> None:
    try:
        if HISTORY_FILE.exists():
            HISTORY_FILE.unlink()
    except Exception:
        pass
