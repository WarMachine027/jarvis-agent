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
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx
import ollama

from jarvis.config import LLMConfig

logger = logging.getLogger(__name__)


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


class LocalLLMClient:
    """Wrapper sobre el servidor local Ollama sin ninguna dependencia en la nube."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config
        self.client = ollama.Client(host=config.base_url, timeout=config.timeout_seconds)

    def is_server_running(self) -> bool:
        try:
            r = httpx.get(f"{self.config.base_url}/api/tags", timeout=3.0)
            return r.status_code == 200
        except Exception:
            return False

    def ensure_server_running(self, wait_seconds: float = 15.0) -> bool:
        """Verifica que Ollama esté activo localmente; si no, intenta iniciarlo en segundo plano."""
        if self.is_server_running():
            return True

        ollama_bin = shutil.which("ollama")
        if not ollama_bin:
            candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.exists():
                ollama_bin = str(candidate)

        if not ollama_bin:
            logger.error("No se encontró el ejecutable de Ollama en el sistema.")
            return False

        logger.info("Iniciando servidor local Ollama en segundo plano...")
        creationflags = 0x08000000  # CREATE_NO_WINDOW en Windows
        subprocess.Popen(
            [ollama_bin, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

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
            r = httpx.get(f"{self.config.base_url}/api/tags", timeout=5.0)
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

    def warmup(self) -> bool:
        """Precalienta el modelo en VRAM al iniciar para eliminar esperas en el primer comando."""
        t0 = time.monotonic()
        try:
            self.client.chat(
                model=self.config.model,
                messages=[{"role": "user", "content": "ok"}],
                options={"num_ctx": self.config.num_ctx, "num_predict": 1},
                keep_alive=self.config.keep_alive,
                think=self.config.think,
                stream=False,
            )
            logger.info(
                "Modelo %s precalentado en VRAM (num_ctx=%d) en %.2fs",
                self.config.model,
                self.config.num_ctx,
                time.monotonic() - t0,
            )
            return True
        except Exception as exc:
            logger.warning("No se pudo precalentar %s: %s", self.config.model, exc)
            return False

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

    def pull_model(self, model_name: str, progress_cb=None) -> bool:
        """Descarga un modelo local en Ollama reportando progreso opcionalmente."""
        target = model_name.strip()
        if not target:
            return False
        try:
            stream = self.client.pull(target, stream=True)
            for chunk in stream:
                if progress_cb is not None:
                    status = getattr(chunk, "status", "") or ""
                    total = getattr(chunk, "total", None) or 0
                    completed = getattr(chunk, "completed", None) or 0
                    pct = int((completed / total) * 100) if total else None
                    progress_cb(status, pct)
            return True
        except Exception as exc:
            logger.error("Error descargando modelo %s: %s", target, exc)
            if progress_cb is not None:
                progress_cb(f"Error: {exc}", None)
            return False

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        num_ctx: Optional[int] = None,
    ) -> LLMResponse:
        """Envía una conversación al modelo local con soporte de tool calling y visión."""
        options = {
            "num_ctx": num_ctx or self.config.num_ctx,
            "temperature": self.config.temperature if temperature is None else temperature,
            "num_predict": self.config.num_predict,
        }

        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "options": options,
            "keep_alive": self.config.keep_alive,
            "think": self.config.think,
            "stream": False,
        }
        if tools:
            kwargs["tools"] = tools

        logger.debug(
            "Llamando a Ollama (%s, num_ctx=%d, msgs=%d, tools=%d)",
            self.config.model,
            options["num_ctx"],
            len(messages),
            len(tools or []),
        )
        response = self.client.chat(**kwargs)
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

        # Respaldo defensivo: si el modelo emitió la llamada como texto (ej. "open_app(app_name='SolidWorks')")
        # en lugar de tool_calls nativos, la recuperamos de forma segura usando AST sin eval().
        if not parsed_calls and content and tools:
            valid_names = {
                t.get("function", {}).get("name")
                for t in tools
                if isinstance(t, dict) and t.get("function", {}).get("name")
            }
            recovered = self._recover_text_tool_calls(content, valid_names)
            if recovered:
                logger.info("Recuperadas %d llamadas a herramientas desde texto del modelo.", len(recovered))
                parsed_calls = recovered
                content = ""

        return LLMResponse(
            content=content,
            thinking=thinking,
            tool_calls=parsed_calls,
            raw=response.model_dump() if hasattr(response, "model_dump") else {},
        )

    @staticmethod
    def _recover_text_tool_calls(content: str, valid_names: set[str]) -> list[ToolCallRequest]:
        """Parsea de forma segura (solo literales AST) llamadas tipo `tool_name(arg='val')`."""
        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", content.strip(), flags=re.MULTILINE).strip()
        results: list[ToolCallRequest] = []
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
