"""Enrutador inteligente de modelos locales por complejidad de tarea (Smart Model Router).

Inspirado en `learning/routing` y `agents/hybrid/stage_router.py` de Stanford OpenJarvis:
- 100% controlado por el usuario (`engine.smart_routing: false` por defecto).
- Clasifica cada turno en `fast` (chat simple / 1 acción), `vision` (imagen / pantalla / cámara)
  o `heavy` (código, ingeniería, investigación profunda RAG, planes multi-paso).
- Solo selecciona un modelo alternativo si realmente está instalado en el servidor Ollama local.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEAVY_RE = re.compile(
    r"\b(investiga|investigaci[oó]n|analiza\s+a\s+fondo|compara|arquitectura|refactoriza|"
    r"programa|script|python|c[oó]digo|algoritmo|ecuaci[oó]n|demuestra|resumen\s+completo|"
    r"paso\s+a\s+paso|explica\s+en\s+detalle|sql|base\s+de\s+conocimiento|kb_search|audita)\b",
    re.IGNORECASE,
)
_VISION_RE = re.compile(
    r"\b(pantalla|captura|screenshot|c[aá]mara|webcam|mira\s+esto|qu[eé]\s+ves|"
    r"qu[eé]\s+tengo\s+en\s+la\s+mano|lee\s+la\s+pantalla|ocr)\b",
    re.IGNORECASE,
)


@dataclass
class RouteDecision:
    tier: str  # "fast" | "default" | "heavy" | "vision"
    selected_model: str
    reason: str


def classify_task_tier(user_text: str, has_images: bool = False) -> str:
    q = (user_text or "").strip()
    if has_images or _VISION_RE.search(q):
        return "vision"
    if len(q) > 220 or _HEAVY_RE.search(q) or q.count(" y ") >= 2:
        return "heavy"
    if len(q.split()) <= 10:
        return "fast"
    return "default"


def choose_routed_model(
    *,
    user_text: str,
    default_model: str,
    installed_models: set[str],
    smart_routing_enabled: bool = False,
    fast_model: str = "",
    heavy_model: str = "",
    vision_model: str = "",
    has_images: bool = False,
) -> RouteDecision:
    """Elige el mejor modelo local instalado según la tarea (solo cuando el usuario activa smart_routing)."""
    tier = classify_task_tier(user_text, has_images=has_images)
    if not smart_routing_enabled:
        return RouteDecision(tier=tier, selected_model=default_model, reason="Enrutamiento fijo elegido por el usuario")

    def _resolve_installed(candidate: str) -> str:
        c = (candidate or "").strip()
        if not c:
            return ""
        if not installed_models:
            return c
        for inst in installed_models:
            if inst == c or inst.startswith(f"{c}:") or c.startswith(f"{inst}:"):
                return inst
        return ""

    if tier == "vision" and vision_model:
        hit = _resolve_installed(vision_model)
        if hit:
            return RouteDecision(tier="vision", selected_model=hit, reason=f"Tarea visual -> {hit}")
    if tier == "heavy" and heavy_model:
        hit = _resolve_installed(heavy_model)
        if hit:
            return RouteDecision(tier="heavy", selected_model=hit, reason=f"Tarea compleja -> {hit}")
    if tier == "fast" and fast_model:
        hit = _resolve_installed(fast_model)
        if hit:
            return RouteDecision(tier="fast", selected_model=hit, reason=f"Consulta breve -> {hit}")

    return RouteDecision(tier=tier, selected_model=default_model, reason=f"Modelo principal ({default_model})")
