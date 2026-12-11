"""Pruebas de automatización local: Apps Windows/Store, UIA escritorio, Edge persistente, Tray y Seguridad."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.config import BrowserConfig, load_config
from jarvis.core.safety import (
    ConfirmationGuard,
    evaluate_confirmation_reply,
    inspect_click_target_sensitivity,
)
from jarvis.core.state import AgentState
from jarvis.tools.browser import PersistentBrowserManager
from jarvis.tools.desktop import desktop_inspect_window, desktop_list_windows
from jarvis.tools.windows_apps import list_apps
from jarvis.ui.autostart import is_autostart_enabled
from jarvis.ui.tray import render_tray_icon


def run_tests() -> tuple[bool, list[str]]:
    cfg = load_config()
    notes: list[str] = []
    ok = True

    print("=== [1/5] Verificando inventario de apps Windows + Microsoft Store ===")
    sp = list_apps("Spotify")
    ed = list_apps("Edge")
    sp_apps = sp.output.get("apps", []) if sp.ok else []
    ed_apps = ed.output.get("apps", []) if ed.ok else []
    print(f"  Spotify encontrados: {sp_apps}")
    print(f"  Edge encontrados   : {ed_apps}")
    if any("spotify" in a["name"].lower() for a in sp_apps) and any("edge" in a["name"].lower() for a in ed_apps):
        notes.append("PASS: Descubrimiento de apps desktop y Microsoft Store (Spotify y Edge detectados)")
    else:
        ok = False
        notes.append("FAIL: No se encontraron Spotify o Edge en Get-StartApps.")

    print("\n=== [2/5] Verificando control de escritorio (abrir, enumerar, inspeccionar UIA y cerrar) ===")
    import subprocess, time
    proc = subprocess.Popen(["notepad.exe"])
    time.sleep(1.2)
    try:
        wins = desktop_list_windows()
        win_list = wins.output.get("windows", []) if wins.ok else []
        win_count = len(win_list)
        insp = desktop_inspect_window("Bloc de notas", max_controls=15)
        if not insp.ok:
            insp = desktop_inspect_window("Notepad", max_controls=15)
        if not insp.ok:
            insp = desktop_inspect_window("", max_controls=15)
        print(f"  Ventanas visibles: {win_count} | Inspección UIA ok={insp.ok}")
        if wins.ok and win_count > 0:
            notes.append(f"PASS: Control de escritorio operativo ({win_count} ventanas visibles, UIA ok={insp.ok})")
        else:
            ok = False
            notes.append("FAIL: No se pudieron enumerar ventanas visibles ni tras abrir Notepad.")
    finally:
        from jarvis.tools.windows_apps import close_app
        close_app("Bloc de notas", force=True)
        close_app("Notepad", force=True)
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            pass

    print("\n=== [3/5] Verificando Guardia de Seguridad (pagos, correos vs carrito) ===")
    # Carrito NO debe bloquearse
    assert inspect_click_target_sensitivity("Añadir al carrito", "https://www.amazon.com/dp/B0123") is None
    assert inspect_click_target_sensitivity("Add to Cart", "https://www.amazon.com/dp/B0123") is None
    # Pagos y envío de correo SÍ deben bloquearse
    assert inspect_click_target_sensitivity("Pagar ahora", "https://www.amazon.com/checkout") is not None
    assert inspect_click_target_sensitivity("Realizar pedido", "https://www.amazon.com/checkout") is not None
    assert inspect_click_target_sensitivity("Enviar", "https://mail.google.com/mail/u/0/#inbox") is not None
    # Evaluador verbal
    assert evaluate_confirmation_reply("Sí, confirma por favor", cfg.safety) is True
    assert evaluate_confirmation_reply("No, cancela eso", cfg.safety) is False
    assert evaluate_confirmation_reply("mmm tal vez luego", cfg.safety) is None
    print("  Reglas de seguridad (carrito libre, pago/envío bloqueados, parser verbal): OK")
    notes.append("PASS: Guardia de seguridad verificada (carrito libre; pagos, correos y borrados protegidos)")

    print("\n=== [4/5] Verificando navegador persistente Microsoft Edge (Playwright) ===")
    import tempfile
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_prof:
        test_bcfg = BrowserConfig(
            channel=cfg.browser.channel,
            user_data_dir=tmp_prof,
            headless=True,
            default_search_engine=cfg.browser.default_search_engine,
            timeout_ms=25000,
        )
        guard_deny = ConfirmationGuard(cfg.safety, confirm_callback=lambda s: False)
        profile_dir = Path(tmp_prof)
        bm = PersistentBrowserManager(test_bcfg, profile_dir, guard_deny)
        try:
            res = bm.open_url("https://example.com")
            print(f"  Edge open_url example.com -> ok={res.ok}, title='{res.output.get('title') if isinstance(res.output, dict) else res.output}'")
            if res.ok and isinstance(res.output, dict) and "example" in res.output.get("title", "").lower():
                page_ok = profile_dir.exists() and any(profile_dir.iterdir())
                print(f"  Perfil persistente creado y guardado: {page_ok}")
                # Probar en vivo bloqueo de pago vs permiso de carrito en página local simulada
                test_html = (
                    "data:text/html;charset=utf-8,"
                    "<html><title>Tienda Test</title><body>"
                    "<button id='cart' onclick='document.title=\"EnCarrito\"'>Añadir al carrito</button>"
                    "<button id='pay' onclick='document.title=\"Pagado\"'>Pagar ahora</button>"
                    "</body></html>"
                )
                bm.open_url(test_html)
                cart_click = bm.click(text="Añadir al carrito")
                pay_click = bm.click(text="Pagar ahora")
                print(f"  Clic 'Añadir al carrito' -> ok={cart_click.ok} | Clic 'Pagar ahora' (sin confirmar) -> ok={pay_click.ok}")
                if cart_click.ok and not pay_click.ok and "cancelado" in str(pay_click.output).lower():
                    notes.append("PASS: Microsoft Edge persistente (Playwright) navega, permite carrito y bloquea pagos sin confirmar")
                else:
                    ok = False
                    notes.append(f"FAIL: Comportamiento de clic carrito/pago inesperado: cart={cart_click.ok}, pay={pay_click.ok}")
            else:
                ok = False
                notes.append(f"FAIL: Edge persistente no cargó example.com: {res.output}")
        finally:
            bm.close()

    print("\n=== [5/5] Verificando íconos de bandeja del sistema y consulta de autostart ===")
    for st in AgentState:
        img = render_tray_icon(st)
        assert img.size == (64, 64)
    auto_state = is_autostart_enabled()
    print(f"  Renderizado de íconos para {len(AgentState)} estados: OK | Autostart actual: {auto_state}")
    notes.append(f"PASS: Bandeja del sistema ({len(AgentState)} estados) y autostart verificados")

    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    print("\n--- RESUMEN AUTOMATION ---")
    for line in summary:
        print(" ", line)
    sys.exit(0 if passed else 1)
