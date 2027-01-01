"""Importador interactivo de tus Gems reales de Google Gemini hacia Jarvis (data/memory/gems/).

Uso:
1. Abre https://gemini.google.com/gems/view en Microsoft Edge (perfil de Jarvis o CDP 9222).
2. Si ya tienes sesión iniciada en Google, detecta tus Gems automáticamente o te permite pegarlos
   directamente en segundos para guardarlos como archivos .md locales en data/memory/gems/.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.config import load_config
from jarvis.core.memory import MemoryManager
from jarvis.core.safety import ConfirmationGuard
from jarvis.tools.browser import PersistentBrowserManager


def interactive_paste_import(memory: MemoryManager) -> None:
    print("\n=== IMPORTACIÓN RÁPIDA DE TUS GEMS DE GEMINI ===")
    print("Puedes pegar el nombre e instrucciones de cada Gem (escribe 'fin' en el nombre para terminar).\n")
    while True:
        name = input("Nombre del Gem (o 'fin'): ").strip()
        if not name or name.lower() in ("fin", "salir", "exit"):
            break
        print("Pega las instrucciones del Gem y luego escribe una línea con solo '---' para guardar:")
        lines: list[str] = []
        while True:
            ln = input()
            if ln.strip() == "---":
                break
            lines.append(ln)
        if lines:
            res = memory.create_or_update_gem(name, "\n".join(lines))
            print(" ->", res.output, "\n")


def main() -> None:
    cfg = load_config()
    memory = MemoryManager(cfg.resolve_path("data/memory"))
    guard = ConfirmationGuard(cfg.safety, confirm_callback=lambda s: False)
    browser = PersistentBrowserManager(cfg.browser, cfg.resolve_path(cfg.browser.user_data_dir), guard)

    print("Abriendo https://gemini.google.com/gems/view en Microsoft Edge...")
    print("Inicia sesión en tu cuenta de Google si aún no lo hiciste para ver tus Gems.\n")
    try:
        browser.open_for_manual_login("https://gemini.google.com/gems/view")
        input("Cuando veas tu lista de Gems en Edge, pulsa ENTER aquí para intentar leerlos (o pasar a pegado rápido)...")
        state = browser.get_page_state(max_elements=80)
        if state.ok and isinstance(state.output, dict):
            title = state.output.get("title", "")
            print(f"\nPágina detectada: {title}")
            # Mostrar elementos que parezcan Gems
            elems = state.output.get("elements", [])
            gem_links = [e for e in elems if "/gem/" in (e.get("href") or "")]
            if gem_links:
                print(f"Se detectaron {len(gem_links)} enlaces a Gems en tu cuenta:")
                for gl in gem_links:
                    print(f"  - {gl.get('text')} ({gl.get('href')})")
                print("\nAbre cada Gem en Edge -> 'Editar' -> copia sus instrucciones y pégalas aquí:")
            else:
                print("No se detectaron enlaces directos /gem/ todavía (asegúrate de haber iniciado sesión en Gemini).")
        interactive_paste_import(memory)
    finally:
        browser.close()
        print("\nGems locales actuales en data/memory/gems/:")
        gems_res = memory.list_gems()
        gems_list = gems_res.output.get("gems", []) if isinstance(gems_res.output, dict) else []
        for g in gems_list:
            if isinstance(g, dict):
                print(f"  - {g.get('id', '?')}: {g.get('title', '')}")


if __name__ == "__main__":
    main()
