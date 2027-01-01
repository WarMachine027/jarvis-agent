"""Benchmark local de modelos (Inteligencia por Watt / tok/s / TTFT) y Minero de Patrones de Uso.

Inspirado en `bench/` y `traces/analyzer.py` de Stanford OpenJarvis:
- Evalúa modelos locales en el propio PC del usuario (sin enviar nada a servidores externos).
- Mide TTFT (tiempo al primer token), tokens/segundo, latencia total, energía (Wh) y precisión de tool-calling.
- Analiza `data/command_history.jsonl` localmente para descubrir acciones repetidas y sugerir Rutinas en 1 clic.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from typing import Any, Callable, Optional

import httpx

from jarvis.core.command_history import load_command_history
from jarvis.core.telemetry import sample_power_watts

BENCH_PROMPT_SPEED = "Explica en 3 frases breves qué es un sistema embebido y da un ejemplo cotidiano."
BENCH_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Abre una aplicación en Windows por su nombre.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    }
]


def benchmark_single_model(
    base_url: str,
    model_name: str,
    timeout_sec: float = 75.0,
) -> dict[str, Any]:
    """Ejecuta micro-benchmark local de velocidad (TTFT + tok/s + Wh) y precisión de llamada a herramienta."""
    import json

    url = f"{base_url.rstrip('/')}/api/chat"
    watts, power_src = sample_power_watts()

    # Detectar si el modelo soporta 'think' para no provocar HTTP 400 en llama3/mistral/gemma3/phi3
    supports_think = False
    try:
        r_show = httpx.post(f"{base_url.rstrip('/')}/api/show", json={"model": model_name}, timeout=3.0)
        if r_show.status_code == 200:
            raw_caps = r_show.json().get("capabilities") or []
            supports_think = "thinking" in {str(c).lower() for c in raw_caps}
    except Exception:
        supports_think = False

    # 1. Prueba de streaming (TTFT + tokens/s)
    t0 = time.monotonic()
    ttft_ms: Optional[float] = None
    chunks = 0
    eval_count = 0
    text_out: list[str] = []
    req_body: dict[str, Any] = {
        "model": model_name,
        "messages": [{"role": "user", "content": BENCH_PROMPT_SPEED}],
        "stream": True,
        "options": {"num_ctx": 2048, "num_predict": 96, "temperature": 0.1},
    }
    if supports_think:
        req_body["think"] = False
    try:
        with httpx.stream(
            "POST",
            url,
            json=req_body,
            timeout=timeout_sec,
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                pkt = json.loads(line)
                tok = (pkt.get("message") or {}).get("content") or ""
                if tok:
                    if ttft_ms is None:
                        ttft_ms = (time.monotonic() - t0) * 1000.0
                    chunks += 1
                    text_out.append(tok)
                if pkt.get("done") and pkt.get("eval_count"):
                    eval_count = int(pkt["eval_count"])
    except Exception as exc:
        return {"model": model_name, "ok": False, "error": str(exc)}

    gen_sec = max(0.05, time.monotonic() - t0)
    tokens = eval_count or max(1, len("".join(text_out)) // 4)
    tps = round(tokens / gen_sec, 1)
    energy_wh = round(watts * (gen_sec / 3600.0), 5)

    # 2. Prueba rápida de Tool Calling
    tool_ok = False
    tc_body: dict[str, Any] = {
        "model": model_name,
        "messages": [{"role": "user", "content": "Abre la aplicación SolidWorks en mi PC."}],
        "tools": BENCH_TOOL_SCHEMA,
        "stream": False,
        "options": {"num_ctx": 2048, "num_predict": 64, "temperature": 0.0},
    }
    if supports_think:
        tc_body["think"] = False
    try:
        r_tc = httpx.post(
            url,
            json=tc_body,
            timeout=timeout_sec,
        )
        if r_tc.status_code == 200:
            msg = r_tc.json().get("message") or {}
            tcs = msg.get("tool_calls") or []
            if tcs:
                fn = (tcs[0].get("function") or {}).get("name", "")
                tool_ok = fn == "open_app"
            elif "open_app" in (msg.get("content") or ""):
                tool_ok = True
    except Exception:
        tool_ok = False

    return {
        "model": model_name,
        "ok": True,
        "ttft_ms": round(ttft_ms or (gen_sec * 1000.0), 1),
        "total_ms": round(gen_sec * 1000.0, 1),
        "tokens": tokens,
        "tokens_per_sec": tps,
        "power_w": watts,
        "power_source": power_src,
        "energy_wh": energy_wh,
        "tokens_per_wh": round(tokens / energy_wh, 1) if energy_wh > 0 else 0.0,
        "tool_calling_ok": tool_ok,
    }


def run_local_benchmark(
    base_url: str,
    models: list[str],
    progress_cb: Optional[Callable[[str], None]] = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for idx, m in enumerate(models, start=1):
        if progress_cb:
            progress_cb(f"Evaluando modelo {idx}/{len(models)}: {m}...")
        results.append(benchmark_single_model(base_url, m))
    return results


def mine_routine_suggestions(min_occurrences: int = 2, history_limit: int = 250) -> list[dict[str, Any]]:
    """Descubre patrones repetidos en el historial local del usuario para convertirlos en Rutinas de 1 clic."""
    entries = load_command_history(limit=history_limit)
    if not entries:
        return []

    phrase_counter: Counter[str] = Counter()
    phrase_tool: dict[str, tuple[str, str]] = {}

    for e in entries:
        if not e.get("ok"):
            continue
        q = re.sub(r"\s+", " ", str(e.get("query") or "").strip().lower())
        tool = str(e.get("tool") or "").strip()
        args = str(e.get("args") or "")
        if len(q) < 4 or len(q) > 80 or tool in ("memoria_profunda", "remember_fact"):
            continue
        phrase_counter[q] += 1
        phrase_tool.setdefault(q, (tool, args))

    suggestions: list[dict[str, Any]] = []
    for phrase, cnt in phrase_counter.most_common(12):
        if cnt < min_occurrences:
            continue
        tool, args = phrase_tool.get(phrase, ("", ""))
        suggested_action = ""
        if tool == "open_app":
            m = re.search(r"app_name['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]", args)
            if m:
                suggested_action = f"open_app:{m.group(1)}"
        elif tool in ("open_in_my_edge", "open_url"):
            m = re.search(r"(https?://[^\s'\"}]+)", args)
            if m:
                suggested_action = f"open_url:{m.group(1)}"
        elif tool == "release_vram":
            suggested_action = "release_vram"

        suggestions.append(
            {
                "phrase": phrase,
                "count": cnt,
                "tool": tool,
                "suggested_action": suggested_action or f"open_app:{phrase}",
            }
        )
    return suggestions
