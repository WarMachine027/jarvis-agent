"""Telemetría local de rendimiento, tokens, energía (Wh) y ahorro estimado frente a la nube.

Inspirado en el módulo telemetry/ de Stanford OpenJarvis:
- Persiste trazas redactadas (sin secretos) en `data/traces.jsonl`.
- Usa `nvidia-smi` en GPUs NVIDIA (ej. RTX 5070) y estimación TDP segura en portátiles solo CPU.
- Calcula el ahorro estimado en USD comparado con tarifas típicas de APIs cloud.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from jarvis.config import PROJECT_ROOT
from jarvis.core.redact import redact_secrets

logger = logging.getLogger(__name__)

TRACES_FILE = PROJECT_ROOT / "data" / "traces.jsonl"
MAX_TRACES = 600
_TRACES_LOCK = threading.RLock()
_NVIDIA_SMI_MISSING = False


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _parse_ts_epoch(raw_ts: Any) -> float:
    s = str(raw_ts or "").strip()
    if not s:
        return 0.0
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.year < 2000 or dt.year > 2100:
            return 0.0
        return dt.timestamp()
    except Exception:
        return 0.0

# Referencia conservadora (USD por 1M de tokens) de un asistente cloud estándar (input / output)
CLOUD_REF_INPUT_PER_M = 2.50
CLOUD_REF_OUTPUT_PER_M = 10.00
# Tarifa eléctrica promedio estimada (USD por kWh)
ELECTRICITY_USD_PER_KWH = 0.16
# Cache corta para no spammear nvidia-smi en cada token
_GPU_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def sample_power_watts(has_nvidia_gpu: Optional[bool] = None) -> tuple[float, str]:
    """Obtiene consumo estimado en Watts (GPU real vía nvidia-smi o TDP estimado en CPU)."""
    global _NVIDIA_SMI_MISSING
    now = time.monotonic()
    cached = _GPU_CACHE.get("data")
    if cached is not None and (now - float(_GPU_CACHE.get("ts", 0.0))) < 5.0:
        return cached

    # Intentar nvidia-smi primero (solo si no se indicó explícitamente que no hay GPU ni faltó antes)
    if has_nvidia_gpu is not False and not _NVIDIA_SMI_MISSING:
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits"],
                text=True,
                timeout=2,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
            ).strip()
            first = out.splitlines()[0].strip() if out else ""
            watts = float(first)
            if watts >= 0.0:
                res = (round(watts, 1), "nvidia-smi")
                _GPU_CACHE["ts"] = now
                _GPU_CACHE["data"] = res
                return res
        except FileNotFoundError:
            _NVIDIA_SMI_MISSING = True
        except Exception:
            pass

    # Respaldo portátil CPU (i5-1345U y similares: ~18 W de paquete activo en inferencia)
    res = (18.0, "cpu-tdp-est")
    _GPU_CACHE["ts"] = now
    _GPU_CACHE["data"] = res
    return res


def estimate_cloud_cost_usd(prompt_tokens: int, completion_tokens: int) -> float:
    return (
        max(0, prompt_tokens) * CLOUD_REF_INPUT_PER_M
        + max(0, completion_tokens) * CLOUD_REF_OUTPUT_PER_M
    ) / 1_000_000.0


def record_trace(
    *,
    model: str,
    backend: str,
    latency_ms: float,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    tools_used: Optional[list[str]] = None,
    ok: bool = True,
    fast_path: bool = False,
    query_preview: str = "",
    has_nvidia_gpu: Optional[bool] = None,
) -> dict[str, Any]:
    """Registra una traza de inferencia/ejecución redactada en `data/traces.jsonl`."""
    lat_ms = max(0.0, float(latency_ms))
    p_tok = max(0, int(prompt_tokens))
    c_tok = max(0, int(completion_tokens))
    tps = round(c_tok / (lat_ms / 1000.0), 1) if (lat_ms > 20 and c_tok > 0) else 0.0
    watts, power_src = sample_power_watts(has_nvidia_gpu=has_nvidia_gpu)
    energy_wh = round(watts * (lat_ms / 3_600_000.0), 6) if not fast_path else 0.0
    cloud_usd = round(estimate_cloud_cost_usd(p_tok, c_tok), 6)
    is_local = backend in ("ollama", "fast_path", "routine", "openai_compat_local")
    saved_usd = round(max(0.0, cloud_usd - (energy_wh / 1000.0) * ELECTRICITY_USD_PER_KWH), 6) if is_local else 0.0

    entry = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "model": model or "unknown",
        "backend": backend or "ollama",
        "latency_ms": round(lat_ms, 1),
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "tokens_per_sec": tps,
        "power_w": watts,
        "power_source": power_src,
        "energy_wh": energy_wh,
        "cost_saved_usd": saved_usd,
        "tools_used": list(tools_used or [])[:12],
        "ok": bool(ok),
        "fast_path": bool(fast_path),
        "query": redact_secrets(query_preview or "")[:120],
    }

    try:
        with _TRACES_LOCK:
            TRACES_FILE.parent.mkdir(parents=True, exist_ok=True)
            with TRACES_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if TRACES_FILE.stat().st_size > 800_000:
                compact_traces_file(MAX_TRACES)
    except Exception as exc:
        logger.debug("No se pudo guardar traza de telemetría: %s", exc)
    return entry


def load_traces(limit: int = MAX_TRACES) -> list[dict[str, Any]]:
    """Carga trazas tolerando líneas truncadas y timestamps corruptos (#499/#525)."""
    if not TRACES_FILE.exists():
        return []
    try:
        with _TRACES_LOCK:
            lines = TRACES_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        parsed: list[tuple[float, int, dict[str, Any]]] = []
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
            parsed.append((_parse_ts_epoch(obj.get("ts")), idx, obj))
        # Orden estable descendente por (epoch válido, índice original)
        parsed.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [it[2] for it in parsed[:limit]]
    except Exception:
        return []


def compact_traces_file(max_keep: int = MAX_TRACES) -> None:
    """Compacta traces.jsonl de forma atómica eliminando líneas corruptas y exceso antiguo."""
    if not TRACES_FILE.exists():
        return
    try:
        with _TRACES_LOCK:
            rows = list(reversed(load_traces(limit=max_keep)))
            tmp = TRACES_FILE.with_name(f"{TRACES_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""), encoding="utf-8")
            os.replace(tmp, TRACES_FILE)
    except Exception:
        pass


def get_telemetry_summary(limit: int = MAX_TRACES) -> dict[str, Any]:
    """Agrega estadísticas de latencia, velocidad, energía y ahorro frente a APIs cloud."""
    traces = load_traces(limit=limit)
    if not traces:
        return {
            "turns": 0,
            "ok_rate_pct": 100.0,
            "fast_path_pct": 0.0,
            "avg_latency_ms": 0.0,
            "avg_tokens_per_sec": 0.0,
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
            "total_energy_wh": 0.0,
            "total_saved_usd": 0.0,
            "last_model": "",
            "last_backend": "",
            "power_source": sample_power_watts()[1],
            "backends": {},
        }

    turns = len(traces)
    ok_cnt = sum(1 for t in traces if t.get("ok"))
    fp_cnt = sum(1 for t in traces if t.get("fast_path"))
    llm_latencies = [_safe_float(t.get("latency_ms", 0)) for t in traces if not t.get("fast_path")]
    all_latencies = [_safe_float(t.get("latency_ms", 0)) for t in traces]
    tps_vals = [_safe_float(t.get("tokens_per_sec", 0)) for t in traces if _safe_float(t.get("tokens_per_sec", 0)) > 0]
    p_tok = sum(_safe_int(t.get("prompt_tokens", 0)) for t in traces)
    c_tok = sum(_safe_int(t.get("completion_tokens", 0)) for t in traces)
    energy = sum(_safe_float(t.get("energy_wh", 0)) for t in traces)
    saved = sum(_safe_float(t.get("cost_saved_usd", 0)) for t in traces)
    backends: dict[str, int] = {}
    for t in traces:
        b = str(t.get("backend") or "ollama")
        backends[b] = backends.get(b, 0) + 1

    return {
        "turns": turns,
        "ok_rate_pct": round(100.0 * ok_cnt / turns, 1),
        "fast_path_pct": round(100.0 * fp_cnt / turns, 1),
        "avg_latency_ms": round(sum(all_latencies) / turns, 1),
        "avg_llm_latency_ms": round(sum(llm_latencies) / len(llm_latencies), 1) if llm_latencies else 0.0,
        "avg_tokens_per_sec": round(sum(tps_vals) / len(tps_vals), 1) if tps_vals else 0.0,
        "total_prompt_tokens": p_tok,
        "total_completion_tokens": c_tok,
        "total_energy_wh": round(energy, 4),
        "total_saved_usd": round(saved, 4),
        "last_model": str(traces[0].get("model") or ""),
        "last_backend": str(traces[0].get("backend") or ""),
        "power_source": str(traces[0].get("power_source") or "cpu-tdp-est"),
        "backends": backends,
    }


def clear_traces() -> None:
    try:
        if TRACES_FILE.exists():
            TRACES_FILE.unlink()
    except Exception:
        pass
