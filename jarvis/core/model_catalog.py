"""Catálogo curado de modelos locales de Ollama para Jarvis Studio.

Empieza por los modelos abiertos de Google (Gemma 4 / Gemma 3 / Gemma 3n) e incluye
opciones ligeras para portátiles y PCs sin GPU dedicada.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelCatalogItem:
    tag: str
    provider: str
    tier: str          # "ultra" | "laptop" | "balanced" | "workstation"
    size_label: str    # Peso aproximado de descarga en Ollama
    hw_label: str      # Hardware recomendado
    best_for: str      # Para qué sirve
    audience: str      # Usuario recomendado
    vision: bool = False
    tools: bool = True


MODEL_CATALOG: tuple[ModelCatalogItem, ...] = (
    # --- Google (prioridad) ---
    ModelCatalogItem(
        tag="gemma4:e2b",
        provider="Google",
        tier="laptop",
        size_label="~7.2 GB (Q4 edge)",
        hw_label="Portátil / 16 GB RAM o GPU 6–8 GB VRAM",
        best_for="Voz diaria rápida, herramientas (tool calling), visión y eficiencia en equipos compactos.",
        audience="Usuarios de portátil o PC gama media que buscan respuesta ágil con capacidades multimodales.",
        vision=True,
        tools=True,
    ),
    ModelCatalogItem(
        tag="gemma4:e4b",
        provider="Google",
        tier="balanced",
        size_label="~6.1–9.6 GB*",
        hw_label="GPU ≥ 8 GB VRAM (ideal RTX 4060/5070) + 16–32 GB RAM",
        best_for="Predeterminado de Jarvis: mejor equilibrio entre tool calling, visión de pantalla y razonamiento.",
        audience="PC de escritorio con GPU dedicada para control total, WhatsApp, Edge y código diario.",
        vision=True,
        tools=True,
    ),
    ModelCatalogItem(
        tag="gemma4:12b",
        provider="Google",
        tier="workstation",
        size_label="~7.6 GB",
        hw_label="GPU ≥ 12 GB VRAM (RTX 4070/5070) o 24–32 GB RAM",
        best_for="Razonamiento profundo, análisis de código/ingeniería, contexto 256K y visión de alta calidad.",
        audience="Estaciones de trabajo e ingenieros que priorizan máxima precisión sin salir de 12 GB VRAM.",
        vision=True,
        tools=True,
    ),
    ModelCatalogItem(
        tag="gemma4:26b",
        provider="Google",
        tier="workstation",
        size_label="~18 GB (MoE A4B)",
        hw_label="GPU ≥ 20–24 GB VRAM o 32–64 GB RAM unificada",
        best_for="Calidad de servidor con inferencia rápida tipo 4B (Mixture of Experts) y contexto 256K.",
        audience="Usuarios avanzados con GPU de 24 GB (ej. RTX 4090/5090) o Apple Silicon / workstation.",
        vision=True,
        tools=True,
    ),
    ModelCatalogItem(
        tag="gemma4:31b",
        provider="Google",
        tier="workstation",
        size_label="~20 GB (Denso)",
        hw_label="GPU ≥ 24 GB VRAM o workstation con 48–64 GB RAM",
        best_for="Máxima inteligencia densa local de Google en código, análisis técnico y contexto largo.",
        audience="Entornos profesionales o servidores locales con alta VRAM.",
        vision=True,
        tools=True,
    ),
    ModelCatalogItem(
        tag="gemma3:1b",
        provider="Google",
        tier="ultra",
        size_label="~0.8 GB (806 MB)",
        hw_label="Solo CPU / portátil básico / 8 GB RAM (sin GPU)",
        best_for="Resúmenes, notas rápidas, chat básico y automatización sencilla con consumo mínimo.",
        audience="Portátiles antiguos o equipos sin GPU dedicada (máxima ligereza).",
        vision=False,
        tools=False,
    ),
    ModelCatalogItem(
        tag="gemma3:4b",
        provider="Google",
        tier="laptop",
        size_label="~3.4 GB",
        hw_label="GPU 4–6 GB VRAM o portátil 16 GB RAM (CPU aceptable)",
        best_for="Visión multimodal ligera + buen español con menor peso en disco que Gemma 4.",
        audience="Portátiles con GPU integrada potente o dedicada de entrada (RTX 3050/4050).",
        vision=True,
        tools=False,
    ),
    ModelCatalogItem(
        tag="gemma3n:e2b",
        provider="Google",
        tier="laptop",
        size_label="~5.6 GB (edge)",
        hw_label="Portátil moderno 16 GB RAM o GPU 6–8 GB VRAM",
        best_for="Arquitectura ultraeficiente de Google pensada para uso diario en portátiles.",
        audience="Usuarios de laptop que quieren un modelo Google eficiente con bajo consumo.",
        vision=True,
        tools=False,
    ),
    ModelCatalogItem(
        tag="gemma3:12b",
        provider="Google",
        tier="workstation",
        size_label="~8.2 GB",
        hw_label="GPU ≥ 12 GB VRAM o 24–32 GB RAM",
        best_for="Excelente redacción en español, análisis de documentos largos y visión.",
        audience="PC de escritorio enfocado en redacción, estudio e investigación offline.",
        vision=True,
        tools=False,
    ),
    # --- Alternativas ligeras y CPU-only / portátil ---
    ModelCatalogItem(
        tag="qwen3:1.7b",
        provider="Alibaba (Qwen)",
        tier="ultra",
        size_label="~1.4 GB",
        hw_label="Solo CPU / portátil 8 GB RAM (sin GPU)",
        best_for="Tool calling sorprendentemente capaz y respuestas instantáneas en CPU sin GPU.",
        audience="La mejor opción para probar Jarvis con herramientas en un portátil modesto.",
        vision=False,
        tools=True,
    ),
    ModelCatalogItem(
        tag="qwen3:4b",
        provider="Alibaba (Qwen)",
        tier="laptop",
        size_label="~2.6 GB",
        hw_label="Portátil 8–16 GB RAM (CPU) o GPU ≥ 4 GB VRAM",
        best_for="Buen uso de herramientas, código y razonamiento breve con peso muy contenido.",
        audience="Portátiles de oficina/universidad con recursos moderados.",
        vision=False,
        tools=True,
    ),
    ModelCatalogItem(
        tag="qwen3:8b",
        provider="Alibaba (Qwen)",
        tier="balanced",
        size_label="~5.2 GB",
        hw_label="GPU ≥ 8 GB VRAM o 16–32 GB RAM",
        best_for="Muy fuerte en programación, lógica, español y llamada precisa a herramientas.",
        audience="Desarrolladores y usuarios con PC de escritorio gama media/alta.",
        vision=False,
        tools=True,
    ),
    ModelCatalogItem(
        tag="llama3.2:1b",
        provider="Meta",
        tier="ultra",
        size_label="~1.3 GB",
        hw_label="Solo CPU / portátil básico / 8 GB RAM (sin GPU)",
        best_for="Diálogo rápido, resúmenes y pruebas de latencia mínima en equipos antiguos.",
        audience="PCs con menos recursos o bancos de pruebas rápidos sin GPU.",
        vision=False,
        tools=True,
    ),
    ModelCatalogItem(
        tag="llama3.2:3b",
        provider="Meta",
        tier="laptop",
        size_label="~2.0 GB",
        hw_label="Solo CPU (16 GB RAM) o GPU ≥ 4 GB VRAM",
        best_for="Asistente general liviano con soporte básico de herramientas y buena velocidad.",
        audience="Portátiles estándar sin GPU dedicada que necesitan velocidad.",
        vision=False,
        tools=True,
    ),
    ModelCatalogItem(
        tag="phi4-mini",
        provider="Microsoft",
        tier="laptop",
        size_label="~2.5 GB",
        hw_label="Solo CPU (16 GB RAM) o GPU ≥ 4 GB VRAM",
        best_for="Lógica, matemáticas, ingeniería rápida y llamadas a funciones en poco espacio.",
        audience="Estudiantes de ingeniería en portátil que priorizan cálculo/razonamiento compacto.",
        vision=False,
        tools=True,
    ),
)

TIER_LABELS: dict[str, str] = {
    "ultra": "ULTRALIGERO / SIN GPU",
    "laptop": "PORTÁTIL / BAJO CONSUMO",
    "balanced": "EQUILIBRADO",
    "workstation": "POTENTE / WORKSTATION",
}
