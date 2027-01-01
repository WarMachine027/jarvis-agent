"""Estado global hilo-seguro de Jarvis para sincronizar voz, agente y bandeja del sistema."""

from __future__ import annotations

import logging
import threading
from enum import Enum
from typing import Callable

logger = logging.getLogger(__name__)


class AgentState(str, Enum):
    STARTING = "iniciando"
    LISTENING = "escuchando"
    RECORDING = "grabando"
    THINKING = "pensando"
    EXECUTING = "ejecutando"
    SPEAKING = "hablando"
    CONFIRMING = "esperando confirmación"
    PAUSED = "pausado"
    ERROR = "error"
    STOPPED = "detenido"


StateListener = Callable[[AgentState, str], None]


class StateManager:
    """Gestiona el estado actual y notifica a suscriptores (ej. ícono de bandeja)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state: AgentState = AgentState.STARTING
        self._detail: str = "Inicializando..."
        self._paused_event = threading.Event()
        self._stop_event = threading.Event()
        self._manual_trigger_event = threading.Event()
        self._listeners: list[StateListener] = []

    @property
    def state(self) -> AgentState:
        with self._lock:
            return self._state

    @property
    def detail(self) -> str:
        with self._lock:
            return self._detail

    def subscribe(self, listener: StateListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def unsubscribe(self, listener: StateListener) -> None:
        with self._lock:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_event

    def set_state(self, state: AgentState, detail: str = "") -> None:
        with self._lock:
            self._state = state
            self._detail = detail or state.value.capitalize()
            listeners = list(self._listeners)
        logger.info("Estado -> %s (%s)", state.value, self._detail)
        for fn in listeners:
            try:
                fn(state, self._detail)
            except Exception:
                logger.exception("Error en listener de estado")

    def pause(self) -> None:
        self._paused_event.set()
        self.set_state(AgentState.PAUSED, "Escucha pausada por el usuario")

    def resume(self) -> None:
        self._paused_event.clear()
        self.set_state(AgentState.LISTENING, "Esperando activación...")

    @property
    def is_paused(self) -> bool:
        return self._paused_event.is_set()

    def request_stop(self) -> None:
        self._stop_event.set()
        self._paused_event.clear()
        self._manual_trigger_event.set()
        self.set_state(AgentState.STOPPED, "Cerrando Jarvis...")

    @property
    def should_stop(self) -> bool:
        return self._stop_event.is_set()

    def trigger_manual_listen(self) -> None:
        """Permite activar la escucha de un comando desde el menú de la bandeja."""
        self._manual_trigger_event.set()

    def consume_manual_trigger(self) -> bool:
        if self._manual_trigger_event.is_set():
            self._manual_trigger_event.clear()
            return True
        return False
