"""Servidor WebSocket RFC 6455 (100% biblioteca estándar) compatible con OpenAI Realtime API.

Permite conectar clientes y herramientas creados para la Realtime API de OpenAI directamente
al asistente local en `ws://127.0.0.1:<puerto>/v1/realtime` (sin APIs externas ni websockets extra).

Eventos soportados (cliente → servidor):
- `session.update`
- `input_audio_buffer.append` (PCM16 base64)
- `input_audio_buffer.clear`
- `input_audio_buffer.commit` (transcripción STT local con `faster-whisper`)
- `conversation.item.create` (mensaje de texto)
- `response.create` (generación LLM/agente con streaming + audio TTS opcional)
- `response.cancel` (interrupción instantánea / barge-in remoto)

Eventos emitidos (servidor → cliente):
- `session.created`, `session.updated`
- `input_audio_buffer.cleared`, `input_audio_buffer.committed`
- `conversation.item.created`, `conversation.item.input_audio_transcription.completed`
- `response.created`, `response.audio_transcript.delta`, `response.text.delta`
- `response.audio.delta`, `response.audio.done`, `response.done` (con `asistente_local.turn_latency`)
- `error`
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket
import struct
import threading
import uuid
from typing import TYPE_CHECKING, Any, Optional

import numpy as np

from jarvis.voice.turn_latency import TURN_LATENCY_STATS, TurnLatencyTracker

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_MAX_WS_PAYLOAD = 8 * 1024 * 1024  # 8 MB por frame


def _recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (socket.timeout, TimeoutError):
            raise
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def ws_read_frame(sock: socket.socket) -> Optional[tuple[int, bytes]]:
    """Lee un frame WebSocket RFC 6455. Retorna `(opcode, payload)` o `None` en cierre/EOF."""
    hdr = _recv_exact(sock, 2)
    if hdr is None:
        return None
    b0, b1 = hdr[0], hdr[1]
    opcode = b0 & 0x0F
    masked = (b1 & 0x80) != 0
    length = b1 & 0x7F

    if length == 126:
        ext = _recv_exact(sock, 2)
        if ext is None:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = _recv_exact(sock, 8)
        if ext is None:
            return None
        length = struct.unpack("!Q", ext)[0]

    if length > _MAX_WS_PAYLOAD:
        return (8, b"")  # close

    mask_key = b""
    if masked:
        mk = _recv_exact(sock, 4)
        if mk is None:
            return None
        mask_key = mk

    payload = _recv_exact(sock, length) if length > 0 else b""
    if payload is None:
        return None

    if masked and payload:
        arr = bytearray(payload)
        for i in range(len(arr)):
            arr[i] ^= mask_key[i & 3]
        payload = bytes(arr)

    return opcode, payload


def _ws_build_frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


def ws_send_text(sock: socket.socket, text: str) -> None:
    sock.sendall(_ws_build_frame(0x1, text.encode("utf-8")))


def ws_send_pong(sock: socket.socket, payload: bytes = b"") -> None:
    sock.sendall(_ws_build_frame(0xA, payload[:125]))


def ws_send_close(sock: socket.socket, code: int = 1000) -> None:
    try:
        sock.sendall(_ws_build_frame(0x8, struct.pack("!H", code)))
    except OSError:
        pass


def accept_websocket_upgrade(handler: Any) -> bool:
    """Completa el handshake HTTP 101 Switching Protocols. Retorna True si fue válido."""
    ws_key = (handler.headers.get("Sec-WebSocket-Key") or "").strip()
    if not ws_key:
        handler.send_response(400)
        handler.end_headers()
        return False
    accept = base64.b64encode(hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
    handler.send_response(101, "Switching Protocols")
    handler.send_header("Upgrade", "websocket")
    handler.send_header("Connection", "Upgrade")
    handler.send_header("Sec-WebSocket-Accept", accept)
    handler.end_headers()
    try:
        handler.wfile.flush()
    except Exception:
        pass
    return True


def _resample_pcm16(pcm: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or pcm.size == 0:
        return pcm
    f32 = pcm.astype(np.float32)
    new_len = max(1, int(round(f32.size * float(dst_sr) / float(src_sr))))
    x_old = np.linspace(0.0, 1.0, f32.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    out = np.interp(x_new, x_old, f32)
    return np.clip(out, -32768.0, 32767.0).astype(np.int16)


class RealtimeSession:
    """Sesión individual del protocolo OpenAI Realtime API sobre un socket WebSocket local."""

    def __init__(self, sock: socket.socket, app: "JarvisApplication") -> None:
        self.sock = sock
        self.app = app
        self.session_id = f"sess_{uuid.uuid4().hex[:12]}"
        self._send_lock = threading.Lock()
        self._closed = False

        self.modalities: list[str] = ["text", "audio"]
        self.voice: str = str(getattr(app.config.voice.tts, "rvc_voice", "") or "char_jarvis")
        self.instructions: str = ""
        self.input_sample_rate: int = 24000
        self.output_sample_rate: int = 24000

        self._audio_buf = bytearray()
        self._last_user_text: str = ""
        self._active_cancel: Optional[threading.Event] = None
        self._active_thread: Optional[threading.Thread] = None

    def send_event(self, payload: dict[str, Any]) -> None:
        if self._closed:
            return
        if "event_id" not in payload:
            payload["event_id"] = f"evt_{uuid.uuid4().hex[:10]}"
        raw = json.dumps(payload, ensure_ascii=False)
        with self._send_lock:
            try:
                ws_send_text(self.sock, raw)
            except OSError:
                self._closed = True

    def _session_object(self) -> dict[str, Any]:
        return {
            "id": self.session_id,
            "object": "realtime.session",
            "model": self.app.config.llm.model,
            "modalities": list(self.modalities),
            "instructions": self.instructions,
            "voice": self.voice,
            "input_audio_format": "pcm16",
            "output_audio_format": "pcm16",
            "turn_detection": {"type": "server_vad"},
        }

    def _cancel_active_response(self) -> None:
        ev = self._active_cancel
        if ev is not None:
            ev.set()
        if hasattr(self.app, "agent") and hasattr(self.app.agent, "cancel"):
            try:
                self.app.agent.cancel()
            except Exception:
                pass

    def _ensure_stt(self):
        if getattr(self.app, "stt", None) is not None:
            return self.app.stt
        from jarvis.voice.stt import LocalSTT

        cfg = self.app.config
        stt = LocalSTT(
            config=cfg.voice.stt,
            language=cfg.voice.language,
            download_root=cfg.resolve_path("models/whisper"),
            assistant_name=cfg.identity.name,
        )
        stt.load()
        self.app.stt = stt
        return stt

    def _ensure_tts(self):
        if getattr(self.app, "tts", None) is not None:
            return self.app.tts
        from jarvis.voice.tts import LocalTTS

        cfg = self.app.config
        tts = LocalTTS(
            config=cfg.voice.tts,
            model_path=cfg.resolve_path(cfg.voice.tts.voice_model),
            config_path=cfg.resolve_path(cfg.voice.tts.voice_config),
            output_device=cfg.voice.output_device,
            kokoro_model_path=cfg.resolve_path(cfg.voice.tts.kokoro_model),
            kokoro_voices_path=cfg.resolve_path(cfg.voice.tts.kokoro_voices),
        )
        self.app.tts = tts
        return tts

    def _handle_commit_audio(self) -> None:
        raw_bytes = bytes(self._audio_buf)
        self._audio_buf.clear()
        item_id = f"item_{uuid.uuid4().hex[:10]}"
        self.send_event({"type": "input_audio_buffer.committed", "item_id": item_id})
        if not raw_bytes:
            return
        # Asegurar longitud par para int16
        even = len(raw_bytes) - (len(raw_bytes) % 2)
        if even <= 0:
            return
        pcm_in = np.frombuffer(raw_bytes[:even], dtype=np.int16)
        pcm_16k = _resample_pcm16(pcm_in, self.input_sample_rate, 16000)
        try:
            transcript = (self._ensure_stt().transcribe_pcm(pcm_16k, sample_rate=16000) or "").strip()
        except Exception as exc:
            self.send_event({"type": "error", "error": {"type": "stt_error", "message": str(exc)}})
            return
        self._last_user_text = transcript
        self.send_event(
            {
                "type": "conversation.item.created",
                "item": {
                    "id": item_id,
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_audio", "transcript": transcript}],
                },
            }
        )
        if transcript:
            self.send_event(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "item_id": item_id,
                    "content_index": 0,
                    "transcript": transcript,
                }
            )

    def _handle_response_create(self, event: dict[str, Any]) -> None:
        self._cancel_active_response()
        resp_cfg = event.get("response") or {}
        modalities = resp_cfg.get("modalities") or self.modalities
        want_audio = "audio" in modalities
        prompt_text = str(resp_cfg.get("instructions") or "").strip()
        user_text = (self._last_user_text or prompt_text or "").strip()
        resp_id = f"resp_{uuid.uuid4().hex[:10]}"
        item_id = f"item_{uuid.uuid4().hex[:10]}"
        cancel_ev = threading.Event()
        self._active_cancel = cancel_ev

        tracker = TurnLatencyTracker(turn_id=resp_id, source="realtime_ws")
        tracker.mark_turn_start()
        tracker.mark_speech_end()

        self.send_event(
            {
                "type": "response.created",
                "response": {
                    "id": resp_id,
                    "object": "realtime.response",
                    "status": "in_progress",
                    "output": [],
                },
            }
        )

        def _worker() -> None:
            reply_text = ""
            status = "completed"
            try:
                if not user_text:
                    reply_text = "No recibí texto ni audio para responder."
                    self.send_event(
                        {
                            "type": "response.audio_transcript.delta",
                            "response_id": resp_id,
                            "item_id": item_id,
                            "output_index": 0,
                            "content_index": 0,
                            "delta": reply_text,
                        }
                    )
                else:
                    def _on_evt(kind: str, payload: dict) -> None:
                        if cancel_ev.is_set() or self._closed:
                            return
                        if kind == "token":
                            tok = str(payload.get("text") or "")
                            if tok:
                                tracker.mark_llm_first_token()
                                self.send_event(
                                    {
                                        "type": "response.audio_transcript.delta",
                                        "response_id": resp_id,
                                        "item_id": item_id,
                                        "output_index": 0,
                                        "content_index": 0,
                                        "delta": tok,
                                    }
                                )
                                self.send_event(
                                    {
                                        "type": "response.text.delta",
                                        "response_id": resp_id,
                                        "item_id": item_id,
                                        "output_index": 0,
                                        "content_index": 0,
                                        "delta": tok,
                                    }
                                )
                        elif kind == "tool_call":
                            tracker.llm_rounds += 1

                    tracker.mark_llm_start()
                    reply_text = self.app.agent.run(user_text, on_event=_on_evt) or ""
                    tracker.mark_llm_end()

                if cancel_ev.is_set():
                    status = "cancelled"
                elif want_audio and reply_text.strip() and not self._closed:
                    try:
                        tracker.mark_tts_start()
                        pcm, sr = self._ensure_tts().synthesize_pcm(reply_text)
                        if pcm.size > 0 and not cancel_ev.is_set():
                            pcm_out = _resample_pcm16(pcm, int(sr), self.output_sample_rate)
                            chunk_samples = 4800  # 200 ms @ 24 kHz
                            first_sent = False
                            for start in range(0, pcm_out.size, chunk_samples):
                                if cancel_ev.is_set() or self._closed:
                                    status = "cancelled"
                                    break
                                b64 = base64.b64encode(pcm_out[start : start + chunk_samples].tobytes()).decode("ascii")
                                if not first_sent:
                                    tracker.mark_tts_first_audio()
                                    first_sent = True
                                self.send_event(
                                    {
                                        "type": "response.audio.delta",
                                        "response_id": resp_id,
                                        "item_id": item_id,
                                        "output_index": 0,
                                        "content_index": 0,
                                        "delta": b64,
                                    }
                                )
                            self.send_event(
                                {
                                    "type": "response.audio.done",
                                    "response_id": resp_id,
                                    "item_id": item_id,
                                    "output_index": 0,
                                    "content_index": 0,
                                }
                            )
                    except Exception as exc:
                        logger.debug("Realtime WS TTS omitido: %s", exc)
            except Exception as exc:
                status = "failed"
                self.send_event({"type": "error", "error": {"type": "response_error", "message": str(exc)}})
            finally:
                tracker.mark_turn_end(status=status)
                TURN_LATENCY_STATS.record(tracker)
                self.send_event(
                    {
                        "type": "response.done",
                        "response": {
                            "id": resp_id,
                            "object": "realtime.response",
                            "status": status,
                            "metadata": {
                                "asistente_local.turn_latency": tracker.to_compact_json(),
                            },
                            "output": [
                                {
                                    "id": item_id,
                                    "type": "message",
                                    "role": "assistant",
                                    "content": [{"type": "text", "text": reply_text}],
                                }
                            ],
                        },
                    }
                )
                if self._active_cancel is cancel_ev:
                    self._active_cancel = None

        t = threading.Thread(target=_worker, name=f"RealtimeResp-{resp_id}", daemon=True)
        self._active_thread = t
        t.start()

    def handle_client_event(self, event: dict[str, Any]) -> None:
        etype = str(event.get("type") or "")
        if etype == "session.update":
            sess = event.get("session") or {}
            if isinstance(sess.get("modalities"), list):
                self.modalities = [str(m) for m in sess["modalities"]]
            if "voice" in sess and sess["voice"]:
                self.voice = str(sess["voice"])
            if "instructions" in sess:
                self.instructions = str(sess["instructions"] or "")
            self.send_event({"type": "session.updated", "session": self._session_object()})
            return

        if etype == "input_audio_buffer.append":
            audio_b64 = str(event.get("audio") or "")
            if audio_b64:
                try:
                    self._audio_buf.extend(base64.b64decode(audio_b64))
                except Exception:
                    pass
            return

        if etype == "input_audio_buffer.clear":
            self._audio_buf.clear()
            self.send_event({"type": "input_audio_buffer.cleared"})
            return

        if etype == "input_audio_buffer.commit":
            self._handle_commit_audio()
            return

        if etype == "conversation.item.create":
            item = event.get("item") or {}
            role = str(item.get("role") or "user")
            texts: list[str] = []
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") in ("input_text", "text"):
                    texts.append(str(part.get("text") or ""))
            if role == "user" and texts:
                self._last_user_text = " ".join(texts).strip()
            item_id = str(item.get("id") or f"item_{uuid.uuid4().hex[:10]}")
            item["id"] = item_id
            self.send_event({"type": "conversation.item.created", "item": item})
            return

        if etype == "response.create":
            self._handle_response_create(event)
            return

        if etype == "response.cancel":
            self._cancel_active_response()
            return

        self.send_event(
            {
                "type": "error",
                "error": {"type": "unsupported_event", "message": f"Evento no soportado: {etype}"},
            }
        )

    def run(self) -> None:
        self.send_event({"type": "session.created", "session": self._session_object()})
        self.sock.settimeout(30.0)
        try:
            while not self._closed:
                try:
                    frame = ws_read_frame(self.sock)
                except (socket.timeout, TimeoutError):
                    continue
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:  # close
                    ws_send_close(self.sock)
                    break
                if opcode == 0x9:  # ping
                    with self._send_lock:
                        ws_send_pong(self.sock, payload)
                    continue
                if opcode == 0x1:  # text
                    try:
                        event = json.loads(payload.decode("utf-8"))
                    except Exception as exc:
                        self.send_event({"type": "error", "error": {"type": "invalid_json", "message": str(exc)}})
                        continue
                    if isinstance(event, dict):
                        self.handle_client_event(event)
        finally:
            self._closed = True
            self._cancel_active_response()
            if self._active_thread is not None and self._active_thread.is_alive():
                self._active_thread.join(timeout=1.5)


def handle_realtime_websocket(handler: Any, app: "JarvisApplication") -> None:
    """Actualiza la conexión HTTP a WebSocket RFC 6455 y ejecuta una `RealtimeSession`."""
    if not accept_websocket_upgrade(handler):
        return
    session = RealtimeSession(handler.connection, app)
    session.run()
