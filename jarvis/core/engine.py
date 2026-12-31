"""Detección automática de hardware y cliente multi-backend compatible con OpenAI.

Permite que Asistente de IA Local ejecute:
- `ollama` (predeterminado, 100% local)
- `openai_compat` (llama.cpp, LM Studio, vLLM, SGLang, NVIDIA NIM, OpenRouter, etc.)
- `hybrid` (usa OpenAI-compatible cuando está activo y cae automáticamente a Ollama local si falla o se alcanza un límite de cuota)

Además detecta con precisión si el equipo es portátil CPU (ej. i5-1345U) o escritorio GPU (ej. RTX 5070 12 GB).
"""

from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)


@dataclass
class HardwareProfile:
    tier: str  # "laptop_cpu" | "desktop_gpu_mid" | "desktop_gpu_high"
    label: str
    cpu_name: str
    cpu_cores: int
    ram_gb: float
    has_nvidia_gpu: bool
    gpu_name: str
    vram_gb: float
    recommended_num_ctx: int
    recommended_num_predict: int
    recommended_keep_alive: str
    recommended_think: bool
    recommended_stt_beam: int
    recommended_models: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _get_ram_gb() -> float:
    try:
        import psutil  # type: ignore

        return round(psutil.virtual_memory().total / (1024**3), 1)
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"],
            text=True,
            timeout=4,
            creationflags=0x08000000,
        ).strip()
        return round(int(out) / (1024**3), 1)
    except Exception:
        return 16.0


def _get_cpu_name() -> str:
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)"],
            text=True,
            timeout=4,
            creationflags=0x08000000,
        ).strip()
        if out:
            return out
    except Exception:
        pass
    return platform.processor() or "CPU x64"


def _detect_nvidia_gpu() -> tuple[bool, str, float]:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
            creationflags=0x08000000,
        ).strip()
        if out:
            first = out.splitlines()[0]
            parts = [p.strip() for p in first.split(",")]
            name = parts[0]
            vram_mb = float(parts[1]) if len(parts) > 1 else 0.0
            return True, name, round(vram_mb / 1024.0, 1)
    except Exception:
        pass
    return False, "", 0.0


def detect_hardware_profile() -> HardwareProfile:
    """Detecta CPU/RAM/GPU NVIDIA y recomienda los parámetros óptimos para este equipo."""
    cpu_name = _get_cpu_name()
    cpu_cores = os.cpu_count() or 4
    ram_gb = _get_ram_gb()
    has_gpu, gpu_name, vram_gb = _detect_nvidia_gpu()

    if has_gpu and vram_gb >= 10.5:
        return HardwareProfile(
            tier="desktop_gpu_high",
            label=f"Escritorio GPU Alta ({gpu_name} · {vram_gb:.0f} GB VRAM)",
            cpu_name=cpu_name,
            cpu_cores=cpu_cores,
            ram_gb=ram_gb,
            has_nvidia_gpu=True,
            gpu_name=gpu_name,
            vram_gb=vram_gb,
            recommended_num_ctx=12288,
            recommended_num_predict=1024,
            recommended_keep_alive="90s",
            recommended_think=True,
            recommended_stt_beam=3,
            recommended_models=["gemma4:12b", "gemma4:e4b", "qwen3:14b", "qwen3-vl:8b"],
        )
    if has_gpu and vram_gb >= 5.0:
        return HardwareProfile(
            tier="desktop_gpu_mid",
            label=f"GPU Media ({gpu_name} · {vram_gb:.0f} GB VRAM)",
            cpu_name=cpu_name,
            cpu_cores=cpu_cores,
            ram_gb=ram_gb,
            has_nvidia_gpu=True,
            gpu_name=gpu_name,
            vram_gb=vram_gb,
            recommended_num_ctx=8192,
            recommended_num_predict=768,
            recommended_keep_alive="90s",
            recommended_think=True,
            recommended_stt_beam=2,
            recommended_models=["gemma4:e4b", "qwen3:4b", "qwen3-vl:4b", "gemma4:e2b"],
        )
    return HardwareProfile(
        tier="laptop_cpu",
        label=f"Portátil CPU ({cpu_cores} hilos · {ram_gb:.0f} GB RAM)",
        cpu_name=cpu_name,
        cpu_cores=cpu_cores,
        ram_gb=ram_gb,
        has_nvidia_gpu=False,
        gpu_name="Integrada / Sin NVIDIA",
        vram_gb=0.0,
        recommended_num_ctx=4096,
        recommended_num_predict=384,
        recommended_keep_alive="25m",
        recommended_think=False,
        recommended_stt_beam=1,
        recommended_models=["qwen3:1.7b", "gemma4:e2b", "qwen3:4b"],
    )


