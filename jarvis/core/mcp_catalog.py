"""Catálogo extensible y auto-descubrimiento de servidores MCP para Asistente de IA Local.

Combina:
1. Fichas curadas para los plugins instalados (Canva, Figma, Google Workspace, Meshy, Gemini API, Android CLI).
2. Auto-descubrimiento dinámico desde `~/.gemini/config/plugins/*/mcp_config.json` y carpetas de skills
   (cualquier plugin/skill nuevo añadido por el usuario aparece automáticamente como su propia ficha).
3. Servidores MCP populares y fiables de la comunidad (Filesystem, Fetch, GitHub, Memory,
   Sequential Thinking, Playwright, Notion, Linear, Context7, SQLite, Obsidian, Brave Search).
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from jarvis.config import PROJECT_ROOT

NODE_DEFAULT_DIRS = (
    Path(r"C:\Program Files\nodejs"),
    Path(r"C:\Program Files (x86)\nodejs"),
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs",
)


def resolve_node_executable(name: str = "npx") -> Optional[str]:
    """Localiza `node` o `npx` en PATH o en las rutas estándar de Windows (útil sin reiniciar tras winget)."""
    found = shutil.which(name)
    if found:
        return found
    exts = (".cmd", ".exe", "") if os.name == "nt" else ("",)
    for d in NODE_DEFAULT_DIRS:
        if not str(d) or not d.exists():
            continue
        for ext in exts:
            cand = d / f"{name}{ext}"
            if cand.exists() and cand.is_file():
                return str(cand)
    return None


def is_node_installed() -> bool:
    return bool(resolve_node_executable("node") and resolve_node_executable("npx"))


def get_node_version() -> str:
    import subprocess

    node_bin = resolve_node_executable("node")
    if not node_bin:
        return ""
    try:
        out = subprocess.check_output(
            [node_bin, "--version"],
            timeout=4,
            stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        return out.decode("utf-8", errors="ignore").strip()
    except Exception:
        return "instalado"


def is_uvx_installed() -> bool:
    return bool(shutil.which("uvx"))


@dataclass
class MCPVariableSpec:
    name: str
    title: str
    description: str = ""
    link: str = ""


@dataclass
class MCPCatalogItem:
    server_id: str
    title: str
    icon: str
    category: str  # "installed" | "community" | "discovered"
    transport_label: str  # ej. "Node.js / OAuth", "HTTP directo / API Key", "Python / uvx"
    description: str
    config_entry: dict[str, Any] = field(default_factory=dict)
    auth_mode: str = "none"  # "none" | "oauth_remote" | "api_key" | "guide_only" | "sidecar_only"
    requires_node: bool = False
    requires_uvx: bool = False
    remote_login_url: str = ""
    guide_url: str = ""
    guide_text: str = ""
    plugin_source: str = ""
    skills_count: int = 0
    variables: list[MCPVariableSpec] = field(default_factory=list)
    default_folder_arg: bool = False  # Para filesystem/obsidian: pedir carpeta al usuario
    local_alt_label: str = ""
    local_alt_hint: str = ""


def _curated_items() -> list[MCPCatalogItem]:
    desktop_dir = str(Path.home() / "Desktop")
    return [
        # ---- PLUGINS / SERVICIOS PRINCIPALES ----
        MCPCatalogItem(
            server_id="canva",
            title="Canva",
            icon="🎨",
            category="installed",
            transport_label="Node.js / OAuth",
            description="Crea y edita presentaciones, flyers, posts y anuncios directamente en tu cuenta de Canva.",
            config_entry={"command": "npx", "args": ["-y", "mcp-remote", "https://mcp.canva.com/mcp"]},
            auth_mode="oauth_remote",
            requires_node=True,
            remote_login_url="https://mcp.canva.com/mcp",
            guide_url="https://www.canva.com/developers/docs/mcp/",
            guide_text="Conecta tu cuenta oficial de Canva vía OAuth en el navegador mediante `mcp-remote` (requiere Node.js).",
            plugin_source="plugin:canva",
        ),
        MCPCatalogItem(
            server_id="figma",
            title="Figma",
            icon="🧩",
            category="installed",
            transport_label="Node.js / OAuth",
            description="Diseña pantallas, genera diagramas en FigJam, lee variables y convierte diseños a código.",
            config_entry={"command": "npx", "args": ["-y", "mcp-remote", "https://mcp.figma.com/mcp"]},
            auth_mode="oauth_remote",
            requires_node=True,
            remote_login_url="https://mcp.figma.com/mcp",
            guide_url="https://developers.figma.com/docs/figma-mcp-server/",
            guide_text=(
                "Opción 1 (Remoto OAuth): pulsa Conectar para iniciar sesión en el navegador.\n"
                "Opción 2 (Local sin Node.js): en Figma Desktop activa Dev Mode → Enable MCP server "
                "y usa `{\"url\": \"http://127.0.0.1:3845/mcp\"}` en mcp_config.json."
            ),
            plugin_source="plugin:figma",
        ),
        MCPCatalogItem(
            server_id="google-workspace",
            title="Google Workspace",
            icon="📧",
            category="installed",
            transport_label="Node.js / OAuth Google",
            description="Gmail, Google Calendar, Docs, Drive, Sheets y Slides (requiere credencial OAuth propia en Google Cloud).",
            config_entry={"command": "npx", "args": ["-y", "@modelcontextprotocol/server-gdrive"]},
            auth_mode="guide_only",
            requires_node=True,
            guide_url="https://console.cloud.google.com/apis/credentials",
            guide_text=(
                "1. Crea un proyecto en Google Cloud Console y habilita Drive/Gmail/Calendar API.\n"
                "2. Crea credenciales OAuth 2.0 (Desktop app) y descarga `gcp-oauth.keys.json`.\n"
                "3. Alternativa 100% local sin OAuth ni Node.js: usa el Calendario `.ics` en Privacidad."
            ),
            plugin_source="plugin:gmail",
            local_alt_label="Abrir guía OAuth Google",
            local_alt_hint="Alternativa offline: Privacidad → Calendario .ics",
        ),
        MCPCatalogItem(
            server_id="meshy",
            title="Meshy 3D",
            icon="🧊",
            category="installed",
            transport_label="HTTP directo / API Key",
            description="Genera modelos 3D (GLB, FBX, OBJ, USDZ) y texturas desde texto o imagen. No requiere Node.js.",
            config_entry={
                "url": "https://mcp.meshy.ai/mcp",
                "headers": {"Authorization": "Bearer ${MESHY_API_KEY}"},
            },
            auth_mode="api_key",
            requires_node=False,
            guide_url="https://www.meshy.ai/developers/keys",
            guide_text=(
                "Meshy se conecta por HTTP directo (NO requiere Node.js). Solo necesitas una clave API "
                "de Meshy Developer Console (plan pago); se guarda como variable de entorno `MESHY_API_KEY` en Windows."
            ),
            plugin_source="plugin:meshy",
            variables=[
                MCPVariableSpec(
                    name="MESHY_API_KEY",
                    title="Meshy API Key",
                    description="Crea tu clave en Meshy Developer Console (sin restricción de IP).",
                    link="https://www.meshy.ai/developers/keys",
                )
            ],
        ),
        MCPCatalogItem(
            server_id="gemini-api-docs",
            title="Gemini API Docs",
            icon="✨",
            category="installed",
            transport_label="HTTP directo / 0 claves",
            description="Consulta en vivo la documentación oficial de Gemini API, Live, Imagen y Embeddings. No requiere Node.js ni claves.",
            config_entry={"url": "https://gemini-api-docs-mcp.dev"},
            auth_mode="none",
            requires_node=False,
            guide_url="https://ai.google.dev/gemini-api/docs",
            guide_text="Servidor Streamable HTTP público oficial: conéctalo en 1 clic sin Node.js y sin API key.",
            plugin_source="plugin:gemini-api",
        ),
        MCPCatalogItem(
            server_id="android-cli",
            title="Android CLI / ADB",
            icon="🤖",
            category="installed",
            transport_label="CLI local (sin Node.js)",
            description="Controla emuladores AVD, dispositivos ADB y capturas Android mediante la herramienta oficial `android` CLI.",
            config_entry={},
            auth_mode="guide_only",
            requires_node=False,
            guide_url="https://developer.android.com/tools/adb",
            guide_text=(
                "Estas skills no usan Node.js ni un servidor MCP externo: requieren Android SDK / `adb` "
                "y el binario `android` CLI en tu PATH de Windows."
            ),
            plugin_source="plugin:android-cli-plugin",
        ),
        # ---- SERVIDORES POPULARES DE LA COMUNIDAD ----
        MCPCatalogItem(
            server_id="filesystem",
            title="Filesystem (Archivos seguros)",
            icon="📁",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Lectura, búsqueda y edición avanzada restringida a la carpeta que elijas (ej. Escritorio o Proyectos).",
            config_entry={
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", desktop_dir],
            },
            auth_mode="none",
            requires_node=True,
            default_folder_arg=True,
            guide_url="https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem",
            guide_text="Servidor oficial MCP para explorar y editar archivos de forma segura dentro de una carpeta autorizada.",
        ),
        MCPCatalogItem(
            server_id="fetch",
            title="Fetch Web (Python)",
            icon="🌐",
            category="community",
            transport_label="Python / uvx (0 claves)",
            description="Descarga páginas web y las convierte a Markdown limpio para lectura rápida del LLM (sin Node.js).",
            config_entry={"command": "uvx", "args": ["mcp-server-fetch"]},
            auth_mode="none",
            requires_node=False,
            requires_uvx=True,
            guide_url="https://github.com/modelcontextprotocol/servers/tree/main/src/fetch",
            guide_text="Servidor oficial MCP en Python (`uvx mcp-server-fetch`). Requiere tener `uv` instalado (`pip install uv`).",
        ),
        MCPCatalogItem(
            server_id="github",
            title="GitHub",
            icon="🐙",
            category="community",
            transport_label="Node.js / Token",
            description="Consulta repositorios, issues, pull requests y commits directamente desde tu asistente local.",
            config_entry={
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-github"],
                "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_PERSONAL_ACCESS_TOKEN}"},
            },
            auth_mode="api_key",
            requires_node=True,
            guide_url="https://github.com/settings/tokens",
            guide_text="Crea un Personal Access Token en GitHub y guárdalo como variable `GITHUB_PERSONAL_ACCESS_TOKEN` en Windows.",
            variables=[
                MCPVariableSpec(
                    name="GITHUB_PERSONAL_ACCESS_TOKEN",
                    title="GitHub Personal Access Token",
                    description="Token con permisos `repo` o solo lectura según lo que quieras permitir.",
                    link="https://github.com/settings/tokens",
                )
            ],
        ),
        MCPCatalogItem(
            server_id="playwright",
            title="Playwright Browser",
            icon="🎭",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Automatización web completa (navegar, clic, rellenar formularios, capturas) sin API keys.",
            config_entry={"command": "npx", "args": ["-y", "@playwright/mcp@latest"]},
            auth_mode="none",
            requires_node=True,
            guide_url="https://github.com/microsoft/playwright-mcp",
            guide_text="Servidor oficial de Microsoft para controlar un navegador Chromium/Edge con árbol de accesibilidad.",
        ),
        MCPCatalogItem(
            server_id="memory",
            title="Memory Graph (Local)",
            icon="🧠",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Grafo persistente de conocimiento local (entidades, relaciones y observaciones) en un JSON.",
            config_entry={"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]},
            auth_mode="none",
            requires_node=True,
            guide_url="https://github.com/modelcontextprotocol/servers/tree/main/src/memory",
            guide_text="Complementa la memoria interna del asistente con un grafo estructurado 100% offline.",
        ),
        MCPCatalogItem(
            server_id="sequential-thinking",
            title="Sequential Thinking",
            icon="🧩",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Razonamiento estructurado paso a paso con revisión de hipótesis para problemas de ingeniería o código.",
            config_entry={"command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"]},
            auth_mode="none",
            requires_node=True,
            guide_url="https://github.com/modelcontextprotocol/servers/tree/main/src/sequentialthinking",
            guide_text="Ideal para modelos locales cuando `think` está apagado: añade razonamiento estructurado bajo demanda.",
        ),
        MCPCatalogItem(
            server_id="context7",
            title="Context7 Docs",
            icon="📚",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Inyecta documentación actualizada y ejemplos reales de librerías de programación en el contexto.",
            config_entry={"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
            auth_mode="none",
            requires_node=True,
            guide_url="https://github.com/upstash/context7",
            guide_text="Uno de los MCPs más usados por la comunidad dev para evitar respuestas con APIs viejas.",
        ),
        MCPCatalogItem(
            server_id="notion",
            title="Notion",
            icon="📝",
            category="community",
            transport_label="Node.js / OAuth",
            description="Busca, lee y crea páginas, notas y bases de datos en tu espacio de trabajo de Notion.",
            config_entry={"command": "npx", "args": ["-y", "mcp-remote", "https://mcp.notion.com/mcp"]},
            auth_mode="oauth_remote",
            requires_node=True,
            remote_login_url="https://mcp.notion.com/mcp",
            guide_url="https://developers.notion.com/docs/mcp",
            guide_text="Servidor MCP oficial de Notion con inicio de sesión OAuth en el navegador.",
        ),
        MCPCatalogItem(
            server_id="linear",
            title="Linear",
            icon="📋",
            category="community",
            transport_label="Node.js / OAuth",
            description="Gestiona tareas, issues, ciclos y proyectos de desarrollo en Linear.",
            config_entry={"command": "npx", "args": ["-y", "mcp-remote", "https://mcp.linear.app/mcp"]},
            auth_mode="oauth_remote",
            requires_node=True,
            remote_login_url="https://linear.app/docs/mcp",
            guide_url="https://linear.app/docs/mcp",
            guide_text="Servidor MCP oficial de Linear con autenticación OAuth en el navegador.",
        ),
        MCPCatalogItem(
            server_id="sqlite",
            title="SQLite Local (Python)",
            icon="🗄️",
            category="community",
            transport_label="Python / uvx (0 claves)",
            description="Consulta y analiza bases de datos `.db` / `.sqlite` locales sin depender de Node.js.",
            config_entry={"command": "uvx", "args": ["mcp-server-sqlite", "--db-path", str(PROJECT_ROOT / "data" / "local.db")]},
            auth_mode="none",
            requires_node=False,
            requires_uvx=True,
            guide_url="https://github.com/modelcontextprotocol/servers",
            guide_text="Requiere `uv` (`pip install uv`). Edita `--db-path` en mcp_config.json para apuntar a tu archivo `.db`.",
        ),
        MCPCatalogItem(
            server_id="obsidian",
            title="Obsidian Vault",
            icon="💎",
            category="community",
            transport_label="Node.js / 0 claves",
            description="Lee, busca y crea notas Markdown directamente en tu bóveda local de Obsidian.",
            config_entry={"command": "npx", "args": ["-y", "@bitbonsai/mcpvault@latest", desktop_dir]},
            auth_mode="none",
            requires_node=True,
            default_folder_arg=True,
            guide_url="https://github.com/bitbonsai/mcpvault",
            guide_text="Elige la carpeta de tu bóveda de Obsidian al pulsar Conectar (100% local, sin internet).",
        ),
        MCPCatalogItem(
            server_id="brave-search",
            title="Brave Search",
            icon="🦁",
            category="community",
            transport_label="Node.js / API Key",
            description="Búsqueda web rápida y privada mediante la API de Brave (plan gratuito mensual disponible).",
            config_entry={
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-brave-search"],
                "env": {"BRAVE_API_KEY": "${BRAVE_API_KEY}"},
            },
            auth_mode="api_key",
            requires_node=True,
            guide_url="https://brave.com/search/api/",
            guide_text="Obtén tu clave gratuita en Brave Search API y guárdala como variable `BRAVE_API_KEY` en Windows.",
            variables=[
                MCPVariableSpec(
                    name="BRAVE_API_KEY",
                    title="Brave Search API Key",
                    description="Clave API del portal de desarrolladores de Brave.",
                    link="https://brave.com/search/api/",
                )
            ],
        ),
    ]


def _extract_guide_url_from_text(text: str) -> str:
    urls = re.findall(r"https?://[^\s\)\]>\"']+", text or "")
    for u in urls:
        if any(k in u.lower() for k in ("mcp", "docs", "developer", "github.com", "console.", "keys", "api")):
            return u.rstrip(".,;")
    return urls[0].rstrip(".,;") if urls else ""


def _infer_auth_and_transport(entry: dict[str, Any]) -> tuple[str, str, bool, bool, list[MCPVariableSpec]]:
    cmd = str(entry.get("command") or "").strip().lower()
    url = str(entry.get("url") or entry.get("serverUrl") or "").strip()
    args = [str(a) for a in (entry.get("args") or [])]
    vars_out: list[MCPVariableSpec] = []

    raw_vars = entry.get("variables")
    if isinstance(raw_vars, list):
        for v in raw_vars:
            if isinstance(v, dict) and v.get("name"):
                vars_out.append(
                    MCPVariableSpec(
                        name=str(v["name"]),
                        title=str(v.get("title") or v["name"]),
                        description=str(v.get("description") or ""),
                        link=str(v.get("link") or ""),
                    )
                )

    # Detectar placeholders ${VAR} aunque no exista 'variables'
    blob = json.dumps(entry)
    for m in re.findall(r"\$\{([A-Z0-9_]+)\}", blob):
        if not any(v.name == m for v in vars_out):
            vars_out.append(MCPVariableSpec(name=m, title=m, description=f"Variable de entorno requerida: {m}"))

    if cmd == "agy-node":
        return "sidecar_only", "Sidecar interno Antigravity", False, False, vars_out
    if cmd in ("npx", "node", "npm"):
        if vars_out:
            return "api_key", "Node.js / API Key", True, False, vars_out
        if "mcp-remote" in args:
            return "oauth_remote", "Node.js / OAuth", True, False, vars_out
        return "none", "Node.js / Local", True, False, vars_out
    if cmd in ("uvx", "uv"):
        return ("api_key" if vars_out else "none"), "Python / uvx", False, True, vars_out
    if cmd in ("python", "python3"):
        return ("api_key" if vars_out else "none"), "Python / Local", False, False, vars_out
    if url:
        if vars_out:
            return "api_key", "HTTP directo / API Key", False, False, vars_out
        return "oauth_remote", "HTTP remoto / Guía oficial", False, False, vars_out
    return "guide_only", "Guía oficial", False, False, vars_out


def build_mcp_catalog(skill_manager: Any = None, extra_plugin_dirs: Optional[list[Path]] = None) -> list[MCPCatalogItem]:
    """Construye el catálogo completo fusionando fichas curadas + auto-descubrimiento de plugins/skills."""
    items = _curated_items()
    by_id: dict[str, MCPCatalogItem] = {it.server_id.lower(): it for it in items}
    by_plugin: dict[str, MCPCatalogItem] = {it.plugin_source.lower(): it for it in items if it.plugin_source}

    # Contar skills por fuente instalada
    source_counts: dict[str, int] = {}
    if skill_manager is not None:
        try:
            for sk in skill_manager.all_skills():
                src = str(sk.source or "").lower()
                source_counts[src] = source_counts.get(src, 0) + 1
        except Exception:
            pass
    for it in items:
        if it.server_id == "google-workspace":
            it.skills_count = sum(
                source_counts.get(p, 0)
                for p in ("plugin:gmail", "plugin:gcalendar", "plugin:gdocs", "plugin:gdrive", "plugin:gsheets", "plugin:gslides")
            )
        elif it.plugin_source and it.plugin_source.lower() in source_counts:
            it.skills_count = source_counts[it.plugin_source.lower()]

    # Auto-descubrir plugins instalados que tengan mcp_config.json o SKILL.md mencionando MCP
    plugin_roots: list[Path] = [Path.home() / ".gemini" / "config" / "plugins"]
    if extra_plugin_dirs:
        plugin_roots.extend(extra_plugin_dirs)

    for root in plugin_roots:
        if not root.exists():
            continue
        try:
            subdirs = sorted(p for p in root.iterdir() if p.is_dir())
        except Exception:
            continue
        for pdir in subdirs:
            plugin_src = f"plugin:{pdir.name}".lower()
            mcp_file = pdir / "mcp_config.json"
            if not mcp_file.exists():
                mcp_file = pdir / ".mcp.json"
            if mcp_file.exists():
                try:
                    raw = json.loads(mcp_file.read_text(encoding="utf-8", errors="replace"))
                    servers = raw.get("mcpServers") if isinstance(raw, dict) else {}
                except Exception:
                    servers = {}
                if isinstance(servers, dict):
                    for srv_name, srv_cfg in servers.items():
                        if not isinstance(srv_cfg, dict):
                            continue
                        sid_low = str(srv_name).lower()
                        if sid_low in by_id:
                            # Actualizar variables/guía si el plugin oficial aporta más detalles
                            cur = by_id[sid_low]
                            if not cur.guide_url and srv_cfg.get("variables"):
                                lnk = str(srv_cfg["variables"][0].get("link") or "")
                                if lnk:
                                    cur.guide_url = lnk
                            continue
                        auth_mode, t_lbl, req_node, req_uvx, vars_out = _infer_auth_and_transport(srv_cfg)
                        clean_entry: dict[str, Any] = {}
                        if srv_cfg.get("serverUrl") or srv_cfg.get("url"):
                            clean_entry["url"] = str(srv_cfg.get("url") or srv_cfg.get("serverUrl"))
                        if srv_cfg.get("command"):
                            clean_entry["command"] = str(srv_cfg["command"])
                            clean_entry["args"] = [str(a) for a in (srv_cfg.get("args") or [])]
                        if srv_cfg.get("headers"):
                            clean_entry["headers"] = dict(srv_cfg["headers"])
                        if srv_cfg.get("env"):
                            clean_entry["env"] = dict(srv_cfg["env"])

                        # Buscar link oficial en variables o en SKILL.md
                        g_url = ""
                        if vars_out and vars_out[0].link:
                            g_url = vars_out[0].link
                        if not g_url:
                            for sk_md in (pdir / "skills").rglob("SKILL.md") if (pdir / "skills").exists() else ():
                                g_url = _extract_guide_url_from_text(sk_md.read_text(encoding="utf-8", errors="replace")[:3000])
                                if g_url:
                                    break

                        if auth_mode == "sidecar_only":
                            desc = f"Visualizador interno exclusivo de Antigravity (plugin '{pdir.name}'); no se conecta como MCP externo."
                            cat = "discovered"
                        elif cmd_is_local_sidecar(clean_entry):
                            desc = f"Sidecar local de Antigravity (plugin '{pdir.name}'). Requiere Node.js y el entorno de sidecar."
                            auth_mode = "sidecar_only"
                            cat = "discovered"
                        else:
                            desc = f"Servidor MCP auto-detectado desde el plugin '{pdir.name}'."
                            cat = "installed"

                        new_item = MCPCatalogItem(
                            server_id=str(srv_name),
                            title=str(srv_name).replace("_", " ").replace("-", " ").title(),
                            icon="🔌" if auth_mode != "sidecar_only" else "🖥️",
                            category=cat,
                            transport_label=t_lbl,
                            description=desc,
                            config_entry=clean_entry,
                            auth_mode=auth_mode,
                            requires_node=req_node,
                            requires_uvx=req_uvx,
                            remote_login_url=clean_entry.get("url", "") if auth_mode == "oauth_remote" else "",
                            guide_url=g_url,
                            guide_text=(
                                f"Detectado automáticamente en `{mcp_file}`."
                                + (f" Requiere: {', '.join(v.name for v in vars_out)}." if vars_out else "")
                            ),
                            plugin_source=plugin_src,
                            skills_count=source_counts.get(plugin_src, 0),
                            variables=vars_out,
                        )
                        items.append(new_item)
                        by_id[sid_low] = new_item
                        by_plugin[plugin_src] = new_item
            elif plugin_src not in by_plugin and source_counts.get(plugin_src, 0) > 0:
                # Plugin nuevo sin mcp_config.json pero cuyo SKILL.md mencione MCP
                sk_dir = pdir / "skills"
                if not sk_dir.exists():
                    continue
                for sk_md in list(sk_dir.rglob("SKILL.md"))[:3]:
                    txt = sk_md.read_text(encoding="utf-8", errors="replace")[:2500]
                    if re.search(r"\bmcp\b", txt, flags=re.IGNORECASE):
                        g_url = _extract_guide_url_from_text(txt)
                        sid = pdir.name
                        if sid.lower() in by_id:
                            break
                        new_item = MCPCatalogItem(
                            server_id=sid,
                            title=sid.replace("-", " ").replace("_", " ").title(),
                            icon="🧩",
                            category="discovered",
                            transport_label="Guía oficial",
                            description=f"Plugin '{sid}' detectado con referencias a MCP (añade su config en mcp_config.json).",
                            auth_mode="guide_only",
                            requires_node=False,
                            guide_url=g_url,
                            guide_text=f"Revisa `{sk_md}` para ver las instrucciones oficiales de conexión de '{sid}'.",
                            plugin_source=plugin_src,
                            skills_count=source_counts.get(plugin_src, 0),
                        )
                        items.append(new_item)
                        by_id[sid.lower()] = new_item
                        by_plugin[plugin_src] = new_item
                        break

    # Detectar skills locales en data/skills/ que mencionen MCP
    local_skills_dir = PROJECT_ROOT / "data" / "skills"
    if local_skills_dir.exists():
        for sk_md in sorted(local_skills_dir.rglob("SKILL.md")):
            try:
                txt = sk_md.read_text(encoding="utf-8", errors="replace")[:2500]
            except Exception:
                continue
            if re.search(r"\bmcp\b", txt, flags=re.IGNORECASE):
                sid = f"skill-{sk_md.parent.name}".lower()
                if sid in by_id:
                    continue
                g_url = _extract_guide_url_from_text(txt)
                items.append(
                    MCPCatalogItem(
                        server_id=sid,
                        title=sk_md.parent.name.replace("-", " ").replace("_", " ").title(),
                        icon="📄",
                        category="discovered",
                        transport_label="Skill local / Guía oficial",
                        description=f"Skill local '{sk_md.parent.name}' que referencia herramientas MCP.",
                        auth_mode="guide_only",
                        guide_url=g_url,
                        guide_text=f"Archivo: `{sk_md}`. Configura su servidor MCP en `mcp_config.json`.",
                        plugin_source="local",
                        skills_count=1,
                    )
                )

    return items


def cmd_is_local_sidecar(entry: dict[str, Any]) -> bool:
    args = [str(a).lower() for a in (entry.get("args") or [])]
    return any("sidecars/" in a or "mcp_entry.cjs" in a for a in args)


def load_local_mcp_config() -> dict[str, Any]:
    cfg_p = PROJECT_ROOT / "mcp_config.json"
    if cfg_p.exists():
        try:
            loaded = json.loads(cfg_p.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                loaded.setdefault("mcpServers", {})
                return loaded
        except Exception:
            pass
    return {"mcpServers": {}}


def save_mcp_server_entry(server_id: str, entry: dict[str, Any]) -> Path:
    cfg_p = PROJECT_ROOT / "mcp_config.json"
    data = load_local_mcp_config()
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    servers[server_id] = entry
    cfg_p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg_p


def remove_mcp_server_entry(server_id: str) -> bool:
    cfg_p = PROJECT_ROOT / "mcp_config.json"
    if not cfg_p.exists():
        return False
    data = load_local_mcp_config()
    servers = data.get("mcpServers")
    if isinstance(servers, dict) and server_id in servers:
        del servers[server_id]
        cfg_p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return True
    return False


def set_windows_user_env_var(name: str, value: str) -> bool:
    """Guarda una variable de entorno de usuario en Windows (`setx`) y en el proceso actual."""
    clean_name = (name or "").strip()
    if not clean_name or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", clean_name):
        return False
    os.environ[clean_name] = value
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, clean_name, 0, winreg.REG_SZ, value)
            return True
        except Exception:
            return False
    return True
