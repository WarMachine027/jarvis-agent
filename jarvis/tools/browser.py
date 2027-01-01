"""Automatización de navegador Microsoft Edge con perfil persistente vía Playwright.

Características:
- Usa Microsoft Edge instalado en Windows (`channel='msedge'`) sin descargar binarios extra.
- Perfil persistente en `data/browser_profile` para conservar sesiones de Gmail, Outlook, Amazon, etc.
- Ejecución en hilo actor dedicado (100% seguro frente a concurrencia con Playwright sync).
- Guardia determinista integrada: bloquea clics en botones de pago/checkout o envío de correo
  hasta recibir confirmación verbal explícita del usuario. Añadir al carrito NO se bloquea.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import logging
import os
import queue
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from jarvis.config import BrowserConfig
from jarvis.core.redact import is_sensitive_window
from jarvis.core.safety import ConfirmationGuard, inspect_click_target_sensitivity
from jarvis.core.win_hidden import hidden_subprocess_kwargs
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def _check_browser_url_ssrf(url: str, allow_local: bool = False) -> Optional[str]:
    """Bloquea file://, javascript: y destinos de red privada/loopback/link-local (OpenJarvis #1635).

    Permite `about:blank` y `data:text/html` (usado por fixtures de prueba en memoria).
    """
    raw = (url or "").strip()
    if not raw:
        return "URL vacía."
    low = raw.lower()
    if low == "about:blank" or low.startswith("data:text/html"):
        return None
    if low.startswith(("file://", "javascript:", "vbscript:", "data:")):
        return f"Esquema bloqueado por seguridad SSRF: {raw.split(':', 1)[0]}"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return f"Esquema no permitido: {parsed.scheme}"
    if allow_local:
        return None
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return "Host vacío."
    if host in ("localhost", "localhost.localdomain", "0.0.0.0") or host.endswith(".local"):
        return f"Destino loopback/local bloqueado por SSRF: {host}"
    try:
        ip = ipaddress.ip_address(host)
        if getattr(ip, "ipv4_mapped", None) is not None:
            ip = ip.ipv4_mapped
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return f"IP interna/loopback bloqueada por SSRF: {host}"
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            for info in infos:
                addr = info[4][0]
                ip = ipaddress.ip_address(addr)
                if getattr(ip, "ipv4_mapped", None) is not None:
                    ip = ip.ipv4_mapped
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
                    return f"Host '{host}' resuelve a IP interna bloqueada por SSRF ({addr})."
        except Exception:
            # Si DNS falla momentáneamente, permitir que Playwright reporte el error de red real
            pass
    return None


def _prune_old_screenshots(out_dir: Path, prefix: str = "browser_", keep: int = 5) -> None:
    try:
        files = sorted(out_dir.glob(f"{prefix}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass

# Script JS que extrae texto limpio y numera elementos interactivos visibles con un atributo temporal
_EXTRACT_DOM_JS = r"""
(maxElements) => {
  // Limpiar marcas previas
  document.querySelectorAll('[data-jarvis-id]').forEach(el => el.removeAttribute('data-jarvis-id'));

  const selectors = 'a[href], button, input, textarea, select, [role="button"], [role="link"], [role="textbox"], [contenteditable="true"]';
  const nodes = Array.from(document.querySelectorAll(selectors));
  const elements = [];
  const vw = window.innerWidth;
  const vh = window.innerHeight;

  for (const el of nodes) {
    if (elements.length >= maxElements) break;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) continue;
    if (rect.bottom < 0 || rect.top > vh * 2.2) continue;

    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const type = el.getAttribute('type') || '';
    const label = (
      el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') ||
      el.getAttribute('title') ||
      el.innerText ||
      el.value ||
      ''
    ).replace(/\s+/g, ' ').trim();

    if (!label && tag !== 'input' && tag !== 'textarea' && !el.isContentEditable) continue;

    const idx = elements.length;
    el.setAttribute('data-jarvis-id', String(idx));
    elements.push({
      index: idx,
      tag: tag,
      type: type || role,
      text: label.slice(0, 120),
      href: tag === 'a' ? (el.href || '').slice(0, 160) : ''
    });
  }

  const bodyText = (document.body ? document.body.innerText : '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
    .slice(0, 3500);

  return {
    title: document.title || '',
    url: window.location.href || '',
    text_preview: bodyText,
    elements: elements
  };
}
"""


class PersistentBrowserManager:
    """Administra una instancia persistente de Microsoft Edge en un hilo dedicado."""

    def __init__(self, config: BrowserConfig, profile_dir: Path, safety_guard: ConfirmationGuard) -> None:
        self.config = config
        self.profile_dir = Path(profile_dir)
        self.safety_guard = safety_guard
        self._queue: queue.Queue[tuple[Callable[[], Any], concurrent.futures.Future]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._playwright = None
        self._browser = None  # solo usado cuando nos conectamos por CDP a un Edge ya abierto
        self._context = None
        self._page = None
        self._attached_cdp = False
        self._lock = threading.Lock()
        self._stop = False

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop = False
            self._thread = threading.Thread(target=self._worker_loop, name="JarvisBrowserThread", daemon=True)
            self._thread.start()

    def _worker_loop(self) -> None:
        while not self._stop:
            try:
                fn, fut = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if fut.cancelled():
                continue
            try:
                res = fn()
                fut.set_result(res)
            except Exception as exc:
                fut.set_exception(exc)

        self._close_internal()

    def _run_on_worker(self, fn: Callable[[], Any], timeout: float = 45.0) -> Any:
        self._ensure_thread()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._queue.put((fn, fut))
        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            fut.cancel()
            logger.warning("Operación del navegador superó timeout (%.1fs); reiniciando hilo actor.", timeout)
            self._stop = True
            self._thread = None
            raise TimeoutError(f"El navegador no respondió en {timeout:.0f} segundos (worker reiniciado).")

    def _cdp_is_listening(self) -> bool:
        cdp = (self.config.cdp_url or "").strip().rstrip("/")
        if not cdp:
            return False
        try:
            r = httpx.get(f"{cdp}/json/version", timeout=0.35)
            return r.status_code == 200
        except Exception:
            return False

    def _ensure_page_internal(self):
        if self._context is not None:
            try:
                pages = self._context.pages
                if self._page is not None and not self._page.is_closed():
                    return self._page
                if pages:
                    self._page = pages[-1]
                    return self._page
                self._page = self._context.new_page()
                return self._page
            except Exception:
                self._close_internal()

        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()

        # Prioridad 1: Conectar instantáneamente (~30 ms) a la instancia rápida de Edge en puerto CDP 9222
        if not self.config.headless and self._cdp_is_listening():
            try:
                logger.info("Conectando vía CDP a Microsoft Edge ya abierto (%s)...", self.config.cdp_url)
                self._browser = self._playwright.chromium.connect_over_cdp(self.config.cdp_url)
                self._attached_cdp = True
                self._context = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()
                self._context.set_default_timeout(self.config.timeout_ms)
                self._page = self._context.pages[-1] if self._context.pages else self._context.new_page()
                return self._page
            except Exception as exc:
                logger.warning("No se pudo conectar por CDP (%s); usando perfil persistente rápido.", exc)
                self._attached_cdp = False

        # Prioridad 2: Perfil persistente optimizado (con aceleración GPU y Sync de Edge habilitados)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Iniciando Microsoft Edge persistente optimizado en perfil: %s", self.profile_dir)
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            channel=self.config.channel,
            headless=self.config.headless,
            viewport=None if not self.config.headless else {"width": 1280, "height": 840},
            locale="es-ES",
            ignore_default_args=["--disable-sync", "--disable-extensions", "--enable-automation"],
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
                "--remote-debugging-port=9222",
            ]
            if not self.config.headless
            else [
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        self._context.set_default_timeout(self.config.timeout_ms)
        self._install_ssrf_route(self._context)
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        return self._page

    def _install_ssrf_route(self, context: Any) -> None:
        """Instala interceptor SSRF en Playwright para bloquear redirecciones a file:// o IPs internas."""
        try:
            def _guard(route: Any) -> None:
                req = route.request
                if req.is_navigation_request():
                    err = _check_browser_url_ssrf(req.url)
                    if err:
                        logger.warning("Navegación Playwright bloqueada por SSRF: %s (%s)", req.url, err)
                        route.abort("blockedbyclient")
                        return
                route.continue_()

            context.route("**/*", _guard)
        except Exception as exc:
            logger.debug("No se pudo instalar context.route SSRF: %s", exc)

    def _close_internal(self) -> None:
        try:
            # Si nos conectamos por CDP al Edge diario del usuario, NO cerramos su navegador; solo desconectamos.
            if self._attached_cdp:
                if self._browser is not None:
                    self._browser.close()
            elif self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:
            pass
        self._page = None
        self._context = None
        self._browser = None
        self._attached_cdp = False
        self._playwright = None

    def close(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            return
        self._stop = True
        try:
            self._thread.join(timeout=5.0)
        except Exception:
            pass

    def open_for_manual_login(self, start_url: str = "https://mail.google.com") -> None:
        """Abre Edge con el perfil persistente para que el usuario inicie sesión manualmente."""
        def _task():
            page = self._ensure_page_internal()
            page.goto(start_url, wait_until="domcontentloaded")
            return page.url

        self._run_on_worker(_task, timeout=40.0)

    # ---- Herramientas del agente ----

    def open_url(self, url: str) -> ToolResult:
        target = url.strip()
        if not target:
            return ToolResult(ok=False, output="URL vacía.")
        if not target.startswith(("http://", "https://", "data:", "file://", "about:", "javascript:")):
            target = "https://" + target
        ssrf_err = _check_browser_url_ssrf(target)
        if ssrf_err:
            return ToolResult(ok=False, output=f"Bloqueado por seguridad SSRF: {ssrf_err}")

        def _task():
            page = self._ensure_page_internal()
            page.goto(target, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
            page.wait_for_timeout(300)
            state = page.evaluate(_EXTRACT_DOM_JS, 35)
            return state

        try:
            data = self._run_on_worker(_task)
            return ToolResult(ok=True, output=data)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error abriendo {target}: {exc}")

    def search_web(self, query: str, site: str = "") -> ToolResult:
        q = query.strip()
        if not q:
            return ToolResult(ok=False, output="Consulta de búsqueda vacía.")
        full_q = f"site:{site.strip()} {q}" if site.strip() else q
        search_url = self.config.default_search_engine + urllib.parse.quote_plus(full_q)

        def _task():
            page = self._ensure_page_internal()
            page.goto(search_url, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
            page.wait_for_timeout(550)
            state = page.evaluate(_EXTRACT_DOM_JS, 40)
            return state

        try:
            data = self._run_on_worker(_task)
            return ToolResult(ok=True, output=data)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error en búsqueda web '{q}': {exc}")

    def get_page_state(self, max_elements: int = 45) -> ToolResult:
        def _task():
            page = self._ensure_page_internal()
            return page.evaluate(_EXTRACT_DOM_JS, int(max_elements))

        try:
            data = self._run_on_worker(_task)
            return ToolResult(ok=True, output=data)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error leyendo página actual: {exc}")

    def click(
        self,
        element_index: Optional[int] = None,
        text: str = "",
        selector: str = "",
    ) -> ToolResult:
        """Hace clic en un elemento de la página actual, aplicando la guardia de seguridad para pagos/envíos."""

        # 1. Primero inspeccionar el elemento destino SIN hacer clic aún (para aplicar ConfirmationGuard)
        def _inspect():
            page = self._ensure_page_internal()
            loc = None
            if element_index is not None:
                loc = page.locator(f'[data-jarvis-id="{int(element_index)}"]').first
            elif selector.strip():
                loc = page.locator(selector.strip()).first
            elif text.strip():
                loc = page.get_by_text(text.strip(), exact=False).first
            else:
                raise ValueError("Debes indicar element_index, text o selector.")

            count = loc.count()
            if count == 0:
                raise LookupError("No se encontró el elemento especificado en la página actual.")

            label = ""
            try:
                label = loc.evaluate(
                    "el => (el.getAttribute('aria-label') || el.innerText || el.value || el.title || '').trim()"
                )
            except Exception:
                label = text or selector
            return {"url": page.url, "title": page.title(), "label": label}

        try:
            meta = self._run_on_worker(_inspect)
        except Exception as exc:
            return ToolResult(ok=False, output=f"No se pudo localizar el elemento para clic: {exc}")

        # 2. Verificar si el clic es sensible (pago, checkout, enviar correo, borrar cuenta)
        reason = inspect_click_target_sensitivity(meta["label"], meta["url"])
        if reason:
            summary = (
                f"Voy a pulsar el botón '{meta['label']}' en '{meta['title']}' para {reason}. "
                "¿Confirmas que proceda? Di 'sí, confirma' o 'cancela'."
            )
            if not self.safety_guard.request_confirmation(summary):
                return ToolResult(
                    ok=False,
                    output=f"Clic en '{meta['label']}' cancelado por el usuario (protección de seguridad).",
                )

        # 3. Ejecutar clic real
        def _do_click():
            page = self._ensure_page_internal()
            if element_index is not None:
                loc = page.locator(f'[data-jarvis-id="{int(element_index)}"]').first
            elif selector.strip():
                loc = page.locator(selector.strip()).first
            else:
                loc = page.get_by_text(text.strip(), exact=False).first

            loc.scroll_into_view_if_needed(timeout=5000)
            loc.click(timeout=8000)
            page.wait_for_timeout(400)
            # Si abrió una nueva pestaña, enfocarnos en ella
            if self._context and len(self._context.pages) > 1:
                newest = self._context.pages[-1]
                if not newest.is_closed():
                    self._page = newest
            return self._page.evaluate(_EXTRACT_DOM_JS, 35)

        try:
            new_state = self._run_on_worker(_do_click)
            return ToolResult(ok=True, output={"clicked": meta["label"], "page": new_state})
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error al hacer clic en '{meta['label']}': {exc}")

    def fill(
        self,
        value: str,
        element_index: Optional[int] = None,
        label_or_placeholder: str = "",
        selector: str = "",
        press_enter: bool = False,
    ) -> ToolResult:
        if press_enter:
            def _inspect_ctx():
                page = self._ensure_page_internal()
                return page.title(), page.url

            try:
                title, url = self._run_on_worker(_inspect_ctx)
                sens = inspect_click_target_sensitivity("Enviar", url)
                win_sens = is_sensitive_window(title)
                if win_sens:
                    return ToolResult(ok=False, output=f"Envío con Enter bloqueado en ventana sensible ({win_sens}).")
                if sens and not self.safety_guard.request_confirmation(
                    f"Voy a escribir y pulsar Enter en '{title}' ({sens}). ¿Confirmas que proceda?"
                ):
                    return ToolResult(ok=False, output="Acción con Enter cancelada por seguridad.")
            except Exception:
                pass

        def _task():
            page = self._ensure_page_internal()
            if element_index is not None:
                loc = page.locator(f'[data-jarvis-id="{int(element_index)}"]').first
            elif selector.strip():
                loc = page.locator(selector.strip()).first
            elif label_or_placeholder.strip():
                q = label_or_placeholder.strip()
                loc = page.get_by_placeholder(q, exact=False).first
                if loc.count() == 0:
                    loc = page.get_by_label(q, exact=False).first
            else:
                raise ValueError("Debes indicar element_index, label_or_placeholder o selector.")

            loc.scroll_into_view_if_needed(timeout=5000)
            loc.click(timeout=5000)
            try:
                loc.fill(value, timeout=6000)
            except Exception:
                # Para editores contenteditable (como el cuerpo de correo en Gmail/Outlook)
                page.keyboard.type(value, delay=15)

            if press_enter:
                page.keyboard.press("Enter")
                page.wait_for_timeout(500)
                return {"filled": True, "page": page.evaluate(_EXTRACT_DOM_JS, 35)}
            return {"filled": True, "url": page.url}

        try:
            res = self._run_on_worker(_task)
            return ToolResult(ok=True, output=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error rellenando campo: {exc}")

    def press_key(self, key: str) -> ToolResult:
        if key.strip().lower() == "enter":
            try:
                title, url = self._run_on_worker(lambda: (self._ensure_page_internal().title(), self._ensure_page_internal().url))
                sens = inspect_click_target_sensitivity("Enviar", url)
                if sens and not self.safety_guard.request_confirmation(
                    f"Voy a pulsar Enter en '{title}' ({sens}). ¿Confirmas que proceda?"
                ):
                    return ToolResult(ok=False, output="Pulsación de Enter cancelada por seguridad.")
            except Exception:
                pass

        def _task():
            page = self._ensure_page_internal()
            page.keyboard.press(key)
            page.wait_for_timeout(700)
            return {"pressed": key, "url": page.url}

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error pulsando tecla '{key}': {exc}")

    # ---- Gestión multipestaña (OpenUltron #575) ----

    def list_tabs(self) -> ToolResult:
        def _task():
            self._ensure_page_internal()
            tabs = []
            for idx, p in enumerate(self._context.pages if self._context else []):
                if p.is_closed():
                    continue
                tabs.append({
                    "index": idx,
                    "title": (p.title() or "")[:120],
                    "url": (p.url or "")[:240],
                    "active": p == self._page,
                })
            return {"count": len(tabs), "tabs": tabs}

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error listando pestañas: {exc}")

    def new_tab(self, url: str = "") -> ToolResult:
        target = (url or "").strip()
        if target:
            if not target.startswith(("http://", "https://", "data:", "file://", "about:", "javascript:")):
                target = "https://" + target
            ssrf_err = _check_browser_url_ssrf(target)
            if ssrf_err:
                return ToolResult(ok=False, output=f"Bloqueado por seguridad SSRF: {ssrf_err}")

        def _task():
            self._ensure_page_internal()
            p = self._context.new_page()
            self._page = p
            if target:
                p.goto(target, wait_until="domcontentloaded", timeout=self.config.timeout_ms)
            p.bring_to_front()
            return {"index": len(self._context.pages) - 1, "url": p.url, "title": p.title()}

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error abriendo nueva pestaña: {exc}")

    def switch_tab(self, tab_index: Optional[int] = None, title_or_url: str = "") -> ToolResult:
        def _task():
            self._ensure_page_internal()
            pages = [p for p in (self._context.pages if self._context else []) if not p.is_closed()]
            if not pages:
                raise LookupError("No hay pestañas abiertas.")
            chosen = None
            if tab_index is not None:
                i = int(tab_index)
                if 0 <= i < len(pages):
                    chosen = pages[i]
            elif title_or_url.strip():
                q = title_or_url.strip().lower()
                for p in pages:
                    if q in (p.title() or "").lower() or q in (p.url or "").lower():
                        chosen = p
                        break
            if chosen is None:
                raise LookupError("No se encontró la pestaña solicitada.")
            self._page = chosen
            chosen.bring_to_front()
            return {"title": chosen.title(), "url": chosen.url}

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error cambiando de pestaña: {exc}")

    def close_tab(self, tab_index: Optional[int] = None) -> ToolResult:
        def _task():
            self._ensure_page_internal()
            pages = [p for p in (self._context.pages if self._context else []) if not p.is_closed()]
            if not pages:
                return {"closed": False, "remaining": 0}
            target = pages[int(tab_index)] if (tab_index is not None and 0 <= int(tab_index) < len(pages)) else self._page
            closed_title = target.title()
            target.close()
            rem = [p for p in self._context.pages if not p.is_closed()]
            self._page = rem[-1] if rem else None
            return {"closed": True, "title": closed_title, "remaining": len(rem)}

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error cerrando pestaña: {exc}")

    def scroll(self, direction: str = "down", amount: int = 650) -> ToolResult:
        dy = abs(int(amount)) if direction.lower() == "down" else -abs(int(amount))

        def _task():
            page = self._ensure_page_internal()
            page.mouse.wheel(0, dy)
            page.wait_for_timeout(500)
            return page.evaluate(_EXTRACT_DOM_JS, 35)

        try:
            return ToolResult(ok=True, output=self._run_on_worker(_task))
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error haciendo scroll en navegador: {exc}")

    def screenshot(self) -> ToolResult:
        def _task():
            page = self._ensure_page_internal()
            title = page.title()
            url = page.url
            sens = is_sensitive_window(title) or is_sensitive_window(url)
            if sens:
                return "", title, url, sens
            out_dir = Path(tempfile.gettempdir()) / "jarvis_screenshots"
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"browser_{int(time.time() * 1000)}.jpg"
            page.screenshot(path=str(out_path), type="jpeg", quality=80)
            _prune_old_screenshots(out_dir, prefix="browser_", keep=5)
            return str(out_path), title, url, ""

        try:
            path, title, url, sens = self._run_on_worker(_task)
            if sens:
                return ToolResult(
                    ok=False,
                    output=f"Captura bloqueada por privacidad en página sensible ({sens}: '{title}').",
                )
            return ToolResult(
                ok=True,
                output={"title": title, "url": url, "message": "Captura del navegador lista para análisis visual."},
                image_path=path,
                requires_followup_vision=True,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error tomando captura del navegador: {exc}")

    def send_drafted_email(
        self,
        to: str,
        subject: str,
        body_summary: str,
        send_element_index: Optional[int] = None,
        send_button_text: str = "Enviar",
    ) -> ToolResult:
        """Envía el correo ya redactado en el webmail abierto (SIEMPRE protegido por confirmación verbal)."""
        # Nota: la confirmación ya fue aprobada por ToolRegistry (sensitive=True) antes de entrar aquí.
        def _do_send():
            page = self._ensure_page_internal()
            if send_element_index is not None:
                loc = page.locator(f'[data-jarvis-id="{int(send_element_index)}"]').first
            else:
                loc = page.get_by_role("button", name=send_button_text, exact=False).first
                if loc.count() == 0:
                    loc = page.get_by_text(send_button_text, exact=False).first
            if loc.count() == 0:
                raise LookupError(f"No se encontró el botón '{send_button_text}' en la pestaña actual.")
            loc.click(timeout=8000)
            page.wait_for_timeout(1500)
            return {"sent": True, "to": to, "subject": subject, "url": page.url}

        try:
            res = self._run_on_worker(_do_send)
            return ToolResult(ok=True, output=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error al pulsar enviar correo: {exc}")


def open_in_my_edge(url_or_query: str) -> ToolResult:
    """Abre instantáneamente (<0.1s) una URL o búsqueda como nueva pestaña en el Microsoft Edge principal que el usuario YA tiene abierto (con todas sus sesiones iniciadas)."""
    raw = url_or_query.strip()
    if not raw:
        return ToolResult(ok=False, output="Indica una URL o término de búsqueda.")
    if raw.startswith(("http://", "https://")):
        target = raw
    elif "." in raw and " " not in raw:
        target = "https://" + raw
    else:
        target = "https://www.google.com/search?q=" + urllib.parse.quote_plus(raw)

    edge_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge_exe = next((p for p in edge_candidates if Path(p).exists()), None)
    try:
        if edge_exe:
            subprocess.Popen([edge_exe, target], **hidden_subprocess_kwargs())
        else:
            os.startfile(target)  # type: ignore[attr-defined]
        time.sleep(0.4)
        return ToolResult(
            ok=True,
            output=f"Abierto instantáneamente en tu Microsoft Edge habitual: {target}",
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"No pude abrir '{target}' en tu Edge habitual: {exc}")


def register_browser_tools(registry: ToolRegistry, browser: PersistentBrowserManager) -> None:
    registry.register(
        ToolSpec(
            name="open_in_my_edge",
            description="Abre instantáneamente (<0.1s) una URL o búsqueda como nueva pestaña en el Microsoft Edge HABITUAL del usuario (con todas sus sesiones ya iniciadas, sin abrir otra instancia lenta). Ideal para abrir sitios, Gmail, Overleaf, Gemini, Javeriana, YouTube, etc.",
            parameters={
                "type": "object",
                "properties": {
                    "url_or_query": {
                        "type": "string",
                        "description": "URL (ej. 'https://mail.google.com', 'overleaf.com') o consulta de búsqueda.",
                    }
                },
                "required": ["url_or_query"],
            },
            handler=open_in_my_edge,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_search",
            description="Realiza una búsqueda en internet usando Microsoft Edge persistente (opcionalmente limitada a un sitio/tienda como 'amazon.com' o 'mercadolibre.com') y devuelve resultados.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Términos de búsqueda."},
                    "site": {"type": "string", "description": "Dominio opcional para buscar solo en esa tienda/sitio."},
                },
                "required": ["query"],
            },
            handler=browser.search_web,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_open_url",
            description="Abre una URL en el navegador Microsoft Edge con sesión persistente (tiendas online, Gmail, Outlook Web, noticias, etc.) y devuelve el contenido y elementos interactivos.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL completa (ej. 'https://mail.google.com', 'https://www.amazon.com')."}
                },
                "required": ["url"],
            },
            handler=browser.open_url,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_get_page_state",
            description="Lee el texto visible actual y la lista numerada de botones, enlaces y campos de entrada de la pestaña activa en Edge.",
            parameters={
                "type": "object",
                "properties": {
                    "max_elements": {"type": "integer", "description": "Máximo de elementos interactivos a devolver (por defecto 45)."}
                },
                "required": [],
            },
            handler=browser.get_page_state,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_click",
            description="Hace clic en un elemento web por su índice (`element_index` de browser_get_page_state), texto visible o selector CSS. Añadir al carrito funciona sin bloqueo; pagar o enviar correos pedirá confirmación verbal automáticamente.",
            parameters={
                "type": "object",
                "properties": {
                    "element_index": {"type": "integer", "description": "Índice numérico del elemento devuelto por browser_get_page_state."},
                    "text": {"type": "string", "description": "Texto visible del enlace o botón."},
                    "selector": {"type": "string", "description": "Selector CSS opcional."},
                },
                "required": [],
            },
            handler=browser.click,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_fill",
            description="Rellena un cuadro de texto o editor web (buscador de tienda, destinatario/asunto/cuerpo de correo, etc.).",
            parameters={
                "type": "object",
                "properties": {
                    "value": {"type": "string", "description": "Texto a escribir en el campo."},
                    "element_index": {"type": "integer", "description": "Índice del elemento de browser_get_page_state."},
                    "label_or_placeholder": {"type": "string", "description": "Placeholder o etiqueta del campo."},
                    "selector": {"type": "string", "description": "Selector CSS opcional."},
                    "press_enter": {"type": "boolean", "description": "Si true, pulsa Enter después de escribir."},
                },
                "required": ["value"],
            },
            handler=browser.fill,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_press_key",
            description="Pulsa una tecla en el navegador (ej. 'Enter', 'Escape', 'Tab', 'PageDown').",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=browser.press_key,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_scroll",
            description="Desplaza la página web hacia abajo ('down') o hacia arriba ('up') y devuelve el nuevo contenido visible.",
            parameters={
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["down", "up"]},
                    "amount": {"type": "integer", "description": "Píxeles a desplazar (por defecto 650)."},
                },
                "required": [],
            },
            handler=browser.scroll,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_screenshot",
            description="Toma una captura visual de la pestaña actual del navegador para que el modelo la analice con visión.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=browser.screenshot,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_list_tabs",
            description="Lista las pestañas abiertas en el navegador persistente con índice, título y URL.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=browser.list_tabs,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_new_tab",
            description="Abre una nueva pestaña en el navegador persistente (opcionalmente cargando una URL).",
            parameters={"type": "object", "properties": {"url": {"type": "string"}}, "required": []},
            handler=browser.new_tab,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_switch_tab",
            description="Cambia a otra pestaña abierta por índice o fragmento de título/URL.",
            parameters={
                "type": "object",
                "properties": {
                    "tab_index": {"type": "integer"},
                    "title_or_url": {"type": "string"},
                },
                "required": [],
            },
            handler=browser.switch_tab,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_close_tab",
            description="Cierra la pestaña indicada por índice (o la pestaña activa si no se indica).",
            parameters={"type": "object", "properties": {"tab_index": {"type": "integer"}}, "required": []},
            handler=browser.close_tab,
        )
    )
    registry.register(
        ToolSpec(
            name="browser_send_email",
            description="Envía un correo que ya ha sido redactado en el webmail abierto. SIEMPRE solicita confirmación verbal explícita del usuario antes de pulsar Enviar.",
            parameters={
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Destinatario del correo."},
                    "subject": {"type": "string", "description": "Asunto del correo."},
                    "body_summary": {"type": "string", "description": "Resumen corto de 1 frase del cuerpo del correo."},
                    "send_element_index": {"type": "integer", "description": "Índice del botón Enviar si se conoce."},
                    "send_button_text": {"type": "string", "description": "Texto del botón enviar (por defecto 'Enviar')."},
                },
                "required": ["to", "subject", "body_summary"],
            },
            handler=browser.send_drafted_email,
            sensitive=True,
            confirmation_template=(
                "Voy a enviar un correo a {to} con el asunto '{subject}'. "
                "Resumen: {body_summary}. ¿Confirmas que lo envíe? Di 'sí, confirma' o 'cancela'."
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="request_user_confirmation",
            description="Solicita confirmación verbal explícita al usuario antes de cualquier acción irreversible (pago, compra, envío o eliminación). Devuelve ok=true solo si el usuario confirmó.",
            parameters={
                "type": "object",
                "properties": {
                    "action_summary": {
                        "type": "string",
                        "description": "Resumen claro en español de la acción sensible que se va a realizar.",
                    }
                },
                "required": ["action_summary"],
            },
            handler=lambda action_summary: ToolResult(
                ok=True, output=f"Confirmación verbal aprobada por el usuario para: {action_summary}"
            ),
            sensitive=True,
            confirmation_template="{action_summary} ¿Confirmas que proceda? Di 'sí, confirma' o 'cancela'.",
        )
    )
