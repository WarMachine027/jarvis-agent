"""Guardia determinista de seguridad para confirmar acciones sensibles por voz.

Intercepta acciones irreversibles (enviar correos, confirmar pagos/compras,
borrar archivos o pulsar botones de pago/envío en el navegador) y exige
confirmación verbal explícita antes de ejecutarlas.
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from jarvis.config import SafetyConfig

logger = logging.getLogger(__name__)

# Patrones que SIEMPRE requieren confirmación al pulsar un botón/elemento web
SENSITIVE_CLICK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(pagar|pagar ahora|realizar pedido|finalizar compra|confirmar pedido|"
            r"confirmar compra|completar compra|comprar ahora|tramitar pedido|"
            r"place order|place your order|pay now|buy now|complete purchase|"
            r"confirm payment|submit order|proceed to payment)\b",
            re.IGNORECASE,
        ),
        "confirmar un pago o compra",
    ),
    (
        re.compile(
            r"\b(enviar correo|enviar mensaje|enviar|send email|send message|^send$)\b",
            re.IGNORECASE,
        ),
        "enviar un correo o mensaje",
    ),
    (
        re.compile(
            r"\b(eliminar cuenta|borrar permanentemente|vaciar papelera|delete permanently|"
            r"delete account|remove permanently)\b",
            re.IGNORECASE,
        ),
        "eliminar datos de forma permanente",
    ),
]

# Patrones explícitamente PERMITIDOS (ej. añadir al carrito NO debe bloquearse)
SAFE_CART_PATTERNS: re.Pattern[str] = re.compile(
    r"\b(añadir al carrito|agregar al carrito|añadir a la cesta|agregar a la cesta|"
    r"add to cart|add to bag|add to basket|ver carrito|ir al carrito)\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s,]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def evaluate_confirmation_reply(reply_text: str, config: SafetyConfig) -> Optional[bool]:
    """Evalúa si una respuesta verbal/escrita confirma (True), cancela (False) o es ambigua (None)."""
    norm = _normalize(reply_text)
    if not norm:
        return None

    # Primero revisamos cancelación para priorizar seguridad si el usuario duda ("no, cancela")
    for phrase in config.cancel_phrases:
        p = _normalize(phrase)
        if p and (norm == p or re.search(rf"\b{re.escape(p)}\b", norm)):
            return False

    for phrase in config.confirm_phrases:
        p = _normalize(phrase)
        if p and (norm == p or re.search(rf"\b{re.escape(p)}\b", norm)):
            return True

    return None


def inspect_click_target_sensitivity(label: str, url: str = "") -> Optional[str]:
    """Determina si hacer clic en un botón/elemento web es una acción sensible.

    Retorna una descripción de la razón si requiere confirmación, o None si es seguro.
    Añadir al carrito siempre se permite sin bloqueo.
    """
    if not label:
        return None
    if SAFE_CART_PATTERNS.search(label):
        return None

    is_webmail = any(
        host in (url or "").lower()
        for host in ("mail.google.com", "outlook.live.com", "outlook.office.com", "mail.yahoo.com", "proton.me")
    )

    for pattern, reason in SENSITIVE_CLICK_PATTERNS:
        if pattern.search(label):
            # Si es simplemente "enviar" / "send", exigimos confirmación sobre todo en webmail o formularios sensibles
            if reason == "enviar un correo o mensaje" and not is_webmail:
                if re.search(r"\b(enviar correo|enviar mensaje|send email|send message)\b", label, re.IGNORECASE):
                    return reason
                # En tiendas, un botón "Enviar" puede ser un buscador; si dice exactamente "Enviar" en webmail sí bloquea
                continue
            return reason
    return None


# Callback provisto por la capa de voz/CLI: (summary_es) -> bool
ConfirmationCallback = Callable[[str], bool]


class ConfirmationGuard:
    """Ejecuta el protocolo de confirmación antes de acciones irreversibles.

    Incluye modo proactivo fail-closed (OpenJarvis #1638) para que tareas
    programadas/desatendidas no ejecuten acciones sensibles sin aprobación explícita.
    """

    def __init__(
        self,
        config: SafetyConfig,
        confirm_callback: Optional[ConfirmationCallback] = None,
    ) -> None:
        self.config = config
        self._callback: Optional[ConfirmationCallback] = confirm_callback
        self._tls = threading.local()
        self._pending_proactive: list[str] = []
        self._lock = threading.RLock()

    @property
    def confirm_callback(self) -> Optional[ConfirmationCallback]:
        return self._callback

    @confirm_callback.setter
    def confirm_callback(self, callback: Optional[ConfirmationCallback]) -> None:
        self._callback = callback

    def set_callback(self, callback: Optional[ConfirmationCallback]) -> None:
        self._callback = callback

    @property
    def is_proactive(self) -> bool:
        return bool(getattr(self._tls, "proactive", False))

    @contextmanager
    def proactive_context(self) -> Iterator[None]:
        prev = getattr(self._tls, "proactive", False)
        self._tls.proactive = True
        try:
            yield
        finally:
            self._tls.proactive = prev

    def pop_pending_proactive(self) -> list[str]:
        with self._lock:
            items = list(self._pending_proactive)
            self._pending_proactive.clear()
            return items

    def request_confirmation(self, action_summary: str) -> bool:
        """Solicita confirmación explícita al usuario.

        Si require_confirmation está activo y no hay callback configurado, o si corre en
        modo proactivo desatendido, deniega por defecto (fail-safe).
        """
        if not self.config.require_confirmation:
            return True

        if self.is_proactive:
            logger.warning("ACCIÓN PROACTIVA BLOQUEADA (requiere aprobación del usuario): %s", action_summary)
            with self._lock:
                self._pending_proactive.append(action_summary)
                if len(self._pending_proactive) > 25:
                    self._pending_proactive = self._pending_proactive[-25:]
            return False

        logger.warning("CONFIRMACIÓN REQUERIDA: %s", action_summary)
        if self._callback is None:
            logger.error("No hay callback de confirmación registrado; acción bloqueada por seguridad.")
            return False

        approved = bool(self._callback(action_summary))
        logger.info("Resultado de confirmación para '%s': %s", action_summary, "APROBADA" if approved else "CANCELADA")
        return approved
