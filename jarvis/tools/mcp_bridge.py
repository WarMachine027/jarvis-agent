"""Puente MCP (Model Context Protocol) para conectar cualquier servidor MCP estándar a Jarvis.

Lee configuraciones en formato estándar `mcp_config.json`:
1. `<proyecto>/mcp_config.json` (local de Jarvis)
2. `~/.gemini/config/mcp_config.json` (global de Antigravity, si `inherit_global_config` está activo)

Soporta transporte Stdio (comandos/scripts locales) y Streamable HTTP (URLs remotas),
descubre dinámicamente las herramientas (`list_tools`) y las registra en `ToolRegistry`
para que el modelo local (Gemma 4 / cualquier modelo de Ollama) las invoque de forma nativa.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Optional

from jarvis.config import PROJECT_ROOT, MCPConfig
from jarvis.core.redact import build_scrubbed_env
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def _sanitize_name(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower() or "tool"


def _expand_env_placeholders(val: Any) -> Any:
    """Expande `${VAR}` usando os.environ (para API keys seguras fuera de mcp_config.json)."""
    if isinstance(val, str):
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda m: os.environ.get(m.group(1), m.group(0)), val)
    if isinstance(val, list):
        return [_expand_env_placeholders(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _expand_env_placeholders(v) for k, v in val.items()}
    return val


def _resolve_windows_command(cmd: str) -> str:
    """Resuelve `node`/`npx` aunque PATH del proceso no se haya refrescado tras instalar Node.js."""
    c = str(cmd or "").strip()
    if c.lower() in ("npx", "node", "npm"):
        try:
            from jarvis.core.mcp_catalog import resolve_node_executable

            resolved = resolve_node_executable(c.lower())
            if resolved:
                return resolved
        except Exception:
            pass
    return c


def _load_mcp_json(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists() or not path.is_file():
        return {}
    try:
        raw_text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw_text:
            return {}
        data = json.loads(raw_text)
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict):
            return {str(k): v for k, v in servers.items() if isinstance(v, dict)}
    except Exception as exc:
        logger.warning("Ignorando archivo MCP inválido (%s): %s", path, exc)
    return {}


class MCPBridge:
    """Gestiona conexiones persistentes a servidores MCP en un hilo asyncio dedicado."""

    def __init__(self, config: Optional[MCPConfig] = None) -> None:
        self.config = config or MCPConfig()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._ready_event = threading.Event()
        self._servers_status: dict[str, dict[str, Any]] = {}
        self._server_configs: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, Any] = {}
        self._stacks: dict[str, Any] = {}
        self._tool_defs: list[tuple[str, str, str, dict[str, Any]]] = []  # (server, orig_name, desc, schema)
        self._registered_tool_names: list[str] = []
        self._registry: Optional[ToolRegistry] = None

    def _collect_server_configs(self) -> dict[str, dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        if self.config.inherit_global_config:
            global_path = Path.home() / ".gemini" / "config" / "mcp_config.json"
            merged.update(_load_mcp_json(global_path))

        local_path = PROJECT_ROOT / self.config.config_file
        merged.update(_load_mcp_json(local_path))

        for extra in self.config.extra_configs:
            merged.update(_load_mcp_json(Path(extra).expanduser()))
        return merged

    def get_status(self) -> dict[str, dict[str, Any]]:
        return dict(self._servers_status)

    @property
    def connected_tools_count(self) -> int:
        return len(self._tool_defs)

    def start_and_register(self, registry: ToolRegistry) -> int:
        """Conecta a los servidores MCP configurados y registra sus herramientas en ToolRegistry."""
        self._unregister_all(registry)
        self.close()
        self._registry = registry
        if not self.config.enabled:
            return 0

        servers = self._collect_server_configs()
        self._server_configs = dict(servers)
        if not servers:
            logger.info("MCPBridge: no hay servidores MCP configurados (mcp_config.json vacío o ausente).")
            return 0

        try:
            import mcp  # noqa: F401
        except ImportError:
            logger.warning("MCPBridge: paquete 'mcp' no instalado en .venv. Ejecuta: pip install mcp")
            self._servers_status = {
                name: {"connected": False, "error": "Paquete Python 'mcp' no instalado", "tools": 0}
                for name in servers
            }
            return 0

        self._ready_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(servers,),
            name="JarvisMCPBridge",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=self.config.connect_timeout_sec + 5.0)

        # Registrar cada herramienta descubierta en ToolRegistry
        registered = 0
        for server_name, orig_tool, desc, input_schema in self._tool_defs:
            safe_srv = _sanitize_name(server_name)
            safe_tool = _sanitize_name(orig_tool)
            full_name = f"mcp_{safe_srv}_{safe_tool}"
            # Ollama / OpenAI tool name limit safety (64 chars con hash único para evitar colisiones)
            if len(full_name) > 64:
                digest = hashlib.sha1(f"{server_name}:{orig_tool}".encode("utf-8")).hexdigest()[:8]
                full_name = f"{full_name[:55]}_{digest}"

            params = input_schema if isinstance(input_schema, dict) else {"type": "object", "properties": {}}
            if "type" not in params:
                params = {"type": "object", "properties": params.get("properties", {})}

            def _make_handler(srv: str, tname: str):
                def _handler(**kwargs: Any) -> ToolResult:
                    return self.call_tool_sync(srv, tname, kwargs)

                return _handler

            registry.register(
                ToolSpec(
                    name=full_name,
                    description=f"[MCP:{server_name}] {desc or orig_tool}",
                    parameters=params,
                    handler=_make_handler(server_name, orig_tool),
                )
            )
            self._registered_tool_names.append(full_name)
            registered += 1

        logger.info("MCPBridge registró %d herramientas de %d servidores.", registered, len(self._sessions))
        return registered

    def _unregister_all(self, registry: Optional[ToolRegistry]) -> None:
        if registry is None:
            self._registered_tool_names.clear()
            return
        for tname in list(self._registered_tool_names):
            registry.unregister(tname)
        self._registered_tool_names.clear()

    def _run_loop(self, servers: dict[str, dict[str, Any]]) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._async_main(servers))
        except Exception:
            logger.exception("Error en bucle principal de MCPBridge")
        finally:
            self._ready_event.set()
            loop.close()
            self._loop = None

    async def _async_main(self, servers: dict[str, dict[str, Any]]) -> None:
        from contextlib import AsyncExitStack

        self._stop_event = asyncio.Event()
        self._sessions.clear()
        self._stacks.clear()
        self._tool_defs.clear()
        self._servers_status.clear()

        for srv_name, cfg in servers.items():
            if cfg.get("disabled"):
                self._servers_status[srv_name] = {"connected": False, "error": "Deshabilitado", "tools": 0}
                continue
            srv_stack = AsyncExitStack()
            try:
                session = await asyncio.wait_for(
                    self._connect_one(srv_stack, srv_name, cfg),
                    timeout=self.config.connect_timeout_sec,
                )
                tools_resp = await session.list_tools()
                t_list = getattr(tools_resp, "tools", []) or []
                for t in t_list:
                    schema = getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
                    self._tool_defs.append(
                        (srv_name, t.name, getattr(t, "description", "") or "", dict(schema))
                    )
                self._stacks[srv_name] = srv_stack
                self._sessions[srv_name] = session
                self._servers_status[srv_name] = {
                    "connected": True,
                    "tools": len(t_list),
                    "tool_names": [t.name for t in t_list[:20]],
                }
                logger.info("MCP conectado: %s (%d herramientas)", srv_name, len(t_list))
            except Exception as exc:
                await srv_stack.aclose()
                logger.warning("No se pudo conectar al servidor MCP '%s': %s", srv_name, exc)
                self._servers_status[srv_name] = {"connected": False, "error": str(exc), "tools": 0}

        self._ready_event.set()
        await self._stop_event.wait()

        # Cerrar cada stack individualmente al salir
        for s_stack in list(self._stacks.values()):
            try:
                await s_stack.aclose()
            except Exception:
                pass
        self._stacks.clear()

    async def _reconnect_server(self, srv_name: str) -> Any:
        from contextlib import AsyncExitStack

        cfg = self._server_configs.get(srv_name)
        if not cfg:
            return None
        old_stack = self._stacks.pop(srv_name, None)
        if old_stack is not None:
            try:
                await old_stack.aclose()
            except Exception:
                pass
        self._sessions.pop(srv_name, None)
        new_stack = AsyncExitStack()
        try:
            session = await asyncio.wait_for(
                self._connect_one(new_stack, srv_name, cfg),
                timeout=self.config.connect_timeout_sec,
            )
            self._stacks[srv_name] = new_stack
            self._sessions[srv_name] = session
            logger.info("MCP reconectado automáticamente: %s", srv_name)
            return session
        except Exception as exc:
            await new_stack.aclose()
            logger.warning("Fallo al reconectar MCP '%s': %s", srv_name, exc)
            return None

    async def _connect_one(self, stack: Any, srv_name: str, cfg: dict[str, Any]) -> Any:
        from mcp import ClientSession

        url = _expand_env_placeholders(cfg.get("url") or cfg.get("serverUrl"))
        if url:
            url_s = str(url)
            headers = {str(k): str(v) for k, v in _expand_env_placeholders(cfg.get("headers") or {}).items()}
            transport = str(cfg.get("transport") or "").lower()

            if transport == "sse":
                from mcp.client.sse import sse_client

                read_s, write_s = await stack.enter_async_context(sse_client(url_s, headers=headers or None))
            else:
                try:
                    # mcp >= 2.0 (retorna tupla de 2: read, write)
                    from mcp.client.streamable_http import streamable_http_client

                    http_client = None
                    if headers:
                        import httpx

                        http_client = await stack.enter_async_context(httpx.AsyncClient(headers=headers))
                    streams = await stack.enter_async_context(
                        streamable_http_client(url_s, http_client=http_client)
                    )
                    read_s, write_s = streams[0], streams[1]
                except ImportError:
                    # mcp 1.x legado (retorna tupla de 3)
                    from mcp.client.streamable_http import streamablehttp_client  # type: ignore[attr-defined]

                    streams = await stack.enter_async_context(
                        streamablehttp_client(url_s, headers=headers or None)
                    )
                    read_s, write_s = streams[0], streams[1]
            session = await stack.enter_async_context(ClientSession(read_s, write_s))
            await session.initialize()
            return session

        command = _resolve_windows_command(str(cfg.get("command") or ""))
        if not command:
            raise ValueError(f"Servidor MCP '{srv_name}' sin 'command' ni 'url'.")

        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client

        args = [str(a) for a in _expand_env_placeholders(cfg.get("args") or [])]
        merged_env = build_scrubbed_env()
        for k, v in _expand_env_placeholders(cfg.get("env") or {}).items():
            merged_env[str(k)] = str(v)

        params = StdioServerParameters(command=command, args=args, env=merged_env)
        read_s, write_s = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read_s, write_s))
        await session.initialize()
        return session

    def call_tool_sync(self, server_name: str, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        session = self._sessions.get(server_name)
        if session is None or self._loop is None:
            return ToolResult(ok=False, output=f"Servidor MCP '{server_name}' no está conectado.")

        async def _call_with_retry():
            cur = self._sessions.get(server_name)
            try:
                return await cur.call_tool(tool_name, arguments=arguments)
            except Exception as first_exc:
                msg = str(first_exc).lower()
                if any(tok in msg for tok in ("404", "session not found", "sessionnotfound", "closed", "terminated")):
                    reconn = await self._reconnect_server(server_name)
                    if reconn is not None:
                        return await reconn.call_tool(tool_name, arguments=arguments)
                raise

        try:
            fut = asyncio.run_coroutine_threadsafe(_call_with_retry(), self._loop)
            res = fut.result(timeout=45.0)
            is_err = bool(getattr(res, "isError", False))
            chunks: list[str] = []
            for item in getattr(res, "content", []) or []:
                txt = getattr(item, "text", None)
                if txt is not None:
                    chunks.append(txt)
                else:
                    chunks.append(str(item))
            output = "\n".join(chunks).strip() or "OK"
            return ToolResult(ok=not is_err, output=output)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error llamando herramienta MCP {server_name}.{tool_name}: {exc}")

    def list_resources_sync(self, server_name: str) -> ToolResult:
        session = self._sessions.get(server_name)
        if session is None or self._loop is None:
            return ToolResult(ok=False, output=f"Servidor MCP '{server_name}' no está conectado.")
        try:
            fut = asyncio.run_coroutine_threadsafe(session.list_resources(), self._loop)
            resp = fut.result(timeout=20.0)
            items = [
                {"uri": str(getattr(r, "uri", "")), "name": str(getattr(r, "name", "")), "description": str(getattr(r, "description", "") or "")}
                for r in (getattr(resp, "resources", []) or [])
            ]
            return ToolResult(ok=True, output={"server": server_name, "resources": items})
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error listando recursos MCP de '{server_name}': {exc}")

    def read_resource_sync(self, server_name: str, uri: str) -> ToolResult:
        session = self._sessions.get(server_name)
        if session is None or self._loop is None:
            return ToolResult(ok=False, output=f"Servidor MCP '{server_name}' no está conectado.")
        try:
            fut = asyncio.run_coroutine_threadsafe(session.read_resource(uri), self._loop)
            resp = fut.result(timeout=25.0)
            parts = []
            for item in (getattr(resp, "contents", []) or []):
                txt = getattr(item, "text", None)
                parts.append(str(txt) if txt is not None else f"[contenido binario {getattr(item, 'mimeType', '')}]")
            return ToolResult(ok=True, output="\n".join(parts)[:10000] or "(vacío)")
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error leyendo recurso MCP '{uri}': {exc}")

    def list_prompts_sync(self, server_name: str) -> ToolResult:
        session = self._sessions.get(server_name)
        if session is None or self._loop is None:
            return ToolResult(ok=False, output=f"Servidor MCP '{server_name}' no está conectado.")
        try:
            fut = asyncio.run_coroutine_threadsafe(session.list_prompts(), self._loop)
            resp = fut.result(timeout=20.0)
            items = [
                {"name": str(getattr(p, "name", "")), "description": str(getattr(p, "description", "") or "")}
                for p in (getattr(resp, "prompts", []) or [])
            ]
            return ToolResult(ok=True, output={"server": server_name, "prompts": items})
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error listando prompts MCP de '{server_name}': {exc}")

    def close(self) -> None:
        if self._loop is not None and self._stop_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop_event.set)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        self._sessions.clear()
        self._stacks.clear()
        self._tool_defs.clear()


def register_mcp_meta_tools(registry: ToolRegistry, bridge: MCPBridge) -> None:
    def _mcp_status() -> ToolResult:
        status = bridge.get_status()
        if not status:
            return ToolResult(
                ok=True,
                output="No hay servidores MCP configurados aún. Agrega tus servidores en mcp_config.json (o ~/.gemini/config/mcp_config.json).",
            )
        return ToolResult(ok=True, output={"servers": status, "tools_loaded": bridge.connected_tools_count})

    def _mcp_reload() -> ToolResult:
        count = bridge.start_and_register(registry)
        return ToolResult(ok=True, output={"reloaded": True, "tools_loaded": count, "servers": bridge.get_status()})

    registry.register(
        ToolSpec(
            name="mcp_list_servers",
            description="Muestra los servidores MCP conectados a Jarvis y cuántas herramientas expone cada uno.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=_mcp_status,
        )
    )
    registry.register(
        ToolSpec(
            name="mcp_list_resources",
            description="Lista los recursos disponibles en un servidor MCP conectado.",
            parameters={"type": "object", "properties": {"server_name": {"type": "string"}}, "required": ["server_name"]},
            handler=lambda server_name: bridge.list_resources_sync(server_name),
        )
    )
    registry.register(
        ToolSpec(
            name="mcp_read_resource",
            description="Lee el contenido de un recurso por URI en un servidor MCP conectado.",
            parameters={
                "type": "object",
                "properties": {"server_name": {"type": "string"}, "uri": {"type": "string"}},
                "required": ["server_name", "uri"],
            },
            handler=lambda server_name, uri: bridge.read_resource_sync(server_name, uri),
        )
    )
    registry.register(
        ToolSpec(
            name="mcp_list_prompts",
            description="Lista las plantillas de prompts expuestas por un servidor MCP conectado.",
            parameters={"type": "object", "properties": {"server_name": {"type": "string"}}, "required": ["server_name"]},
            handler=lambda server_name: bridge.list_prompts_sync(server_name),
        )
    )
    registry.register(
        ToolSpec(
            name="mcp_reload_servers",
            description="Recarga en caliente la configuración mcp_config.json y actualiza las herramientas MCP registradas.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=_mcp_reload,
        )
    )
