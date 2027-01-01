"""Biblioteca local de Recetas / Flujos Agénticos preconfigurados y 100% editables por el usuario.

Inspirado en los 8 agentes/presets integrados de Stanford OpenJarvis (`morning_digest`,
`deep_research`, `code_assistant`, `monitor_operative`, `sentinel`, etc.), guardados localmente
en `data/recipes.json` bajo control absoluto del usuario.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from jarvis.config import PROJECT_ROOT

RECIPES_FILE = PROJECT_ROOT / "data" / "recipes.json"


@dataclass
class AgentRecipe:
    id: str
    name: str
    category: str
    description: str
    prompt: str


DEFAULT_RECIPES: list[AgentRecipe] = [
    AgentRecipe(
        id="morning_digest",
        name="☀ Resumen Matutino (Morning Brief)",
        category="Productividad",
        description="Clima local sin API key, eventos de tu calendario .ics de hoy, recordatorios pendientes, titulares RSS y estado del PC.",
        prompt="Ejecuta `morning_brief` y dame un resumen matutino hablado, conciso y ordenado por importancia (menos de 160 palabras, sin markdown).",
    ),
    AgentRecipe(
        id="deep_research_rag",
        name="🔎 Investigación Profunda Local (RAG + Web)",
        category="Investigación",
        description="Cruza información de tu Base de Conocimiento Local (`kb_search` / `kb_sql_query`) con búsqueda web citando fuentes exactas.",
        prompt="Busca primero en mi Base de Conocimiento Local (`kb_search` y `kb_stats`) y complementa con `web_search` si hace falta para darme un informe con citas claras sobre: ",
    ),
    AgentRecipe(
        id="pc_care_audit",
        name="🛡 Cuidado y Salud del PC",
        category="Sistema",
        description="Revisa CPU, RAM, batería, espacio libre en disco, procesos que más memoria usan y apps de inicio de Windows.",
        prompt="Ejecuta `pc_system_health` y `pc_startup_apps`, y dime de forma clara cómo está mi PC y qué procesos consumen más recursos.",
    ),
    AgentRecipe(
        id="code_engineer",
        name="💻 Ingeniero de Código y Scripts",
        category="Ingeniería",
        description="Analiza errores en pantalla o archivos locales, propone solución limpia y verifica la sintaxis.",
        prompt="Lee el error o código que tengo en pantalla con `desktop_read_screen_ocr` y ayúdame a diagnosticar la causa exacta y cómo corregirlo paso a paso.",
    ),
    AgentRecipe(
        id="webcam_eyes",
        name="📷 Visión por Cámara (¿Qué tengo frente a mí?)",
        category="Visión",
        description="Toma 1 fotograma local privado desde tu cámara web (sin subirlo a la nube) y responde lo que le preguntes.",
        prompt="Usa `webcam_look` para mirar por mi cámara web y dime exactamente qué objeto, texto o producto estoy mostrando.",
    ),
    AgentRecipe(
        id="pilot_navigator",
        name="🖱 Modo Piloto de Escritorio (UI Automation)",
        category="Automatización",
        description="Inspecciona los controles reales de la ventana activa y opera botones/campos con parada de emergencia Esc×2 o moviendo el ratón.",
        prompt="Inspecciona la ventana activa con `desktop_inspect_window`, muéstrame qué controles interactivos hay y realiza esta tarea paso a paso: ",
    ),
    AgentRecipe(
        id="game_zero_vram",
        name="🎮 Preparar PC para Jugar (0 MB VRAM)",
        category="Sistema",
        description="Descarga todos los modelos de la VRAM y verifica el estado de memoria del sistema.",
        prompt="Libera toda la VRAM con `release_vram` y consulta `pc_system_health` para confirmar que el equipo quedó ligero para jugar.",
    ),
]


def load_recipes() -> list[AgentRecipe]:
    if not RECIPES_FILE.exists():
        save_recipes(DEFAULT_RECIPES)
        return list(DEFAULT_RECIPES)
    try:
        raw = json.loads(RECIPES_FILE.read_text(encoding="utf-8"))
        out: list[AgentRecipe] = []
        for it in raw if isinstance(raw, list) else []:
            if not isinstance(it, dict) or not it.get("name"):
                continue
            out.append(
                AgentRecipe(
                    id=str(it.get("id") or re.sub(r"\W+", "_", it["name"].lower())).strip("_") or "receta",
                    name=str(it["name"]).strip(),
                    category=str(it.get("category") or "General").strip(),
                    description=str(it.get("description") or "").strip(),
                    prompt=str(it.get("prompt") or "").strip(),
                )
            )
        return out or list(DEFAULT_RECIPES)
    except Exception:
        return list(DEFAULT_RECIPES)


def save_recipes(recipes: list[AgentRecipe]) -> None:
    import os
    import threading

    RECIPES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = RECIPES_FILE.with_name(f"{RECIPES_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(
            json.dumps([asdict(r) for r in recipes], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, RECIPES_FILE)
    finally:
        if tmp.exists():
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
