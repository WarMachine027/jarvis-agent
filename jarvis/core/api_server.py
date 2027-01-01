"""Servidor HTTP local compatible con OpenAI (/health, /v1/models, /v1/chat/completions).

Diseñado para evitar las fallas comunes reportadas en OpenJarvis:
- Cero dependencias extra (solo `http.server` de la biblioteca estándar).
- Se enlaza ESTRICTAMENTE a loopback (`127.0.0.1` / `::1`) salvo autorización explícita.
- Hilo daemon con cierre limpio (`shutdown()` + `server_close()`) para no dejar puertos huérfanos.
- Soporte opcional de Bearer token leído desde variable de entorno (nunca en config.yaml).
- Soporta tanto modo agente completo (`model="asistente-local"`) como respuesta directa y SSE streaming.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Optional

from urllib.parse import parse_qs, urlparse

from jarvis.core.engine import is_local_url
from jarvis.core.phone_link import PHONE_NOTIFICATIONS, render_mobile_hud_html, verify_phone_key
from jarvis.core.redact import redact_secrets
from jarvis.core.studio_api import StudioController
from jarvis.core.telemetry import get_telemetry_summary

if TYPE_CHECKING:
    from jarvis.app import JarvisApplication

logger = logging.getLogger(__name__)


class LocalOpenAIAPIServer:
    """Servidor OpenAI-compatible en 127.0.0.1 con streaming SSE y autenticación opcional."""

    def __init__(
        self,
        app: "JarvisApplication",
        host: str = "127.0.0.1",
        port: int = 8765,
        api_key_env: str = "JARVIS_API_KEY",
        allow_remote: bool = False,
        phone_link_enabled: bool = False,
    ) -> None:
        self.app = app
        self.phone_link_enabled = bool(phone_link_enabled)
        self.host = "0.0.0.0" if self.phone_link_enabled else (host or "127.0.0.1").strip()
        self.port = int(port or 8765)
        self.api_key_env = (api_key_env or "JARVIS_API_KEY").strip()
        self.allow_remote = bool(allow_remote or self.phone_link_enabled)
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.studio: Optional[StudioController] = None
        self.studio_token: str = os.environ.get("JARVIS_STUDIO_TOKEN", "").strip()

    def ensure_studio(self) -> StudioController:
        if self.studio is None:
            self.studio = StudioController(self.app, config_path=getattr(self.app, "config_path", None))
        return self.studio

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _is_authorized(self, auth_header: str, client_ip: str = "127.0.0.1", query_key: str = "") -> bool:
        is_loopback = client_ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
        supplied = ""
        if auth_header.lower().startswith("bearer "):
            supplied = auth_header[7:].strip()
        elif query_key:
            supplied = query_key.strip()

        # Petición desde otro dispositivo (móvil en Wi-Fi / Tailscale): exige SIEMPRE phone_pair.key válida
        if not is_loopback:
            if not self.phone_link_enabled:
                return False
            return verify_phone_key(supplied, port=self.port)

        env_key = os.environ.get(self.api_key_env, "").strip()
        allowed_keys = [k for k in (self.studio_token, env_key) if k]
        if not allowed_keys:
            return True
        if not supplied:
            return False
        return any(hmac.compare_digest(supplied, k) for k in allowed_keys) or verify_phone_key(supplied, port=self.port)

    def start(self) -> tuple[bool, str]:
        if self.is_running:
            return True, f"Ya activo en {self.base_url}"

        if not self.allow_remote and not is_local_url(f"http://{self.host}:{self.port}"):
            msg = (
                f"Bloqueado por seguridad: '{self.host}' no es una dirección loopback (127.0.0.1/::1). "
                "Usa 127.0.0.1 para evitar exponer el agente en la red."
            )
            logger.error(msg)
            return False, msg

        parent = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A002
                logger.debug("API %s - %s", self.address_string(), redact_secrets(fmt % args))

            def _cors_headers(self) -> None:
                from urllib.parse import urlparse

                origin = (self.headers.get("Origin") or "").strip()
                if not origin:
                    return
                try:
                    parsed = urlparse(origin)
                    host = (parsed.hostname or "").lower()
                    scheme = (parsed.scheme or "").lower()
                except Exception:
                    return
                if (scheme in ("http", "https", "tauri") and host in ("127.0.0.1", "localhost", "::1", "tauri.localhost")):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Phone-Key")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self._cors_headers()
                self.end_headers()

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self._cors_headers()
                self.end_headers()
                self.wfile.write(raw)

            def _send_bytes(self, code: int, data: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self._cors_headers()
                self.end_headers()
                self.wfile.write(data)

            def _send_html(self, code: int, html_doc: str) -> None:
                raw = html_doc.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _client_ip(self) -> str:
                return str(self.client_address[0]) if self.client_address else "127.0.0.1"

            def _query_key(self) -> str:
                qs = parse_qs(urlparse(self.path).query)
                vals = qs.get("key") or []
                return vals[0] if vals else ""

            def _check_auth(self) -> bool:
                hdr = self.headers.get("Authorization", "") or (
                    f"Bearer {self.headers.get('X-Phone-Key', '')}" if self.headers.get("X-Phone-Key") else ""
                )
                if not parent._is_authorized(hdr, client_ip=self._client_ip(), query_key=self._query_key()):
                    self._send_json(
                        401,
                        {"error": {"message": "No autorizado (clave de vinculación o Bearer token inválido).", "type": "auth_error"}},
                    )
                    return False
                return True

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0].rstrip("/") or "/"
                if path in ("/hud", "/mobile"):
                    if not self._check_auth():
                        return
                    html_doc = render_mobile_hud_html(
                        assistant_name=parent.app.config.identity.name,
                        accent_hex=parent.app.config.theme.accent,
                        model_name=parent.app.config.llm.model,
                    )
                    self._send_html(200, html_doc)
                    return
                if path == "/health":
                    if self._client_ip() not in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and not self._check_auth():
                        return
                    from jarvis.voice.turn_latency import TURN_LATENCY_STATS

                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "assistant": parent.app.config.identity.name,
                            "model": parent.app.config.llm.model,
                            "engine_mode": getattr(getattr(parent.app.config, "engine", None), "mode", "local"),
                            "phone_link_enabled": parent.phone_link_enabled,
                            "realtime_ws": f"ws://{parent.host}:{parent.port}/v1/realtime",
                            "turn_latency": TURN_LATENCY_STATS.summary(),
                            "telemetry": get_telemetry_summary(),
                        },
                    )
                    return
                if path == "/v1/realtime" and (self.headers.get("Upgrade") or "").strip().lower() == "websocket":
                    if not self._check_auth():
                        return
                    from jarvis.core.realtime_ws import handle_realtime_websocket

                    handle_realtime_websocket(self, parent.app)
                    self.close_connection = True
                    return
                if not self._check_auth():
                    return
                if path.startswith("/api/studio/"):
                    if self._client_ip() not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                        self._send_json(403, {"error": {"message": "Studio API solo accesible desde loopback 127.0.0.1."}})
                        return
                    studio = parent.ensure_studio()
                    if path == "/api/studio/bootstrap":
                        self._send_json(200, studio.get_bootstrap())
                        return
                    if path == "/api/studio/logo.png":
                        self._send_bytes(200, studio.render_logo_png(), "image/png")
                        return
                    if path == "/api/studio/events":
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "keep-alive")
                        self._cors_headers()
                        self.end_headers()
                        q = studio.hub.subscribe()
                        try:
                            self.wfile.write(b": connected\n\n")
                            self.wfile.flush()
                            while not getattr(parent, "_stopping", False):
                                try:
                                    msg = q.get(timeout=5.0)
                                    if msg is None:
                                        break
                                    self.wfile.write(msg.encode("utf-8"))
                                except Exception:
                                    if getattr(parent, "_stopping", False):
                                        break
                                    self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            pass
                        finally:
                            studio.hub.unsubscribe(q)
                        return
                    self._send_json(404, {"error": {"message": f"Ruta studio no encontrada: {path}"}})
                    return
                if path == "/api/phone/notifications":
                    self._send_json(200, {"ok": True, "notifications": PHONE_NOTIFICATIONS.list_pending()})
                    return
                if path == "/v1/models":
                    now = int(time.time())
                    models = [
                        {"id": "asistente-local", "object": "model", "created": now, "owned_by": "local-agent"},
                    ]
                    for m in parent.app.llm.list_models():
                        if m.get("name"):
                            models.append({"id": m["name"], "object": "model", "created": now, "owned_by": "ollama"})
                    self._send_json(200, {"object": "list", "data": models})
                    return
                self._send_json(404, {"error": {"message": f"Ruta no encontrada: {path}"}})

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0].rstrip("/")
                if path.startswith("/api/studio/"):
                    if self._client_ip() not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                        self._send_json(403, {"error": {"message": "Studio API solo loopback."}})
                        return
                    if not self._check_auth():
                        return
                    try:
                        length = int(self.headers.get("Content-Length") or "0")
                    except ValueError:
                        length = 0
                    if length < 0 or length > 25_000_000:
                        self._send_json(400, {"error": {"message": "Cuerpo JSON inválido o demasiado grande."}})
                        return
                    try:
                        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
                        body = json.loads(raw_body or "{}")
                    except Exception as exc:
                        self._send_json(400, {"error": {"message": f"JSON inválido: {exc}"}})
                        return
                    studio = parent.ensure_studio()
                    if path == "/api/studio/chat":
                        self._send_json(200, studio.send_chat(str(body.get("text") or ""), body.get("attachments")))
                        return
                    if path == "/api/studio/cancel":
                        self._send_json(200, studio.cancel_active())
                        return
                    if path == "/api/studio/config":
                        self._send_json(200, studio.update_config_section(body))
                        return
                    if path == "/api/studio/action":
                        self._send_json(200, studio.run_action(str(body.get("action") or ""), dict(body.get("params") or {})))
                        return
                    if path == "/api/studio/upload_attachment":
                        p_out = studio.save_clipboard_image(str(body.get("data_url") or ""), str(body.get("filename") or "clipboard.png"))
                        self._send_json(200, {"ok": True, "path": p_out})
                        return
                    self._send_json(404, {"error": {"message": f"Ruta studio no encontrada: {path}"}})
                    return
                if path in ("/api/phone/notification", "/api/phone/notification/reply"):
                    if not self._check_auth():
                        return
                    try:
                        length = int(self.headers.get("Content-Length") or "0")
                    except ValueError:
                        length = -1
                    if length < 0 or length > 262_144:
                        self._send_json(413, {"error": {"message": "Cuerpo demasiado grande (máx 256 KB)."}})
                        return
                    try:
                        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length > 0 else {}
                    except Exception as exc:
                        self._send_json(400, {"error": {"message": f"JSON inválido: {exc}"}})
                        return
                    if path == "/api/phone/notification":
                        notice = PHONE_NOTIFICATIONS.push(
                            app=str(body.get("app") or "Teléfono"),
                            sender=str(body.get("sender") or ""),
                            text=str(body.get("text") or ""),
                        )
                        if not notice.sensitive_hidden and notice.text and hasattr(parent.app, "announce_phone_notification"):
                            parent.app.announce_phone_notification(notice.sender, notice.app, notice.text)
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "id": notice.id,
                                "sensitive_hidden": notice.sensitive_hidden,
                                "message": (
                                    "Android ocultó el contenido sensible de esta notificación; no se leyó en voz alta."
                                    if notice.sensitive_hidden
                                    else "Notificación recibida."
                                ),
                            },
                        )
                        return
                    nid = str(body.get("id") or "")
                    if "approved" in body:
                        updated = PHONE_NOTIFICATIONS.confirm_reply(nid, bool(body.get("approved")))
                        if updated is None:
                            self._send_json(404, {"error": {"message": "Notificación no encontrada."}})
                            return
                        self._send_json(200, {"ok": True, "confirmed": updated.confirmed, "reply": updated.pending_reply})
                        return
                    staged = PHONE_NOTIFICATIONS.stage_reply(nid, str(body.get("reply") or ""))
                    if staged is None:
                        self._send_json(404, {"error": {"message": "Notificación no encontrada o sensible."}})
                        return
                    self._send_json(200, {"ok": True, "id": staged.id, "pending_reply": staged.pending_reply, "needs_confirmation": True})
                    return
                if path != "/v1/chat/completions":
                    self._send_json(404, {"error": {"message": f"Ruta no encontrada: {path}"}})
                    return
                if not self._check_auth():
                    return
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    length = 0
                if length <= 0 or length > 2_000_000:
                    self._send_json(400, {"error": {"message": "Cuerpo JSON inválido o demasiado grande."}})
                    return
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                except Exception as exc:
                    self._send_json(400, {"error": {"message": f"JSON inválido: {exc}"}})
                    return

                messages = body.get("messages") or []
                if not isinstance(messages, list) or not messages:
                    self._send_json(400, {"error": {"message": "Se requiere una lista 'messages' no vacía."}})
                    return
                model_req = str(body.get("model") or "asistente-local").strip()
                stream = bool(body.get("stream", False))
                req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
                created = int(time.time())

                try:
                    if model_req in ("asistente-local", "jarvis", "default"):
                        # Último mensaje del usuario pasa por el agente completo (rutinas + herramientas + memoria)
                        user_msg = ""
                        for m in reversed(messages):
                            if m.get("role") == "user":
                                c = m.get("content")
                                if isinstance(c, str):
                                    user_msg = c
                                elif isinstance(c, list):
                                    user_msg = "\n".join(
                                        str(p.get("text") or "")
                                        for p in c
                                        if isinstance(p, dict) and p.get("type") == "text"
                                    )
                                else:
                                    user_msg = str(c or "")
                                break
                        if stream:
                            self.send_response(200)
                            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                            self.send_header("Cache-Control", "no-cache")
                            self.send_header("Connection", "close")
                            self.end_headers()
                            self.close_connection = True

                            emitted_any = False

                            def _sse_tok(kind: str, payload: dict[str, Any]) -> None:
                                nonlocal emitted_any
                                if kind == "token" and payload.get("text"):
                                    emitted_any = True
                                    evt = {
                                        "id": req_id,
                                        "object": "chat.completion.chunk",
                                        "created": created,
                                        "model": model_req,
                                        "choices": [{"index": 0, "delta": {"content": payload["text"]}, "finish_reason": None}],
                                    }
                                    self.wfile.write(f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8"))
                                    self.wfile.flush()

                            reply = parent.app.agent.run(user_msg, on_event=_sse_tok)
                            if not emitted_any and reply:
                                evt = {
                                    "id": req_id,
                                    "object": "chat.completion.chunk",
                                    "created": created,
                                    "model": model_req,
                                    "choices": [{"index": 0, "delta": {"content": reply}, "finish_reason": None}],
                                }
                                self.wfile.write(f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8"))
                            done_evt = {
                                "id": req_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_req,
                                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                            }
                            self.wfile.write(f"data: {json.dumps(done_evt)}\n\n".encode("utf-8"))
                            self.wfile.write(b"data: [DONE]\n\n")
                            self.wfile.flush()
                            return

                        reply = parent.app.agent.run(user_msg)
                        self._send_json(
                            200,
                            {
                                "id": req_id,
                                "object": "chat.completion",
                                "created": created,
                                "model": model_req,
                                "choices": [
                                    {
                                        "index": 0,
                                        "message": {"role": "assistant", "content": reply},
                                        "finish_reason": "stop",
                                    }
                                ],
                            },
                        )
                        return

                    # Llamada directa al modelo LLM sin agente
                    resp = parent.app.llm.chat(messages=messages, tools=None)
                    self._send_json(
                        200,
                        {
                            "id": req_id,
                            "object": "chat.completion",
                            "created": created,
                            "model": parent.app.config.llm.model,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": resp.content},
                                    "finish_reason": "stop",
                                }
                            ],
                        },
                    )
                except Exception as exc:
                    logger.exception("Error en /v1/chat/completions")
                    if not stream:
                        self._send_json(500, {"error": {"message": redact_secrets(str(exc))}})

        try:
            self._stopping = False
            ThreadingHTTPServer.allow_reuse_address = True
            srv = ThreadingHTTPServer((self.host, self.port), _Handler)
            srv.daemon_threads = True
            self._server = srv
            self._thread = threading.Thread(target=srv.serve_forever, name="JarvisLocalAPIServer", daemon=True)
            self._thread.start()
            logger.info("Servidor API local OpenAI-compatible activo en %s", self.base_url)
            return True, f"Activo en {self.base_url}"
        except OSError as exc:
            msg = f"No se pudo iniciar servidor API en {self.host}:{self.port} ({exc})"
            logger.error(msg)
            return False, msg

    def stop(self) -> None:
        self._stopping = True
        if self.studio is not None:
            try:
                self.studio.stop()
            except Exception:
                pass
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
            logger.info("Servidor API local detenido limpiamente.")
        self._thread = None
