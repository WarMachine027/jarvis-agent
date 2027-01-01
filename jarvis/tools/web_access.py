"""Herramientas ligeras de acceso web (búsqueda + lectura de URL) y búsqueda local de archivos."""

from __future__ import annotations

import fnmatch
import html
import logging
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from jarvis.core.known_folders import resolve_path_accent_insensitive
from jarvis.core.redact import is_sensitive_file, validate_public_url
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript|svg).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?is)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _clean_ddg_href(href: str) -> str:
    href = html.unescape(href)
    if "uddg=" in href:
        try:
            qs = parse_qs(urlparse(href).query)
            if "uddg" in qs:
                return unquote(qs["uddg"][0])
        except Exception:
            pass
    return href


def web_search(query: str, max_results: int = 6) -> ToolResult:
    """Busca en internet usando DuckDuckGo HTML sin requerir claves API."""
    q = query.strip()
    if not q:
        return ToolResult(ok=False, output="La consulta de búsqueda está vacía.")
    limit = max(1, min(int(max_results), 15))
    try:
        r = httpx.get(
            "https://html.duckduckgo.com/html/",
            params={"q": q},
            headers={"User-Agent": _UA},
            timeout=15.0,
            follow_redirects=True,
        )
        r.raise_for_status()
        body = r.text
        matches = re.findall(
            r'(?is)<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            body,
        )
        snippets = re.findall(
            r'(?is)<a[^>]*class="result__snippet"[^>]*>(.*?)</a>|<div[^>]*class="result__snippet"[^>]*>(.*?)</div>',
            body,
        )
        results: list[dict[str, str]] = []
        for idx, (href, title_html) in enumerate(matches[:limit]):
            snip_raw = ""
            if idx < len(snippets):
                snip_raw = snippets[idx][0] or snippets[idx][1] or ""
            results.append(
                {
                    "title": _strip_html(title_html),
                    "url": _clean_ddg_href(href),
                    "snippet": _strip_html(snip_raw)[:300],
                }
            )
        return ToolResult(ok=True, output={"query": q, "results": results})
    except Exception as exc:
        logger.warning("Error en web_search(%r): %s", q, exc)
        return ToolResult(ok=False, output=f"Error buscando en la web: {exc}")


def fetch_url(url: str, max_chars: int = 8000) -> ToolResult:
    """Descarga y extrae texto legible de una URL pública (HTTP/HTTPS) con protección SSRF en cada redirección."""
    u = url.strip()
    if not u.startswith(("http://", "https://")):
        return ToolResult(ok=False, output="La URL debe comenzar con http:// o https://")
    ok_url, reason = validate_public_url(u, resolve_dns=True)
    if not ok_url:
        return ToolResult(ok=False, output=f"URL bloqueada por seguridad SSRF: {reason}")
    try:
        current = u
        status_code = 0
        final_url = u
        ctype = ""
        raw_bytes = b""
        max_bytes = 2 * 1024 * 1024
        with httpx.Client(headers={"User-Agent": _UA}, timeout=15.0, follow_redirects=False) as client:
            for _hop in range(6):
                with client.stream("GET", current) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        loc = (r.headers.get("location") or "").strip()
                        if not loc:
                            break
                        nxt = urljoin(current, loc)
                        ok_hop, reason_hop = validate_public_url(nxt, resolve_dns=True)
                        if not ok_hop:
                            return ToolResult(ok=False, output=f"Redirección bloqueada por seguridad SSRF: {reason_hop}")
                        current = nxt
                        continue
                    r.raise_for_status()
                    status_code = r.status_code
                    final_url = str(r.url)
                    ctype = r.headers.get("content-type", "").lower()
                    if any(b in ctype for b in ("image/", "audio/", "video/", "application/octet-stream", "application/zip", "application/pdf")):
                        return ToolResult(ok=False, output=f"Tipo de contenido binario no legible como texto ({ctype}).")
                    chunks: list[bytes] = []
                    total = 0
                    for ch in r.iter_bytes():
                        total += len(ch)
                        if total > max_bytes:
                            break
                        chunks.append(ch)
                    raw_bytes = b"".join(chunks)
                    break
        text = raw_bytes.decode("utf-8", errors="replace")
        if "html" in ctype or "<html" in text[:400].lower():
            text = _strip_html(text)
        limit = max(500, min(int(max_chars), 20000))
        truncated = len(text) > limit
        if truncated:
            text = text[:limit] + "\n... [truncado]"
        return ToolResult(
            ok=True,
            output={"url": final_url, "status": status_code, "truncated": truncated, "content": text},
        )
    except Exception as exc:
        logger.warning("Error en fetch_url(%r): %s", u, exc)
        return ToolResult(ok=False, output=f"Error leyendo la URL: {exc}")


