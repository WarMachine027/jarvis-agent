"""Rastreador de latencia por etapa y por turno de voz (inspirado en `huggingface/speech-to-speech`).

Mide con reloj monotónico:
- `stt_s`: tiempo de transcripción Whisper.
- `llm_ttft_s`: tiempo hasta el primer token de texto del LLM.
- `llm_first_tts_s`: tiempo hasta enviar la primera oración al motor TTS.
- `llm_total_s`: duración total del turno agéntico (incluyendo herramientas).
- `tts_ttfa_s`: tiempo hasta el primer chunk de audio reproducido (Time To First Audio).
- `e2e_s`: latencia percibida desde fin de habla hasta el primer audio de respuesta.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional


def _diff_s(start: Optional[float], end: Optional[float]) -> Optional[float]:
    if start is None or end is None:
        return None
    val = end - start
    return round(val, 4) if val >= 0.0 else None


@dataclass
class TurnLatencyTracker:
    """Cronómetro de un solo turno de voz o Realtime API."""

    turn_id: str = field(default_factory=lambda: f"turn_{uuid.uuid4().hex[:8]}")
    source: str = "voice"  # "voice" | "realtime_ws" | "text"
    status: str = "completed"
    llm_rounds: int = 0

    turn_start: Optional[float] = None
    speech_end: Optional[float] = None
    stt_start: Optional[float] = None
    stt_end: Optional[float] = None
    llm_start: Optional[float] = None
    llm_first_token: Optional[float] = None
    llm_first_tts: Optional[float] = None
    llm_end: Optional[float] = None
    tts_start: Optional[float] = None
    tts_first_audio: Optional[float] = None
    turn_end: Optional[float] = None

    def mark_turn_start(self) -> None:
        self.turn_start = time.monotonic()

    def mark_speech_end(self) -> None:
        now = time.monotonic()
        self.speech_end = now
        if self.turn_start is None:
            self.turn_start = now

    def mark_stt_start(self) -> None:
        self.stt_start = time.monotonic()

    def mark_stt_end(self) -> None:
        self.stt_end = time.monotonic()

    def mark_llm_start(self) -> None:
        self.llm_start = time.monotonic()

    def mark_llm_first_token(self) -> None:
        if self.llm_first_token is None:
            self.llm_first_token = time.monotonic()

    def mark_llm_first_tts(self) -> None:
        if self.llm_first_tts is None:
            self.llm_first_tts = time.monotonic()

    def mark_llm_end(self) -> None:
        self.llm_end = time.monotonic()

    def mark_tts_start(self) -> None:
        if self.tts_start is None:
            self.tts_start = time.monotonic()

    def mark_tts_first_audio(self) -> None:
        if self.tts_first_audio is None:
            self.tts_first_audio = time.monotonic()

    def mark_turn_end(self, status: str = "completed") -> None:
        self.turn_end = time.monotonic()
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        origin = self.speech_end if self.speech_end is not None else self.turn_start
        e2e_end = self.tts_first_audio if self.tts_first_audio is not None else self.llm_end
        return {
            "version": 1,
            "turn_id": self.turn_id,
            "source": self.source,
            "status": self.status,
            "stt_s": _diff_s(self.stt_start, self.stt_end),
            "llm_ttft_s": _diff_s(self.llm_start, self.llm_first_token),
            "llm_first_tts_s": _diff_s(self.llm_start, self.llm_first_tts),
            "llm_total_s": _diff_s(self.llm_start, self.llm_end),
            "llm_rounds": self.llm_rounds,
            "tts_ttfa_s": _diff_s(self.tts_start, self.tts_first_audio),
            "e2e_s": _diff_s(origin, e2e_end),
        }

    def to_compact_json(self) -> str:
        raw = json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False)
        return raw[:512]

    def format_log_line(self) -> str:
        d = self.to_dict()
        parts = [f"Turn {d['turn_id']} ({d['source']}) latency:"]
        for key in ("stt_s", "llm_ttft_s", "llm_first_tts_s", "llm_total_s", "tts_ttfa_s", "e2e_s"):
            val = d.get(key)
            if val is not None:
                parts.append(f"{key[:-2]}={val:.2f}s")
        if d.get("llm_rounds"):
            parts.append(f"rounds={d['llm_rounds']}")
        parts.append(f"status={d['status']}")
        return " ".join(parts)


class TurnLatencyStats:
    """Resumen en memoria de los últimos 50 turnos (0% telemetría externa)."""

    def __init__(self, maxlen: int = 50) -> None:
        self._lock = threading.Lock()
        self._records: deque[dict[str, Any]] = deque(maxlen=max(10, int(maxlen)))

    def record(self, tracker: TurnLatencyTracker) -> dict[str, Any]:
        rec = tracker.to_dict()
        with self._lock:
            self._records.append(rec)
        return rec

    def _avg_ms(self, recs: list[dict[str, Any]], key: str) -> Optional[float]:
        vals = [float(r[key]) * 1000.0 for r in recs if r.get(key) is not None]
        if not vals:
            return None
        return round(sum(vals) / len(vals), 1)

    def summary(self) -> dict[str, Any]:
        with self._lock:
            recs = list(self._records)
        if not recs:
            return {
                "count": 0,
                "last": None,
                "avg_e2e_ms": None,
                "p50_e2e_ms": None,
                "avg_stt_ms": None,
                "avg_llm_ttft_ms": None,
                "avg_tts_ttfa_ms": None,
            }
        e2es = sorted(float(r["e2e_s"]) * 1000.0 for r in recs if r.get("e2e_s") is not None)
        p50 = round(e2es[len(e2es) // 2], 1) if e2es else None
        return {
            "count": len(recs),
            "last": recs[-1],
            "avg_e2e_ms": self._avg_ms(recs, "e2e_s"),
            "p50_e2e_ms": p50,
            "avg_stt_ms": self._avg_ms(recs, "stt_s"),
            "avg_llm_ttft_ms": self._avg_ms(recs, "llm_ttft_s"),
            "avg_tts_ttfa_ms": self._avg_ms(recs, "tts_ttfa_s"),
        }


TURN_LATENCY_STATS = TurnLatencyStats()
