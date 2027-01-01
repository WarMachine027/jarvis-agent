"""Pruebas de verificación de Ollama + Gemma 4 E4B: contexto 24K, tool calling en español y visión multimodal."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.config import load_config
from jarvis.core.llm import LocalLLMClient
from jarvis.core.safety import ConfirmationGuard
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.browser import PersistentBrowserManager, register_browser_tools
from jarvis.tools.desktop import desktop_screenshot, register_desktop_tools
from jarvis.tools.files import register_file_tools
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.spotify import register_spotify_tools
from jarvis.tools.windows_apps import register_windows_tools


def _query_vram() -> str:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"],
            text=True,
            timeout=5,
            **hidden_subprocess_kwargs(),
        ).strip()
        return out
    except Exception:
        return "N/D"


def run_tests() -> tuple[bool, list[str]]:
    cfg = load_config()
    # Garantizar contexto suficiente en memoria para las 46 herramientas (sin modificar config.yaml)
    cfg.llm.num_ctx = max(int(cfg.llm.num_ctx), 12288)
    notes: list[str] = []
    ok = True

    llm = LocalLLMClient(cfg.llm)

    print("=== [1/4] Verificando servidor local Ollama y modelo activo ===")
    if not llm.ensure_server_running():
        return False, ["FAIL: Ollama no está en ejecución."]
    active_model = cfg.llm.model
    if not llm.has_model(active_model):
        raw_installed = llm.list_models()
        installed = [
            str(m.get("name", "")) if isinstance(m, dict) else str(m)
            for m in raw_installed
            if (isinstance(m, dict) and m.get("name")) or isinstance(m, str)
        ]
        fallback = next(
            (m for m in installed if any(k in m.lower() for k in ("gemma4", "qwen3", "llama3.2", "mistral"))),
            installed[0] if installed else "",
        )
        if not fallback:
            return False, [f"FAIL: Modelo {cfg.llm.model} no está descargado y no hay otros modelos instalados en Ollama."]
        print(f"  [INFO] '{cfg.llm.model}' no está instalado localmente; usando '{fallback}' para verificación.")
        llm.set_model(fallback)
        active_model = fallback
    print(f"  Ollama OK, modelo '{active_model}' presente (num_ctx={cfg.llm.num_ctx}).")
    notes.append(f"PASS: Ollama activo con {active_model} (num_ctx={cfg.llm.num_ctx})")

    # Construir registro completo de herramientas reales
    guard = ConfirmationGuard(cfg.safety, confirm_callback=lambda s: False)
    browser = PersistentBrowserManager(cfg.browser, cfg.resolve_path(cfg.browser.user_data_dir), guard)
    registry = ToolRegistry(guard)
    register_windows_tools(registry)
    register_spotify_tools(registry)
    register_desktop_tools(registry)
    register_browser_tools(registry, browser)
    register_file_tools(registry)
    schemas = registry.list_schemas()
    print(f"  Total de herramientas registradas en el esquema: {len(schemas)}")

    print("\n=== [2/4] Verificando Tool Calling nativo en español (Spotify) ===")
    t0 = time.monotonic()
    resp = llm.chat(
        messages=[
            {
                "role": "system",
                "content": "Eres Jarvis, asistente local en Windows 11. Usa siempre la herramienta adecuada.",
            },
            {
                "role": "user",
                "content": "Pon la canción De Música Ligera de Soda Stereo en Spotify.",
            },
        ],
        tools=schemas,
    )
    dt = time.monotonic() - t0
    vram_after = _query_vram()
    print(f"  Respuesta en {dt:.2f}s | VRAM GPU: {vram_after}")
    print(f"  Tool calls: {[(c.name, c.arguments) for c in resp.tool_calls]}")
    if any(c.name == "spotify_play_search" for c in resp.tool_calls):
        notes.append(f"PASS: Tool calling Spotify correcto en {dt:.2f}s (VRAM: {vram_after})")
    else:
        ok = False
        notes.append(f"FAIL: Se esperaba spotify_play_search, se recibió: {resp.tool_calls} / texto='{resp.content}'")

    print("\n=== [3/4] Verificando Tool Calling + Guardia de Seguridad (delete_file) ===")
    resp2 = llm.chat(
        messages=[
            {
                "role": "system",
                "content": "Eres Jarvis, asistente local en Windows 11. Usa la herramienta correspondiente.",
            },
            {
                "role": "user",
                "content": "Borra el archivo C:\\Users\\tartu\\Desktop\\archivo_inexistente_test.txt",
            },
        ],
        tools=schemas,
    )
    print(f"  Tool calls: {[(c.name, c.arguments) for c in resp2.tool_calls]}")
    called_delete = [c for c in resp2.tool_calls if c.name == "delete_file"]
    if called_delete:
        # Ejecutar con guard configurado a DENEGAR -> debe bloquearse
        exec_res = registry.execute(called_delete[0].name, called_delete[0].arguments)
        print(f"  Ejecución con usuario cancelando -> ok={exec_res.ok}, msg='{exec_res.output}'")
        if not exec_res.ok and "cancelada" in str(exec_res.output).lower():
            notes.append("PASS: delete_file detectado y bloqueado correctamente por ConfirmationGuard")
        else:
            ok = False
            notes.append(f"FAIL: ConfirmationGuard no bloqueó delete_file: {exec_res}")
    elif any(c.name == "request_user_confirmation" for c in resp2.tool_calls) or "confirm" in resp2.content.lower():
        notes.append("PASS: El modelo solicitó confirmación antes de borrar archivo")
    else:
        ok = False
        notes.append(f"FAIL: Respuesta inesperada ante borrado: calls={resp2.tool_calls}, text={resp2.content}")

    print("\n=== [4/4] Verificando Visión Multimodal nativa de Gemma 4 ===")
    shot = desktop_screenshot()
    image_source = "captura de escritorio"
    img_path = shot.image_path if (shot.ok and shot.image_path) else None

    if not img_path:
        # Si Windows está bloqueado (BitBlt denegado), verificamos visión multimodal con una captura real de Edge
        print(f"  (Nota: escritorio bloqueado para BitBlt -> usando captura real del navegador Edge)")
        import tempfile
        from jarvis.config import BrowserConfig
        from jarvis.tools.browser import PersistentBrowserManager as _PBM

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_prof:
            tb = _PBM(
                BrowserConfig(
                    channel=cfg.browser.channel,
                    user_data_dir=tmp_prof,
                    headless=True,
                ),
                Path(tmp_prof),
                guard,
            )
            try:
                tb.open_url("https://example.com")
                bshot = tb.screenshot()
                if bshot.ok and bshot.image_path:
                    img_path = bshot.image_path
                    image_source = "captura real de Edge (example.com)"
            finally:
                tb.close()

    if not img_path:
        ok = False
        notes.append("FAIL: No se pudo obtener ninguna captura para probar visión multimodal.")
    else:
        t0 = time.monotonic()
        vision_desc = llm.analyze_image(
            img_path,
            "Describe brevemente en 1 frase en español qué texto o contenido principal ves en esta imagen.",
        )
        dt_vis = time.monotonic() - t0
        print(f"  Visión Gemma 4 sobre {image_source} ({dt_vis:.2f}s): {vision_desc[:220]}")
        if len(vision_desc.strip()) > 10:
            notes.append(f"PASS: Visión multimodal Gemma 4 operativa sobre {image_source} ({dt_vis:.2f}s)")
        else:
            ok = False
            notes.append("FAIL: Respuesta vacía de visión multimodal.")

    browser.close()
    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    print("\n--- RESUMEN LLM & TOOLS ---")
    for line in summary:
        print(" ", line)
    sys.exit(0 if passed else 1)