def search_files(
    directory: str,
    pattern: str = "*",
    content_query: str = "",
    max_results: int = 40,
) -> ToolResult:
    """Busca archivos por nombre (glob) y opcionalmente por texto interno."""
    resolved = resolve_path_accent_insensitive(directory)
    root = resolved if resolved is not None else Path(directory).expanduser()
    if not root.exists() or not root.is_dir():
        return ToolResult(ok=False, output=f"El directorio no existe: {directory}")
    limit = max(1, min(int(max_results), 150))
    needle = content_query.strip().lower()
    pat = (pattern or "*").strip()
    skip_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", "target"}
    matches: list[dict[str, Any]] = []

    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in skip_dirs]
            for fn in filenames:
                if not fnmatch.fnmatch(fn.lower(), pat.lower()):
                    continue
                p = Path(dirpath) / fn
                if is_sensitive_file(p):
                    continue
                try:
                    sz = p.stat().st_size
                except OSError:
                    continue
                if not needle:
                    matches.append({"path": str(p), "size": sz})
                else:
                    if sz > 2_000_000:
                        continue
                    try:
                        txt = p.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    if needle in txt.lower():
                        hit_line = ""
                        hit_num = 0
                        for idx, ln in enumerate(txt.splitlines(), 1):
                            if needle in ln.lower():
                                hit_num = idx
                                hit_line = ln.strip()[:200]
                                break
                        matches.append({"path": str(p), "line": hit_num, "preview": hit_line})
                if len(matches) >= limit:
                    break
            if len(matches) >= limit:
                break
        return ToolResult(
            ok=True,
            output={"directory": str(root), "pattern": pattern, "content_query": content_query, "matches": matches},
        )
    except Exception as exc:
        return ToolResult(ok=False, output=f"Error buscando archivos: {exc}")


def register_web_and_search_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="web_search",
            description="Busca información actualizada en la web (sin abrir navegador).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Consulta de búsqueda."},
                    "max_results": {"type": "integer", "description": "Máximo de resultados (predeterminado 6)."},
                },
                "required": ["query"],
            },
            handler=web_search,
        )
    )
    registry.register(
        ToolSpec(
            name="fetch_url",
            description="Lee el contenido textual de una página web o API pública HTTP/HTTPS.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL completa (http:// o https://)."},
                    "max_chars": {"type": "integer", "description": "Límite de caracteres (predeterminado 8000)."},
                },
                "required": ["url"],
            },
            handler=fetch_url,
        )
    )
    registry.register(
        ToolSpec(
            name="search_files",
            description="Busca archivos en una carpeta por patrón (ej. '*.py') y opcionalmente por texto dentro de ellos.",
            parameters={
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "Carpeta raíz donde buscar."},
                    "pattern": {"type": "string", "description": "Patrón glob (predeterminado '*')."},
                    "content_query": {"type": "string", "description": "Texto opcional a buscar dentro de los archivos."},
                    "max_results": {"type": "integer", "description": "Máximo de resultados (predeterminado 40)."},
                },
                "required": ["directory"],
            },
            handler=search_files,
        )
    )
