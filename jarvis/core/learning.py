"""Bucle local de aprendizaje desde trazas (inspirado en `learning/` de Stanford OpenJarvis).

100% local, cero telemetría externa, cero dependencias pesadas:
- Analiza `data/command_history.jsonl` y `data/traces.jsonl` para aprender qué herramientas
  tienen éxito real para cada intención/palabra clave del usuario en este equipo.
- Penaliza herramientas que fallaron repetidamente en contextos similares.
- Persiste el índice compacto en `data/learning_state.json` de forma atómica y lo usa en
  `_select_relevant_tool_schemas()` para mejorar precisión y velocidad en modelos locales pequeños.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.config import PROJECT_ROOT
from jarvis.core.command_history import load_command_history

logger = logging.getLogger(__name__)

LEARNING_FILE = PROJECT_ROOT / "data" / "learning_state.json"
_LEARNING_LOCK = threading.RLock()
_CACHE_MTIME: float = -1.0
_CACHE_DATA: dict[str, Any] = {"affinities": {}, "tool_stats": {}}
_LAST_REBUILD_TS: float = 0.0
_EVENTS_SINCE_REBUILD: int = 0

_STOPWORDS = frozenset(
    {
        "a", "al", "algo", "ahora", "antes", "aqui", "asi", "bueno", "como", "con", "cual", "cuando",
        "de", "del", "desde", "donde", "el", "ella", "en", "entre", "era", "eres", "es", "esa", "ese",
        "eso", "esta", "estoy", "favor", "fue", "gracias", "hacer", "hasta", "hay", "hola", "la", "las",
        "le", "les", "lo", "los", "mas", "me", "mi", "mis", "mucho", "muy", "necesito", "no", "nos", "o",
        "ok", "para", "pero", "por", "porque", "puede", "puedes", "que", "quien", "quiero", "se", "si",
        "sin", "sobre", "solo", "son", "soy", "su", "sus", "tambien", "te", "tengo", "ti", "todo", "tu",
        "tus", "un", "una", "uno", "unos", "usted", "vale", "vamos", "ya", "yo",
    }
)


def _tokenize(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKD", (text or "").lower())
    norm = "".join(ch for ch in norm if not unicodedata.combining(ch))
    toks = re.findall(r"[a-z0-9_]{3,}", norm)
    return [t for t in toks if t not in _STOPWORDS][:16]


def maybe_rebuild_learning_state(min_events: int = 10, min_interval_sec: float = 60.0) -> None:
    """Reconstruye `learning_state.json` con debounce para evitar reescrituras por cada turno."""
    global _EVENTS_SINCE_REBUILD
    with _LEARNING_LOCK:
        _EVENTS_SINCE_REBUILD += 1
        now = time.monotonic()
        if _EVENTS_SINCE_REBUILD < min_events and (now - _LAST_REBUILD_TS) < min_interval_sec:
            return
        _EVENTS_SINCE_REBUILD = 0
    rebuild_learning_state()


def rebuild_learning_state(limit: int = 500) -> dict[str, Any]:
    """Reconstruye `data/learning_state.json` desde el historial local de ejecuciones."""
    global _CACHE_MTIME, _CACHE_DATA, _LAST_REBUILD_TS
    events = load_command_history(limit=limit)
    token_stats: dict[str, dict[str, list[int]]] = {}
    tool_totals: dict[str, list[int]] = {}

    for ev in events:
        tool = str(ev.get("tool") or "").strip()
        if not tool or tool in ("fast_action", "memoria_profunda"):
            continue
        ok = 1 if ev.get("ok") else 0
        tt = tool_totals.setdefault(tool, [0, 0])
        tt[0] += ok
        tt[1] += 1 - ok
        for tok in set(_tokenize(str(ev.get("query") or ""))):
            m = token_stats.setdefault(tok, {})
            pair = m.setdefault(tool, [0, 0])
            pair[0] += ok
            pair[1] += 1 - ok

    # Filtrar ruido y conservar solo afinidades útiles (éxito neto positivo o >=2 ejecuciones)
    compact_affinities: dict[str, dict[str, float]] = {}
    for tok, tools_map in token_stats.items():
        scored: dict[str, float] = {}
        for tool, (ok_n, fail_n) in tools_map.items():
            total = ok_n + fail_n
            if total == 0:
                continue
            # Puntaje Bayesian suavizado (evita sobreajustar con 1 sola muestra)
            rate = (ok_n + 0.5) / (total + 1.5)
            conf = math.log1p(total)
            score = round((rate - 0.35) * conf, 3)
            if score > 0.12 and ok_n >= 1:
                scored[tool] = score
        if scored:
            top = sorted(scored.items(), key=lambda kv: kv[1], reverse=True)[:5]
            compact_affinities[tok] = dict(top)

    state = {
        "version": 1,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "events_analyzed": len(events),
        "tool_stats": {k: {"ok": v[0], "fail": v[1]} for k, v in tool_totals.items()},
        "affinities": compact_affinities,
    }
    try:
        with _LEARNING_LOCK:
            LEARNING_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = LEARNING_FILE.with_name(f"{LEARNING_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, LEARNING_FILE)
            _CACHE_DATA = state
            _CACHE_MTIME = LEARNING_FILE.stat().st_mtime
            _LAST_REBUILD_TS = time.monotonic()
    except Exception as exc:
        logger.debug("No se pudo guardar learning_state.json: %s", exc)
    return state


def load_learning_state() -> dict[str, Any]:
    global _CACHE_MTIME, _CACHE_DATA
    if not LEARNING_FILE.exists():
        return rebuild_learning_state()
    try:
        with _LEARNING_LOCK:
            mtime = LEARNING_FILE.stat().st_mtime
            if mtime == _CACHE_MTIME and _CACHE_DATA:
                return _CACHE_DATA
            data = json.loads(LEARNING_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _CACHE_DATA = data
                _CACHE_MTIME = mtime
                return data
            return {"affinities": {}, "tool_stats": {}}
    except Exception:
        return {"affinities": {}, "tool_stats": {}}


def suggest_tools_for_query(
    query: str,
    available_names: set[str],
    max_extra: int = 3,
    min_score: float = 0.25,
) -> list[str]:
    """Sugiere herramientas adicionales que históricamente han tenido éxito para consultas similares."""
    toks = _tokenize(query)
    if not toks or max_extra <= 0:
        return []
    state = load_learning_state()
    aff = state.get("affinities") or {}
    if not isinstance(aff, dict) or not aff:
        return []

    scores: dict[str, float] = {}
    for tok in set(toks):
        row = aff.get(tok)
        if not isinstance(row, dict):
            continue
        for tool_name, sc in row.items():
            if tool_name in available_names:
                scores[tool_name] = scores.get(tool_name, 0.0) + float(sc)

    ranked = [(t, s) for t, s in scores.items() if s >= min_score]
    ranked.sort(key=lambda kv: kv[1], reverse=True)
    return [t for t, _ in ranked[:max_extra]]


def get_learning_summary() -> dict[str, Any]:
    """Resumen compacto para Studio / Centro de Ayuda."""
    state = load_learning_state()
    stats = state.get("tool_stats") or {}
    best = sorted(
        (
            (name, int(v.get("ok", 0)), int(v.get("fail", 0)))
            for name, v in stats.items()
            if isinstance(v, dict)
        ),
        key=lambda x: x[1],
        reverse=True,
    )[:8]
    return {
        "updated_at": state.get("updated_at", ""),
        "events_analyzed": int(state.get("events_analyzed", 0)),
        "learned_keywords": len(state.get("affinities") or {}),
        "top_tools": [{"tool": n, "ok": ok, "fail": fl} for n, ok, fl in best],
    }