def is_local_url(base_url: str) -> bool:
    host = (urlparse(base_url or "").hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _convert_messages_to_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convierte mensajes estilo Ollama (images base64, tool_calls) al esquema OpenAI /v1/chat/completions."""
    converted: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role", "user")
        if role == "tool":
            converted.append(
                {
                    "role": "tool",
                    "tool_call_id": m.get("tool_call_id") or m.get("tool_name") or "call_0",
                    "content": str(m.get("content") or ""),
                }
            )
            continue

        msg: dict[str, Any] = {"role": role}
        imgs = m.get("images") or []
        if imgs and role == "user":
            parts: list[dict[str, Any]] = [{"type": "text", "text": str(m.get("content") or "")}]
            for b64 in imgs:
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    }
                )
            msg["content"] = parts
        else:
            msg["content"] = m.get("content") or ""

        if m.get("tool_calls"):
            oai_tcs = []
            for idx, tc in enumerate(m["tool_calls"]):
                fn = tc.get("function") or {}
                args = fn.get("arguments") or {}
                if not isinstance(args, str):
                    args = json.dumps(args, ensure_ascii=False)
                oai_tcs.append(
                    {
                        "id": tc.get("id") or f"call_{idx}",
                        "type": "function",
                        "function": {"name": fn.get("name", ""), "arguments": args},
                    }
                )
            msg["tool_calls"] = oai_tcs
        converted.append(msg)
    return converted


class OpenAICompatClient:
    """Cliente HTTP puro para servidores compatibles con OpenAI (llama.cpp, LM Studio, vLLM, NIM, OpenRouter)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key_env: str = "JARVIS_OPENAI_API_KEY",
        timeout_seconds: int = 90,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.model = (model or "").strip()
        self.api_key_env = (api_key_env or "JARVIS_OPENAI_API_KEY").strip()
        self.timeout_seconds = max(10, int(timeout_seconds))

    def _headers(self) -> dict[str, str]:
        hdrs = {"Content-Type": "application/json"}
        key = os.environ.get(self.api_key_env, "").strip()
        if key:
            hdrs["Authorization"] = f"Bearer {key}"
        return hdrs

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    @property
    def is_local(self) -> bool:
        return is_local_url(self.base_url)

    def _endpoint(self, suffix: str) -> str:
        base = self.base_url
        if base.endswith("/v1"):
            return f"{base}{suffix}"
        return f"{base}/v1{suffix}"

    def ping(self, timeout: Optional[float] = None) -> tuple[bool, list[str], str]:
        if not self.base_url:
            return False, [], "URL no configurada"
        # OpenUltron #530: dar 10 s de conexión a proveedores en internet en vez de 2–3 s para evitar fallos espurios
        eff_timeout = float(timeout) if timeout is not None else (3.0 if self.is_local else 10.0)
        try:
            r = httpx.get(self._endpoint("/models"), headers=self._headers(), timeout=eff_timeout)
            r.raise_for_status()
            data = r.json()
            ids = [str(m.get("id", "")) for m in (data.get("data") or []) if m.get("id")]
            return True, ids, ""
        except Exception as exc:
            return False, [], str(exc)

    def _http_timeout(self) -> httpx.Timeout:
        connect_s = 4.0 if self.is_local else 10.0
        return httpx.Timeout(timeout=float(self.timeout_seconds), connect=connect_s)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: float = 0.15,
        max_tokens: int = 1024,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[Any] = None,
    ) -> dict[str, Any]:
        """Ejecuta /v1/chat/completions (con streaming SSE si se pasa on_token)."""
        if not self.is_configured:
            raise RuntimeError("Backend OpenAI-compatible no configurado (falta URL o modelo).")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": _convert_messages_to_openai(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": on_token is not None,
        }
        if tools:
            payload["tools"] = tools

        t0 = time.monotonic()
        url = self._endpoint("/chat/completions")

        if on_token is None:
            r = httpx.post(url, headers=self._headers(), json=payload, timeout=self._http_timeout())
            r.raise_for_status()
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            usage = data.get("usage") or {}
            return {
                "content": (msg.get("content") or "").strip(),
                "thinking": (msg.get("reasoning_content") or "").strip(),
                "tool_calls": msg.get("tool_calls") or [],
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "latency_ms": (time.monotonic() - t0) * 1000.0,
            }

        # Streaming SSE
        content_parts: list[str] = []
        think_parts: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        prompt_tokens = 0
        completion_tokens = 0

        with httpx.stream("POST", url, headers=self._headers(), json=payload, timeout=self._http_timeout()) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if cancel_event is not None and cancel_event.is_set():
                    break
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                if chunk.get("usage"):
                    prompt_tokens = int(chunk["usage"].get("prompt_tokens") or prompt_tokens)
                    completion_tokens = int(chunk["usage"].get("completion_tokens") or completion_tokens)
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                r_tok = delta.get("reasoning_content") or ""
                if r_tok:
                    think_parts.append(r_tok)
                c_tok = delta.get("content") or ""
                if c_tok:
                    content_parts.append(c_tok)
                    completion_tokens += 1
                    try:
                        on_token(c_tok)
                    except Exception:
                        pass
                for tc_d in delta.get("tool_calls") or []:
                    idx = int(tc_d.get("index") or 0)
                    slot = tc_acc.setdefault(idx, {"id": tc_d.get("id") or f"call_{idx}", "function": {"name": "", "arguments": ""}})
                    if tc_d.get("id"):
                        slot["id"] = tc_d["id"]
                    fn_d = tc_d.get("function") or {}
                    if fn_d.get("name"):
                        slot["function"]["name"] += fn_d["name"]
                    if fn_d.get("arguments"):
                        slot["function"]["arguments"] += fn_d["arguments"]

        return {
            "content": "".join(content_parts).strip(),
            "thinking": "".join(think_parts).strip(),
            "tool_calls": [tc_acc[k] for k in sorted(tc_acc)],
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "latency_ms": (time.monotonic() - t0) * 1000.0,
        }
