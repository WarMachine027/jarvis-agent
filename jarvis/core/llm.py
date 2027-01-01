"""Cliente local para Ollama optimizado para Gemma 4 (tool calling nativo y visión)."""

from __future__ import annotations

import ast
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx
import ollama

from jarvis.config import EngineConfig, LLMConfig
from jarvis.core.engine import OpenAICompatClient, classify_llm_error
from jarvis.core.model_catalog import MODEL_CATALOG

logger = logging.getLogger(__name__)


@dataclass
class ModelCapabilities:
    tools: bool = True
    vision: bool = False
    thinking: bool = False
    audio: bool = False
    raw: list[str] = field(default_factory=list)
    source: str = "ollama"  # "ollama" | "catalog" | "default"

    def badge_summary(self) -> str:
        parts = []
        parts.append("🛠 Tools" if self.tools else "💬 Solo Chat")
        if self.vision:
            parts.append("👁 Visión")
        if self.thinking:
            parts.append("🧠 Think")
        return " · ".join(parts)


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str = ""
    thinking: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    backend: str = "ollama"
    model_used: str = ""


class LocalLLMClient:
    """Wrapper multi-backend: Ollama local por defecto + OpenAI-compatible/híbrido opcional con respaldo local."""

    def __init__(self, config: LLMConfig, engine_config: Optional[EngineConfig] = None) -> None:
        self.config = config
        self.engine_config: EngineConfig = engine_config or EngineConfig()
        self.client = ollama.Client(host=config.base_url, timeout=config.timeout_seconds)
        self._caps_cache: dict[str, ModelCapabilities] = {}

    def _build_openai_compat(self) -> Optional[OpenAICompatClient]:
        ec = self.engine_config
        if ec.mode not in ("hybrid", "openai_compat"):
            return None
        if not ec.openai_base_url or not ec.openai_model:
            return None
        return OpenAICompatClient(
            base_url=ec.openai_base_url,
            model=ec.openai_model,
            api_key_env=ec.openai_api_key_env,
            timeout_seconds=self.config.timeout_seconds,
        )

    def _parse_oai_response(self, data: dict[str, Any], oai: OpenAICompatClient) -> LLMResponse:
        parsed_calls: list[ToolCallRequest] = []
        for idx, tc in enumerate(data.get("tool_calls") or []):
            fn = tc.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"raw": args}
            if not isinstance(args, dict):
                args = {}
            if fn.get("name"):
                parsed_calls.append(
                    ToolCallRequest(
                        id=tc.get("id") or f"call_{idx}",
                        name=fn["name"],
                        arguments=args,
                    )
                )
        backend_tag = "openai_compat_local" if oai.is_local else "openai_compat_cloud"
        return LLMResponse(
            content=str(data.get("content") or "").strip(),
            thinking=str(data.get("thinking") or "").strip(),
            tool_calls=parsed_calls,
            prompt_tokens=int(data.get("prompt_tokens") or 0),
            completion_tokens=int(data.get("completion_tokens") or 0),
            latency_ms=float(data.get("latency_ms") or 0.0),
            backend=backend_tag,
            model_used=oai.model,
        )

    def is_server_running(self) -> bool:
        try:
            r = httpx.get(f"{self.config.base_url}/api/tags", timeout=3.0)
            return r.status_code == 200
        except Exception:
            return False

    def ensure_server_running(self, wait_seconds: float = 15.0) -> bool:
        """Verifica que Ollama esté activo localmente; si ya hay proceso ollama.exe ocupado no lanza duplicados (OpenJarvis #1567)."""
        if self.is_server_running():
            return True

        # OpenJarvis #1567: en portátiles lentos/saturados /api/tags puede tardar >3s mientras ollama.exe sigue cargando;
        # verificar si ollama.exe ya existe antes de lanzar un segundo servidor.
        already_running = False
        try:
            import psutil
            for proc in psutil.process_iter(["name"]):
                if (proc.info.get("name") or "").lower() == "ollama.exe":
                    already_running = True
                    break
        except Exception:
            pass

        if not already_running:
            ollama_bin = shutil.which("ollama")
            if not ollama_bin:
                candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
                if candidate.exists():
                    ollama_bin = str(candidate)

            if not ollama_bin:
                logger.error("No se encontró el ejecutable de Ollama en el sistema.")
                return False

            logger.info("Iniciando servidor local Ollama en segundo plano...")
            from jarvis.core.win_hidden import hidden_subprocess_kwargs

            subprocess.Popen(
                [ollama_bin, "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **hidden_subprocess_kwargs(),
            )
        else:
            logger.info("Proceso ollama.exe ya activo pero lento al responder; esperando salud sin duplicar servidor...")

        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self.is_server_running():
                logger.info("Servidor Ollama listo en %s", self.config.base_url)
                return True
            time.sleep(0.5)
        return False

    def has_model(self, model_name: Optional[str] = None) -> bool:
        target = model_name or self.config.model
        try:
            models = self.client.list()
            names = [m.model for m in getattr(models, "models", [])]
            return any(n == target or n.startswith(f"{target}:") for n in names)
        except Exception as exc:
            logger.error("Error listando modelos Ollama: %s", exc)
            return False

    def list_models(self) -> list[dict[str, Any]]:
        """Devuelve la lista de modelos instalados en el servidor local Ollama."""
        try:
            r = httpx.get(f"{self.config.base_url}/api/tags", timeout=12.0)
            r.raise_for_status()
            data = r.json()
            result: list[dict[str, Any]] = []
            for m in data.get("models", []):
                size_bytes = m.get("size") or 0
                result.append(
                    {
                        "name": m.get("name", ""),
                        "size_gb": round(size_bytes / (1024**3), 2) if size_bytes else 0.0,
                        "modified_at": m.get("modified_at", ""),
                    }
                )
            return result
        except Exception as exc:
            logger.warning("No se pudo listar modelos Ollama: %s", exc)
            return []

    def get_running_models(self) -> list[dict[str, Any]]:
        """Consulta qué modelos están actualmente cargados en VRAM (/api/ps)."""
        try:
            r = httpx.get(f"{self.config.base_url}/api/ps", timeout=4.0)
            r.raise_for_status()
            data = r.json()
            result: list[dict[str, Any]] = []
            for m in data.get("models", []):
                vram_bytes = m.get("size_vram") or 0
                result.append(
                    {
                        "name": m.get("name", ""),
                        "vram_gb": round(vram_bytes / (1024**3), 2) if vram_bytes else 0.0,
                        "expires_at": m.get("expires_at", ""),
                    }
                )
            return result
        except Exception:
            return []

    def reload_client(self) -> None:
        """Recrea el cliente HTTP de Ollama con la configuración actual."""
        self.client = ollama.Client(host=self.config.base_url, timeout=self.config.timeout_seconds)

    def set_model(self, model_name: str) -> None:
        self.config.model = model_name.strip()

    def get_capabilities(self, model_name: Optional[str] = None, refresh: bool = False) -> ModelCapabilities:
        """Detecta las capacidades reales del modelo vía Ollama (/api/show) con respaldo en MODEL_CATALOG."""
        target = (model_name or self.config.model).strip()
        if not target:
            return ModelCapabilities()
        if not refresh and target in self._caps_cache:
            cached = self._caps_cache[target]
            if cached.source == "ollama":
                return cached
            ts_map = getattr(self, "_caps_fallback_ts", None)
            if ts_map and (time.monotonic() - ts_map.get(target, 0.0)) < 15.0:
                return cached

        # 1. Consultar /api/show en el servidor Ollama local
        try:
            r = httpx.post(
                f"{self.config.base_url}/api/show",
                json={"model": target},
                timeout=3.5,
            )
            if r.status_code == 200:
                data = r.json()
                raw_caps = data.get("capabilities")
                if isinstance(raw_caps, list) and raw_caps:
                    caps_set = {str(c).lower() for c in raw_caps}
                    caps = ModelCapabilities(
                        tools="tools" in caps_set,
                        vision="vision" in caps_set,
                        thinking="thinking" in caps_set,
                        audio="audio" in caps_set,
                        raw=list(raw_caps),
                        source="ollama",
                    )
                    self._caps_cache[target] = caps
                    return caps
        except Exception as exc:
            logger.debug("No se pudo consultar /api/show para %s: %s", target, exc)

        if not hasattr(self, "_caps_fallback_ts"):
            self._caps_fallback_ts: dict[str, float] = {}
        self._caps_fallback_ts[target] = time.monotonic()

        # 2. Respaldo con MODEL_CATALOG (con TTL corto para reintentar /api/show cuando Ollama vuelva)
        base = target.split(":", 1)[0]
        match = next((m for m in MODEL_CATALOG if m.tag == target), None) or next(
            (m for m in MODEL_CATALOG if m.tag.split(":", 1)[0] == base), None
        )
        if match is not None:
            caps = ModelCapabilities(
                tools=bool(match.tools),
                vision=bool(match.vision),
                thinking=bool(match.reasoning),
                audio=False,
                raw=[
                    c
                    for c, ok in (
                        ("completion", True),
                        ("tools", match.tools),
                        ("vision", match.vision),
                        ("thinking", match.reasoning),
                    )
                    if ok
                ],
                source="catalog",
            )
            self._caps_cache[target] = caps
            return caps

        # 3. Valor conservador por defecto (no forzar 'think' para evitar 400 en modelos simples)
        caps = ModelCapabilities(tools=True, vision=False, thinking=False, source="default")
        self._caps_cache[target] = caps
        return caps

    def warmup(self) -> bool:
        """Precalienta el modelo en VRAM/RAM respetando sus capacidades reales."""
        t0 = time.monotonic()
        caps = self.get_capabilities(self.config.model)
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": "ok"}],
            "options": {"num_ctx": self.config.num_ctx, "num_predict": 1},
            "keep_alive": self.config.keep_alive,
            "stream": False,
        }
        if caps.thinking:
            kwargs["think"] = bool(self.config.think)
        try:
            self.client.chat(**kwargs)
            logger.info(
                "Modelo %s precalentado (num_ctx=%d, caps=%s) en %.2fs",
                self.config.model,
                self.config.num_ctx,
                caps.raw or caps.source,
                time.monotonic() - t0,
            )
            return True
        except Exception as exc:
            err_txt = str(exc).lower()
            if "does not support thinking" in err_txt and "think" in kwargs:
                caps.thinking = False
                kwargs.pop("think", None)
                try:
                    self.client.chat(**kwargs)
                    return True
                except Exception as exc2:
                    logger.warning("No se pudo precalentar %s tras reintento: %s", self.config.model, exc2)
                    return False
            logger.warning("No se pudo precalentar %s: %s", self.config.model, exc)
            return False

    def _build_ollama_options(
        self,
        num_ctx: Optional[int] = None,
        temperature: Optional[float] = None,
        num_predict: Optional[int] = None,
    ) -> dict[str, Any]:
        """Construye opciones de muestreo completas para Ollama (OpenJarvis #1588)."""
        opts: dict[str, Any] = {
            "num_ctx": num_ctx or self.config.num_ctx,
            "temperature": self.config.temperature if temperature is None else temperature,
            "num_predict": self.config.num_predict if num_predict is None else int(num_predict),
        }
        top_p = getattr(self.config, "top_p", None)
        if top_p is not None and 0.0 < float(top_p) <= 1.0:
            opts["top_p"] = float(top_p)
        top_k = getattr(self.config, "top_k", None)
        if top_k is not None and int(top_k) > 0:
            opts["top_k"] = int(top_k)
        min_p = getattr(self.config, "min_p", None)
        if min_p is not None and 0.0 <= float(min_p) <= 1.0:
            opts["min_p"] = float(min_p)
        rep_pen = getattr(self.config, "repeat_penalty", None)
        if rep_pen is not None and float(rep_pen) > 0.0:
            opts["repeat_penalty"] = float(rep_pen)
        stop_seqs = getattr(self.config, "stop", None) or []
        if stop_seqs:
            opts["stop"] = [str(s) for s in stop_seqs if s]
        return opts

    def unload_vram(self, model_name: Optional[str] = None) -> bool:
        """Descarga inmediatamente el modelo indicado (o el activo) de la VRAM (0 MB usados)."""
        target = (model_name or self.config.model).strip()
        try:
            self.client.chat(
                model=target,
                messages=[],
                keep_alive=0,
                stream=False,
            )
            logger.info("VRAM liberada: modelo %s descargado de GPU (0 MB).", target)
            return True
        except Exception as exc:
            logger.warning("No se pudo descargar modelo %s de VRAM: %s", target, exc)
            return False

    def unload_all_models(self) -> int:
        """Descarga TODOS los modelos actualmente cargados en VRAM por Ollama."""
        running = self.get_running_models()
        unloaded = 0
        for m in running:
            name = m.get("name", "")
            if name and self.unload_vram(name):
                unloaded += 1
        if not running:
            # Intentar descargar el activo por si acaso
            if self.unload_vram():
                unloaded = 1
        return unloaded

    def pull_model(
        self,
        model_name: str,
        progress_cb=None,
        cancel_event: Optional[threading.Event] = None,
    ) -> bool:
        """Descarga un modelo local en Ollama reportando progreso detallado y permitiendo cancelación instantánea."""
        target = model_name.strip()
        if not target:
            return False
        if cancel_event is not None and cancel_event.is_set():
            if progress_cb is not None:
                progress_cb("Descarga cancelada por el usuario.", None)
            return False

        client = httpx.Client(
            timeout=httpx.Timeout(connect=15.0, read=None, write=15.0, pool=None)
        )
        done_ev = threading.Event()
        watcher: Optional[threading.Thread] = None
        if cancel_event is not None:
            def _watch_cancel() -> None:
                while not done_ev.is_set():
                    if cancel_event.wait(0.2):
                        try:
                            client.close()
                        except Exception:
                            pass
                        return

            watcher = threading.Thread(
                target=_watch_cancel,
                name=f"OllamaPullCancelWatch-{target[:20]}",
                daemon=True,
            )
            watcher.start()

        try:
            url = f"{self.config.base_url.rstrip('/')}/api/pull"
            with client.stream("POST", url, json={"name": target, "stream": True}) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        if progress_cb is not None:
                            progress_cb("Descarga cancelada por el usuario.", None)
                        return False
                    raw = (line or "").strip()
                    if not raw:
                        continue
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    err_txt = chunk.get("error")
                    if err_txt:
                        logger.error("Error de Ollama descargando %s: %s", target, err_txt)
                        if progress_cb is not None:
                            progress_cb(f"Error: {err_txt}", None)
                        return False
                    if progress_cb is not None:
                        status = str(chunk.get("status") or "")
                        total = int(chunk.get("total") or 0)
                        completed = int(chunk.get("completed") or 0)
                        if total > 0:
                            pct = max(0, min(100, int((completed / total) * 100)))
                            comp_gb = completed / (1024**3)
                            tot_gb = total / (1024**3)
                            if tot_gb >= 0.1:
                                detail = f"{status} — {comp_gb:.2f} / {tot_gb:.2f} GB"
                            else:
                                detail = f"{status} — {completed / (1024**2):.1f} / {total / (1024**2):.1f} MB"
                            progress_cb(detail, pct)
                        else:
                            progress_cb(status or "Conectando con Ollama...", None)
            if cancel_event is not None and cancel_event.is_set():
                if progress_cb is not None:
                    progress_cb("Descarga cancelada por el usuario.", None)
                return False
            self._caps_cache.pop(target, None)
            return True
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                logger.info("Descarga cancelada por el usuario: %s", target)
                if progress_cb is not None:
                    progress_cb("Descarga cancelada por el usuario.", None)
                return False
            logger.error("Error descargando modelo %s: %s", target, exc)
            if progress_cb is not None:
                progress_cb(f"Error: {exc}", None)
            return False
        finally:
            done_ev.set()
            try:
                client.close()
            except Exception:
                pass

    def delete_model(self, model_name: str) -> bool:
        """Elimina un modelo descargado localmente en Ollama."""
        target = model_name.strip()
        if not target:
            return False
        try:
            self.client.delete(target)
            self._caps_cache.pop(target, None)
            return True
        except Exception as exc:
            logger.error("Error eliminando modelo %s: %s", target, exc)
            return False

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        num_ctx: Optional[int] = None,
        model_override: Optional[str] = None,
        num_predict_override: Optional[int] = None,
        force_local: bool = False,
    ) -> LLMResponse:
        """Envía una conversación al motor activo (Ollama local o OpenAI-compatible con respaldo local)."""
        eff_model = (model_override or self.config.model).strip()
        eff_predict = self.config.num_predict if num_predict_override is None else int(num_predict_override)
        oai = None if force_local else self._build_openai_compat()
        if oai is not None:
            try:
                data = oai.chat(
                    messages=messages,
                    tools=tools,
                    temperature=self.config.temperature if temperature is None else temperature,
                    max_tokens=eff_predict,
                )
                return self._parse_oai_response(data, oai)
            except Exception as exc:
                if not self.engine_config.fallback_to_local:
                    raise
                logger.warning("Backend '%s' falló (%s); usando respaldo automático Ollama local.", oai.base_url, exc)

        t0 = time.monotonic()
        caps = self.get_capabilities(eff_model)
        options = self._build_ollama_options(num_ctx=num_ctx, temperature=temperature, num_predict=eff_predict)

        if caps.vision:
            safe_messages = messages
        else:
            safe_messages = [{k: v for k, v in m.items() if k != "images"} for m in messages]

        kwargs: dict[str, Any] = {
            "model": eff_model,
            "messages": safe_messages,
            "options": options,
            "keep_alive": self.config.keep_alive,
            "stream": False,
        }
        if caps.thinking:
            kwargs["think"] = bool(self.config.think)
        if tools and caps.tools:
            kwargs["tools"] = tools

        logger.debug(
            "Llamando a Ollama (%s, num_ctx=%d, msgs=%d, tools=%d, caps=%s)",
            eff_model,
            options["num_ctx"],
            len(safe_messages),
            len(kwargs.get("tools") or []),
            caps.badge_summary(),
        )

        response = None
        last_exc: Optional[Exception] = None
        for _attempt in range(4):
            try:
                response = self.client.chat(**kwargs)
                break
            except Exception as exc:
                last_exc = exc
                err_l = str(exc).lower()
                if "does not support thinking" in err_l and "think" in kwargs:
                    logger.warning("Modelo %s no soporta 'thinking'; desactivando parámetro y reintentando.", eff_model)
                    caps.thinking = False
                    kwargs.pop("think", None)
                    continue
                if "does not support tools" in err_l and "tools" in kwargs:
                    logger.warning("Modelo %s no soporta 'tools'; cambiando a modo solo chat y reintentando.", eff_model)
                    caps.tools = False
                    kwargs.pop("tools", None)
                    continue
                if ("image" in err_l or "vision" in err_l) and ("does not support" in err_l or "missing" in err_l):
                    if any(m.get("images") for m in kwargs["messages"]):
                        logger.warning("Modelo %s no soporta visión; omitiendo imágenes y reintentando.", eff_model)
                        caps.vision = False
                        kwargs["messages"] = [{k: v for k, v in m.items() if k != "images"} for m in kwargs["messages"]]
                        continue
                raise

        if response is None:
            raise last_exc or RuntimeError(f"Ollama no devolvió respuesta para {eff_model}.")
        msg = response.message

        parsed_calls: list[ToolCallRequest] = []
        raw_calls = getattr(msg, "tool_calls", None) or []
        for idx, tc in enumerate(raw_calls):
            fn = tc.function
            args = fn.arguments
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"raw": args}
            if not isinstance(args, dict):
                args = {}
            parsed_calls.append(
                ToolCallRequest(
                    id=getattr(tc, "id", None) or f"call_{idx}",
                    name=fn.name,
                    arguments=args,
                )
            )

        content = (getattr(msg, "content", None) or "").strip()
        thinking = (getattr(msg, "thinking", None) or "").strip()

        # Respaldo defensivo: si el modelo emitió llamadas como texto/JSON (solo o junto a tool_calls nativos),
        # recuperarlas de forma segura (sin eval()) y fusionar sin duplicados.
        if content and tools:
            valid_names = {
                t.get("function", {}).get("name")
                for t in tools
                if isinstance(t, dict) and t.get("function", {}).get("name")
            }
            recovered = self._recover_text_tool_calls(content, valid_names)
            if recovered:
                existing = {(tc.name, json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)) for tc in parsed_calls}
                added = 0
                for rc in recovered:
                    sig = (rc.name, json.dumps(rc.arguments, sort_keys=True, ensure_ascii=False))
                    if sig not in existing:
                        existing.add(sig)
                        parsed_calls.append(rc)
                        added += 1
                if added:
                    logger.info("Recuperadas %d llamada(s) extra desde texto/JSON del modelo.", added)
                    content = ""

        raw_dump = response.model_dump() if hasattr(response, "model_dump") else {}
        p_tok = int(getattr(response, "prompt_eval_count", None) or raw_dump.get("prompt_eval_count") or 0)
        c_tok = int(getattr(response, "eval_count", None) or raw_dump.get("eval_count") or 0)
        if p_tok == 0:
            p_tok = sum(len(str(m.get("content") or "")) for m in safe_messages) // 4
        if c_tok == 0 and content:
            c_tok = max(1, len(content) // 4)
        return LLMResponse(
            content=content,
            thinking=thinking,
            tool_calls=parsed_calls,
            raw=raw_dump,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=(time.monotonic() - t0) * 1000.0,
            backend="ollama",
            model_used=self.config.model,
        )

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        num_ctx: Optional[int] = None,
        on_token: Optional[Any] = None,
        cancel_event: Optional[Any] = None,
        model_override: Optional[str] = None,
        num_predict_override: Optional[int] = None,
        force_local: bool = False,
    ) -> LLMResponse:
        """Envía una conversación en modo streaming (stream=True) reportando cada token en vivo y soportando cancelación."""
        eff_model = (model_override or self.config.model).strip()
        eff_predict = self.config.num_predict if num_predict_override is None else int(num_predict_override)
        oai = None if force_local else self._build_openai_compat()
        if oai is not None:
            try:
                data = oai.chat(
                    messages=messages,
                    tools=tools,
                    temperature=self.config.temperature if temperature is None else temperature,
                    max_tokens=eff_predict,
                    on_token=on_token,
                    cancel_event=cancel_event,
                )
                return self._parse_oai_response(data, oai)
            except Exception as exc:
                if not self.engine_config.fallback_to_local:
                    raise
                logger.warning("Backend streaming '%s' falló (%s); usando respaldo automático Ollama local.", oai.base_url, exc)

        t0 = time.monotonic()
        caps = self.get_capabilities(eff_model)
        options = self._build_ollama_options(num_ctx=num_ctx, temperature=temperature, num_predict=eff_predict)
        safe_messages = messages if caps.vision else [{k: v for k, v in m.items() if k != "images"} for m in messages]
        kwargs: dict[str, Any] = {
            "model": eff_model,
            "messages": safe_messages,
            "options": options,
            "keep_alive": self.config.keep_alive,
            "stream": True,
        }
        if caps.thinking:
            kwargs["think"] = bool(self.config.think)
        if tools and caps.tools:
            kwargs["tools"] = tools

        content_parts: list[str] = []
        think_parts: list[str] = []
        raw_calls: list[Any] = []
        p_tok = 0
        c_tok = 0
        last_exc: Optional[Exception] = None
        completed = False

        for _attempt in range(4):
            content_parts.clear()
            think_parts.clear()
            raw_calls.clear()
            p_tok = 0
            c_tok = 0
            stream = None
            try:
                stream = self.client.chat(**kwargs)
                for chunk in stream:
                    if cancel_event is not None and cancel_event.is_set():
                        if hasattr(stream, "close"):
                            try:
                                stream.close()
                            except Exception:
                                pass
                        break
                    pe = getattr(chunk, "prompt_eval_count", None)
                    ev = getattr(chunk, "eval_count", None)
                    if pe:
                        p_tok = int(pe)
                    if ev:
                        c_tok = int(ev)
                    msg = getattr(chunk, "message", None)
                    if msg is None:
                        continue
                    t_delta = getattr(msg, "thinking", None) or ""
                    if t_delta:
                        think_parts.append(t_delta)
                    c_delta = getattr(msg, "content", None) or ""
                    if c_delta:
                        content_parts.append(c_delta)
                        if on_token is not None:
                            try:
                                on_token(c_delta)
                            except Exception:
                                pass
                    tc_list = getattr(msg, "tool_calls", None) or []
                    if tc_list:
                        raw_calls.extend(tc_list)
                completed = True
                break
            except Exception as exc:
                last_exc = exc
                err_l = str(exc).lower()
                if "does not support thinking" in err_l and "think" in kwargs:
                    caps.thinking = False
                    kwargs.pop("think", None)
                    continue
                if "does not support tools" in err_l and "tools" in kwargs:
                    caps.tools = False
                    kwargs.pop("tools", None)
                    continue
                if ("image" in err_l or "vision" in err_l) and ("does not support" in err_l or "missing" in err_l):
                    if any(m.get("images") for m in kwargs["messages"]):
                        caps.vision = False
                        kwargs["messages"] = [{k: v for k, v in m.items() if k != "images"} for m in kwargs["messages"]]
                        continue
                raise
            finally:
                if stream is not None and hasattr(stream, "close"):
                    try:
                        stream.close()
                    except Exception:
                        pass

        if not completed and last_exc is not None:
            raise last_exc

        parsed_calls: list[ToolCallRequest] = []
        for idx, tc in enumerate(raw_calls):
            fn = tc.function
            args = fn.arguments
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"raw": args}
            if not isinstance(args, dict):
                args = {}
            parsed_calls.append(
                ToolCallRequest(
                    id=getattr(tc, "id", None) or f"call_{idx}",
                    name=fn.name,
                    arguments=args,
                )
            )

        content = "".join(content_parts).strip()
        thinking = "".join(think_parts).strip()
        if content and tools and not (cancel_event is not None and cancel_event.is_set()):
            valid_names = {
                t.get("function", {}).get("name")
                for t in tools
                if isinstance(t, dict) and t.get("function", {}).get("name")
            }
            recovered = self._recover_text_tool_calls(content, valid_names)
            if recovered:
                existing = {(tc.name, json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)) for tc in parsed_calls}
                added = 0
                for rc in recovered:
                    sig = (rc.name, json.dumps(rc.arguments, sort_keys=True, ensure_ascii=False))
                    if sig not in existing:
                        existing.add(sig)
                        parsed_calls.append(rc)
                        added += 1
                if added:
                    logger.info("Recuperadas %d llamada(s) extra en streaming desde texto/JSON.", added)
                    content = ""

        if p_tok == 0:
            p_tok = sum(len(str(m.get("content") or "")) for m in safe_messages) // 4
        if c_tok == 0 and content:
            c_tok = max(1, len(content) // 4)
        return LLMResponse(
            content=content,
            thinking=thinking,
            tool_calls=parsed_calls,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=(time.monotonic() - t0) * 1000.0,
            backend="ollama",
            model_used=self.config.model,
        )

    @staticmethod
    def _recover_text_tool_calls(content: str, valid_names: set[str]) -> list[ToolCallRequest]:
        """Parsea de forma segura (sin eval) llamadas tipo `tool_name(arg='val')` o JSON `{"name": ..., "arguments": {...}}`."""
        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", content.strip(), flags=re.MULTILINE).strip()
        results: list[ToolCallRequest] = []
        # 1. Recuperar objetos JSON embebidos (ej. qwen3:1.7b mezclando tool_call nativo + bloque JSON)
        dec = json.JSONDecoder()
        pos = 0
        while pos < len(cleaned):
            brace = cleaned.find("{", pos)
            if brace < 0:
                break
            try:
                obj, end = dec.raw_decode(cleaned, brace)
            except json.JSONDecodeError:
                pos = brace + 1
                continue
            pos = max(end, brace + 1)
            if isinstance(obj, dict) and isinstance(obj.get("name"), str) and obj["name"] in valid_names:
                raw_args = obj.get("arguments")
                if raw_args is None:
                    raw_args = obj.get("parameters") or {}
                if isinstance(raw_args, str):
                    try:
                        raw_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        raw_args = None
                if isinstance(raw_args, dict):
                    results.append(ToolCallRequest(id=f"recovered_json_{len(results)}", name=obj["name"], arguments=raw_args))

        if results:
            return results

        # 2. Respaldo AST para sintaxis Python literal: `tool_name(arg='val')`
        for idx, line in enumerate(cleaned.splitlines()):
            line = line.strip().rstrip(";")
            if not line or "(" not in line or not line.endswith(")"):
                continue
            try:
                tree = ast.parse(line, mode="eval")
            except SyntaxError:
                continue
            node = tree.body
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            fn_name = node.func.id
            if fn_name not in valid_names:
                continue
            args: dict[str, Any] = {}
            ok_args = True
            for kw in node.keywords:
                if kw.arg is None:
                    ok_args = False
                    break
                try:
                    args[kw.arg] = ast.literal_eval(kw.value)
                except Exception:
                    ok_args = False
                    break
            if ok_args:
                results.append(ToolCallRequest(id=f"recovered_{idx}", name=fn_name, arguments=args))
        return results

    def analyze_image(self, image_path: str | Path, prompt: str) -> str:
        """Usa el codificador visual nativo de Gemma 4 para analizar una captura de pantalla."""
        img_bytes = Path(image_path).read_bytes()
        b64 = base64.b64encode(img_bytes).decode("ascii")
        resp = self.chat(
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                    "images": [b64],
                }
            ],
            tools=None,
            temperature=0.1,
        )
        return resp.content
