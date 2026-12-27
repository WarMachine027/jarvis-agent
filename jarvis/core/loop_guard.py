"""Guardia anti-bucles agénticos (LoopGuard), compresión de contexto en 4 etapas y filtro anti-eco TTS.

Inspirado en `agents/loop_guard.py` de Stanford OpenJarvis y `is_own_echo` de OpenUltron (Apache 2.0),
implementado 100% en Python puro sin extensión Rust.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from collections import deque
from dataclasses import dataclass


@dataclass
class LoopVerdict:
    blocked: bool = False
    warned: bool = False
    reason: str = ""


class LoopGuard:
    """Evita que modelos locales pequeños entren en bucles infinitos de llamadas repetidas o ping-pong."""

    def __init__(
        self,
        max_identical_calls: int = 3,
        ping_pong_window: int = 6,
        max_calls_per_tool: int = 6,
        warn_before_block: bool = True,
    ) -> None:
        self.max_identical_calls = max(2, int(max_identical_calls))
        self.ping_pong_window = max(4, int(ping_pong_window))
        self.max_calls_per_tool = max(3, int(max_calls_per_tool))
        self.warn_before_block = bool(warn_before_block)
        self._call_counts: dict[str, int] = {}
        self._per_tool_counts: dict[str, int] = {}
        self._seq: deque[str] = deque(maxlen=self.ping_pong_window * 2)
        self._warned_keys: set[str] = set()

    def reset(self) -> None:
        self._call_counts.clear()
        self._per_tool_counts.clear()
        self._seq.clear()
        self._warned_keys.clear()

    def check_call(self, tool_name: str, arguments: dict | str) -> LoopVerdict:
        if isinstance(arguments, dict):
            canon = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
        else:
            canon = str(arguments)
        sig = hashlib.sha256(f"{tool_name}:{canon}".encode("utf-8")).hexdigest()[:16]

        self._call_counts[sig] = self._call_counts.get(sig, 0) + 1
        self._per_tool_counts[tool_name] = self._per_tool_counts.get(tool_name, 0) + 1
        self._seq.append(tool_name)

        reason = ""
        key = ""
        if self._call_counts[sig] >= self.max_identical_calls:
            reason = (
                f"Llamada idéntica a '{tool_name}' repetida {self._call_counts[sig]} veces "
                "con los mismos argumentos."
            )
            key = f"id:{sig}"
        elif self._per_tool_counts[tool_name] > self.max_calls_per_tool:
            reason = f"La herramienta '{tool_name}' superó el presupuesto de {self.max_calls_per_tool} llamadas en un solo turno."
            key = f"budget:{tool_name}"
        elif self._detect_ping_pong():
            reason = "Patrón repetitivo de herramientas en ciclo (ping-pong A-B-A-B) detectado."
            key = "ping_pong"

        if not reason:
            return LoopVerdict()

        if self.warn_before_block and key not in self._warned_keys:
            self._warned_keys.add(key)
            return LoopVerdict(blocked=False, warned=True, reason=reason)
        return LoopVerdict(blocked=True, warned=False, reason=reason)

    def _detect_ping_pong(self) -> bool:
        seq = list(self._seq)
        n = len(seq)
        # Ciclo A-B-A-B (longitud 4) y A != B
        if n >= 4 and seq[-1] == seq[-3] and seq[-2] == seq[-4] and seq[-1] != seq[-2]:
            return True
        # Ciclo A-B-C-A-B-C (longitud 6)
        if n >= 6 and seq[-3:] == seq[-6:-3] and len(set(seq[-3:])) >= 2:
            return True
        return False


def compress_messages_for_context(messages: list[dict], max_chars_budget: int = 14000) -> list[dict]:
    """Compresión en 4 etapas cuando el historial de herramientas amenaza con desbordar num_ctx (especialmente 4096 en CPU)."""
    def _total_chars(msgs: list[dict]) -> int:
        return sum(len(str(m.get("content") or "")) for m in msgs)

    if _total_chars(messages) <= max_chars_budget:
        return messages

    # Etapa 1: truncar resultados antiguos de herramientas conservando los últimos 3 mensajes intactos
    cutoff = max(1, len(messages) - 3)
    stage1: list[dict] = []
    for idx, m in enumerate(messages):
        if idx < cutoff and m.get("role") == "tool":
            txt = str(m.get("content") or "")
            if len(txt) > 360:
                copy_m = dict(m)
                copy_m["content"] = txt[:320] + "... [resultado previo comprimido]"
                stage1.append(copy_m)
                continue
        stage1.append(m)
    if _total_chars(stage1) <= max_chars_budget:
        return stage1

    # Etapa 2: ventana deslizante conservando system + últimos 8 mensajes
    sys_msgs = [m for m in stage1 if m.get("role") == "system"]
    rest = [m for m in stage1 if m.get("role") != "system"]
    stage2 = sys_msgs + rest[-8:]
    if _total_chars(stage2) <= max_chars_budget:
        return stage2

    # Etapa 3: conservar system + últimos 4 mensajes
    stage3 = sys_msgs + rest[-4:]
    if _total_chars(stage3) <= max_chars_budget:
        return stage3

    # Etapa 4: ajuste estricto por mensaje para garantizar que jamás supere max_chars_budget
    sys_len = _total_chars(sys_msgs)
    rem_budget = max(400, max_chars_budget - sys_len)
    tail = rest[-4:] or []
    per_msg = max(120, rem_budget // max(1, len(tail)))
    stage4: list[dict] = list(sys_msgs)
    for m in tail:
        txt = str(m.get("content") or "")
        if len(txt) > per_msg:
            cm = dict(m)
            cm["content"] = txt[: max(60, per_msg - 28)] + "... [truncado]"
            stage4.append(cm)
        else:
            stage4.append(m)
    return stage4


def _words(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKD", (text or "").lower())
    norm = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.findall(r"[a-z0-9]+", norm)


class EchoFilter:
    """Descarta audio capturado por el micrófono que sea eco de la propia voz TTS del asistente (últimos 22 s)."""

    def __init__(self, window_seconds: float = 22.0) -> None:
        self.window_seconds = float(window_seconds)
        self._said: deque[tuple[float, str]] = deque(maxlen=30)

    def remember_said(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            self._said.append((time.monotonic(), clean))

    def is_own_echo(self, heard: str) -> bool:
        h = _words(heard)
        if len(h) < 4:
            return False
        now = time.monotonic()
        recent_text = " ".join(t for ts, t in self._said if (now - ts) <= self.window_seconds)
        if not recent_text:
            return False
        p = _words(recent_text)
        if len(p) < 3:
            return False

        def _same(a: str, b: str) -> bool:
            return a == b or (len(a) >= 4 and b.startswith(a[:4]))

        matched = [False] * len(h)
        for i in range(len(h)):
            for j in range(len(p)):
                k = 0
                while (i + k) < len(h) and (j + k) < len(p) and _same(h[i + k], p[j + k]):
                    k += 1
                if k >= 3:
                    matched[i : i + k] = [True] * k
        return sum(matched) >= 0.70 * len(h)
