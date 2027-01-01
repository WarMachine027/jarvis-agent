"""Suite de pruebas para la Arquitectura de Voz en Tiempo Real 2027.

Valida las 5 mejoras inspiradas en `huggingface/speech-to-speech` (0 deps extra, 0 MB VRAM):
1. Silero VAD v6 ONNX en streaming (`jarvis/voice/vad.py`).
2. Nivelador RMS streaming con limitador soft-knee -1 dBFS (`jarvis/voice/leveler.py`).
3. Monitor de interrupción por voz Barge-in con protección contra falsas interrupciones (`jarvis/voice/barge_in.py`).
4. Perfilador de latencia por turno y estadísticas (`jarvis/voice/turn_latency.py`).
5. Servidor WebSocket RFC 6455 OpenAI Realtime API local `/v1/realtime` (`jarvis/core/realtime_ws.py`).
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def _ws_client_send_text(sock: socket.socket, text: str) -> None:
    payload = text.encode("utf-8")
    mask = os.urandom(4)
    n = len(payload)
    hdr = bytearray([0x81])
    if n < 126:
        hdr.append(0x80 | n)
    elif n < 65536:
        hdr.append(0x80 | 126)
        hdr.extend(struct.pack("!H", n))
    else:
        hdr.append(0x80 | 127)
        hdr.extend(struct.pack("!Q", n))
    hdr.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    sock.sendall(bytes(hdr) + masked)


def _ws_client_recv_event(sock: socket.socket) -> dict:
    def _rx(k: int) -> bytes:
        buf = bytearray()
        while len(buf) < k:
            ch = sock.recv(k - len(buf))
            if not ch:
                raise ConnectionError("EOF en WebSocket")
            buf.extend(ch)
        return bytes(buf)

    h = _rx(2)
    length = h[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _rx(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _rx(8))[0]
    data = _rx(length)
    return json.loads(data.decode("utf-8"))


def run_tests() -> tuple[bool, list[str]]:
    ok = True
    notes: list[str] = []

    def _check(name: str, fn) -> None:
        nonlocal ok
        try:
            detail = fn()
            notes.append(f"PASS: {name}" + (f" ({detail})" if detail else ""))
        except Exception as exc:
            ok = False
            notes.append(f"FAIL: {name} -> {type(exc).__name__}: {exc}")

    # 1. Silero VAD v6 ONNX streaming
    def _t_silero():
        from jarvis.voice.vad import SileroVADStream

        vad = SileroVADStream()
        assert vad.available, "Silero VAD ONNX debe cargar desde faster-whisper"
        silence = np.zeros(1600, dtype=np.int16)
        t0 = time.perf_counter()
        p_sil = vad.process_pcm16(silence, sample_rate=16000)
        ms = (time.perf_counter() - t0) * 1000.0
        assert 0.0 <= p_sil < 0.30, f"probabilidad de silencio demasiado alta: {p_sil}"
        # Test resampling path (24 kHz -> 16 kHz)
        sil_24k = np.zeros(2400, dtype=np.int16)
        p_24k = vad.process_pcm16(sil_24k, sample_rate=24000)
        assert 0.0 <= p_24k < 0.30, f"probabilidad 24kHz inesperada: {p_24k}"
        vad.reset()
        return f"p_sil={p_sil:.3f}, p_24k={p_24k:.3f}, 100ms_chunk={ms:.2f}ms"

    _check("Silero VAD v6 ONNX streaming", _t_silero)

    # 2. SpeechLeveler RMS normalization + -1 dBFS ceiling
    def _t_leveler():
        from jarvis.voice.leveler import SpeechLeveler, level_speech_f32

        sr = 24000
        t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
        sine = np.sin(2.0 * np.pi * 220.0 * t).astype(np.float32)

        # Quiet speech (-30 dBFS -> boosted toward -16 dBFS, clamped max +9 dB => ~-21 dBFS)
        quiet = sine * float(10 ** (-30 / 20))
        q_out = level_speech_f32(quiet, sr, target_dbfs=-16.0)
        assert np.all(np.isfinite(q_out))
        q_rms_db = 20.0 * np.log10(float(np.sqrt(np.mean(q_out**2))) + 1e-12)
        assert q_rms_db > -25.0, f"audio bajo no fue amplificado: {q_rms_db:.1f} dBFS"

        # Loud speech (-4 dBFS -> attenuated & strictly limited <= -1 dBFS = 0.8913)
        loud = sine * 0.98
        l_out = level_speech_f32(loud, sr, target_dbfs=-16.0)
        assert np.all(np.isfinite(l_out))
        assert float(np.max(np.abs(l_out))) <= 0.892, f"pico superó -1 dBFS: {np.max(np.abs(l_out)):.4f}"

        # Stateful carry-over across 2 calls
        lv = SpeechLeveler(target_dbfs=-16.0)
        a = lv.process(quiet, sr)
        b = lv.process(loud, sr)
        assert a.shape == quiet.shape and b.shape == loud.shape
        return f"quiet->{q_rms_db:.1f}dBFS, loud_pk={float(np.max(np.abs(l_out))):.3f}"

    _check("SpeechLeveler RMS (-16 dBFS / -1 dBFS peak)", _t_leveler)

    # 3. VoiceBargeInMonitor (false-interruption rejection + bleed guard + real trigger)
    def _t_barge_in():
        from jarvis.voice.barge_in import VoiceBargeInMonitor

        hits = []
        mon = VoiceBargeInMonitor(
            sample_rate=16000,
            noise_floor=280.0,
            speech_threshold=0.70,
            min_speech_ms=320,
            bleed_ratio=1.65,
            frame_ms=80,
            on_interrupt=lambda: hits.append(1),
        )
        loud_frame = np.full(1280, 2200, dtype=np.int16)
        bleed_frame = np.full(1280, 900, dtype=np.int16)
        silent_frame = np.zeros(1280, dtype=np.int16)

        with patch.object(mon._vad, "process_pcm16", return_value=0.92):
            # a) 160 ms burst (2 frames) followed by silence -> MUST NOT trigger
            assert not mon.feed_frame(loud_frame, playback_rms=0.1)
            assert not mon.feed_frame(loud_frame, playback_rms=0.1)
            assert not mon.feed_frame(silent_frame, playback_rms=0.1)
            assert not mon.feed_frame(silent_frame, playback_rms=0.1)
            assert not mon.triggered and len(hits) == 0

            # b) Speaker bleed when playback_rms=0.80 -> min_rms ≈ 6055, so 900 MUST be rejected
            for _ in range(6):
                assert not mon.feed_frame(bleed_frame, playback_rms=0.80)
            assert not mon.triggered and len(hits) == 0

            # c) Sustained user speech (4 x 80 ms = 320 ms) -> MUST trigger + capture pre-roll
            for _ in range(4):
                mon.feed_frame(loud_frame, playback_rms=0.15)
            assert mon.triggered and len(hits) == 1
            assert mon.captured_audio.size >= 1280 * 4
        return f"triggered={mon.triggered}, captured={mon.captured_audio.size} samples"

    _check("VoiceBargeInMonitor (anti-falsas + bleed + trigger)", _t_barge_in)

    # 4. TurnLatencyTracker & TURN_LATENCY_STATS
    def _t_latency():
        from jarvis.voice.turn_latency import TurnLatencyStats, TurnLatencyTracker

        tr = TurnLatencyTracker(turn_id="t_demo", source="voice")
        tr.mark_turn_start()
        tr.mark_speech_end()
        tr.mark_stt_start()
        time.sleep(0.01)
        tr.mark_stt_end()
        tr.mark_llm_start()
        time.sleep(0.01)
        tr.mark_llm_first_token()
        tr.mark_llm_first_tts()
        tr.mark_llm_end()
        tr.mark_tts_start()
        time.sleep(0.01)
        tr.mark_tts_first_audio()
        tr.mark_turn_end("completed")
        d = tr.to_dict()
        assert d["stt_s"] is not None and d["llm_ttft_s"] is not None and d["tts_ttfa_s"] is not None
        assert d["e2e_s"] is not None and d["e2e_s"] >= 0.02
        line = tr.format_log_line()
        assert "t_demo" in line and "e2e=" in line
        assert len(tr.to_compact_json()) <= 512

        stats = TurnLatencyStats()
        stats.record(tr)
        s = stats.summary()
        assert s["count"] == 1 and s["avg_e2e_ms"] is not None and s["p50_e2e_ms"] is not None
        return line

    _check("TurnLatencyTracker & Stats", _t_latency)

    # 5. OpenAI Realtime API WebSocket (/v1/realtime) over real loopback TCP
    def _t_realtime_ws():
        from jarvis.config import load_config
        from jarvis.core.api_server import LocalOpenAIAPIServer
        from jarvis.core.state import StateManager

        cfg = load_config()
        state = StateManager()

        class _FakeAgent:
            def __init__(self):
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

            def run(self, text: str, on_event=None) -> str:
                if on_event:
                    on_event("token", {"text": "Hola "})
                    on_event("token", {"text": "2027!"})
                return "Hola 2027!"

        fake_app = SimpleNamespace(
            config=cfg,
            config_path=PROJECT_ROOT / "config.yaml",
            state=state,
            agent=_FakeAgent(),
            stt=None,
            tts=None,
            llm=SimpleNamespace(list_models=lambda: [{"name": cfg.llm.model}]),
        )
        srv = LocalOpenAIAPIServer(app=fake_app, host="127.0.0.1", port=18779)
        ok_s, msg = srv.start()
        assert ok_s, f"No se pudo iniciar API server: {msg}"
        try:
            sock = socket.create_connection(("127.0.0.1", 18779), timeout=5.0)
            sock.settimeout(5.0)
            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                "GET /v1/realtime HTTP/1.1\r\n"
                "Host: 127.0.0.1:18779\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            hdr = b""
            while b"\r\n\r\n" not in hdr:
                hdr += sock.recv(1024)
            assert b"101 Switching Protocols" in hdr, f"Handshake falló: {hdr!r}"

            # session.created
            ev1 = _ws_client_recv_event(sock)
            assert ev1["type"] == "session.created"

            # session.update -> session.updated
            _ws_client_send_text(sock, json.dumps({"type": "session.update", "session": {"modalities": ["text"]}}))
            ev2 = _ws_client_recv_event(sock)
            assert ev2["type"] == "session.updated" and ev2["session"]["modalities"] == ["text"]

            # conversation.item.create -> response.create -> deltas -> response.done with latency metadata
            _ws_client_send_text(
                sock,
                json.dumps(
                    {
                        "type": "conversation.item.create",
                        "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "saluda"}]},
                    }
                ),
            )
            ev3 = _ws_client_recv_event(sock)
            assert ev3["type"] == "conversation.item.created"

            _ws_client_send_text(sock, json.dumps({"type": "response.create", "response": {"modalities": ["text"]}}))
            seen = []
            done_ev = None
            for _ in range(12):
                ev = _ws_client_recv_event(sock)
                seen.append(ev["type"])
                if ev["type"] == "response.done":
                    done_ev = ev
                    break
            assert done_ev is not None, f"no llegó response.done, vistos={seen}"
            assert "response.audio_transcript.delta" in seen
            meta = done_ev["response"]["metadata"]["asistente_local.turn_latency"]
            meta_d = json.loads(meta)
            assert meta_d["source"] == "realtime_ws" and done_ev["response"]["status"] == "completed"

            # Close cleanly
            sock.sendall(bytes([0x88, 0x80]) + os.urandom(4))
            sock.close()
            return f"events={seen}, latency_meta_ok=True"
        finally:
            srv.stop()

    _check("OpenAI Realtime WebSocket (/v1/realtime)", _t_realtime_ws)

    return ok, notes


if __name__ == "__main__":
    passed, summary = run_tests()
    for line in summary:
        print(line)
    sys.exit(0 if passed else 1)
