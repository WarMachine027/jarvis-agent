"""Registro y despachador de herramientas locales con esquema JSON para Ollama."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from jarvis.core.redact import redact_secrets
from jarvis.core.safety import ConfirmationGuard

logger = logging.getLogger(__name__)


@dataclass
class ToolResult:
    ok: bool
    output: Any
    image_path: Optional[str] = None
    requires_followup_vision: bool = False

    def to_message_text(self) -> str:
        payload = {"ok": self.ok, "result": self.output}
        text = redact_secrets(json.dumps(payload, ensure_ascii=False, default=str))
        # Evitar inundar el contexto manteniendo SIEMPRE JSON válido
        if len(text) > 12000:
            preview = redact_secrets(json.dumps(self.output, ensure_ascii=False, default=str))[:11500]
            text = json.dumps({"ok": self.ok, "result": preview + " ...[truncado]", "truncated": True}, ensure_ascii=False)
        return text


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., ToolResult | Any]
    sensitive: bool = False
    confirmation_template: Optional[str] = None

    def to_ollama_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Mantiene todas las herramientas disponibles para el agente y aplica la guardia de seguridad."""

    def __init__(
        self,
        safety_guard: ConfirmationGuard,
        capability_checker: Optional[Callable[[str], tuple[bool, str]]] = None,
    ) -> None:
        self.safety_guard = safety_guard
        self.capability_checker = capability_checker
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def unregister(self, name: str) -> bool:
        return self._tools.pop(name, None) is not None

    def list_schemas(self) -> list[dict[str, Any]]:
        return [spec.to_ollama_schema() for spec in self._tools.values()]

    def list_names(self) -> list[str]:
        return list(self._tools.keys())

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(ok=False, output=f"Herramienta desconocida: {name}")

        if self.capability_checker is not None:
            allowed, deny_reason = self.capability_checker(name)
            if not allowed:
                return ToolResult(ok=False, output=deny_reason)

        if spec.sensitive:
            if spec.confirmation_template:
                try:
                    summary = spec.confirmation_template.format(**arguments)
                except Exception:
                    summary = f"Ejecutar acción sensible {name} con parámetros {arguments}"
            else:
                summary = f"Ejecutar acción sensible '{name}' ({arguments})"

            if not self.safety_guard.request_confirmation(summary):
                return ToolResult(
                    ok=False,
                    output="Acción cancelada por el usuario durante la confirmación de seguridad.",
                )

        try:
            logger.info("Ejecutando herramienta %s(%s)", name, arguments)
            raw_result = spec.handler(**arguments)
            if isinstance(raw_result, ToolResult):
                return raw_result
            return ToolResult(ok=True, output=raw_result)
        except TypeError as exc:
            logger.warning("Argumentos inválidos en %s: %s", name, exc)
            return ToolResult(ok=False, output=f"Argumentos inválidos para {name}: {exc}")
        except Exception as exc:
            logger.exception("Error ejecutando herramienta %s", name)
            return ToolResult(ok=False, output=f"Error ejecutando {name}: {exc}")
