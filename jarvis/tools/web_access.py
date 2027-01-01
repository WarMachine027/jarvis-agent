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


_WIKI_UA = "AsistenteIALocal/1.0 (https://github.com/WarMachine027/jarvis-agent; local-assistant)"


def _search_ddgs_multi(q: str, limit: int) -> tuple[str, list[dict[str, str]]]:
    """Busca usando ddgs con cascada automática de motores (duckduckgo -> bing -> google -> auto)."""
    try:
        from ddgs import DDGS  # type: ignore
    except Exception:
        return "", []

    for backend in ("duckduckgo", "bing", "google", "auto"):
        try:
            raw = list(DDGS(timeout=8).text(q, region="es-es", max_results=limit, backend=backend))
            results: list[dict[str, str]] = []
            for item in raw:
                title = str(item.get("title") or "").strip()
                url = str(item.get("href") or item.get("url") or "").strip()
                snippet = str(item.get("body") or item.get("snippet") or "").strip()
                if title and url:
                    results.append({"title": title, "url": url, "snippet": snippet[:360]})
            if results:
                return f"ddgs:{backend}", results[:limit]
        except Exception as exc:
            logger.debug("web_search ddgs backend=%s falló para %r: %s", backend, q, exc)
    return "", []


def _search_ddg_html_direct(q: str, limit: int) -> list[dict[str, str]]:
    """Respaldo HTML directo (solo acepta HTTP 200 real; ignora HTTP 202 anti-bot)."""
    try:
        r = httpx.get(
            "https://html.duckduckgo.com/html/",
            params={"q": q},
            headers={"User-Agent": _UA, "Accept-Language": "es-419,es;q=0.9"},
            timeout=10.0,
            follow_redirects=True,
        )
        if r.status_code != 200:
            return []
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
                    "snippet": _strip_html(snip_raw)[:340],
                }
            )
        return results
    except Exception:
        return []


def _search_wikipedia_api(q: str, limit: int) -> list[dict[str, str]]:
    """Respaldo enciclopédico rápido y 100% gratuito vía MediaWiki API (ES -> EN)."""
    for lang in ("es", "en"):
        try:
            r = httpx.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": q,
                    "gsrlimit": min(limit, 5),
                    "prop": "extracts|info",
                    "exintro": 1,
                    "explaintext": 1,
                    "exchars": 500,
                    "inprop": "url",
                    "format": "json",
                    "utf8": 1,
                },
                headers={"User-Agent": _WIKI_UA},
                timeout=8.0,
            )
            if r.status_code != 200:
                continue
            pages = (r.json().get("query") or {}).get("pages") or {}
            if not pages:
                continue
            ordered = sorted(pages.values(), key=lambda p: int(p.get("index", 99)))
            results: list[dict[str, str]] = []
            for p in ordered[:limit]:
                title = str(p.get("title") or "").strip()
                url = str(p.get("fullurl") or "").strip()
                extract = re.sub(r"\s+", " ", str(p.get("extract") or "")).strip()
                if title and url:
                    results.append({"title": f"{title} (Wikipedia)", "url": url, "snippet": extract[:400]})
            if results:
                return results
        except Exception as exc:
            logger.debug("Wikipedia(%s) falló para %r: %s", lang, q, exc)
    return []


def _fetch_quick_excerpt(url: str, max_chars: int = 1200) -> str:
    """Extrae un extracto limpio rápido (4s) del primer resultado legible para ayudar a modelos locales pequeños."""
    u = (url or "").strip()
    low = u.lower()
    if not u.startswith(("http://", "https://")) or any(
        bad in low for bad in (".pdf", "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "scribd.com")
    ):
        return ""
    ok_url, _ = validate_public_url(u, resolve_dns=True)
    if not ok_url:
        return ""
    try:
        r = httpx.get(u, headers={"User-Agent": _UA, "Accept-Language": "es-419,es;q=0.9"}, timeout=4.5, follow_redirects=True)
        if r.status_code != 200:
            return ""
        ok_final, _ = validate_public_url(str(r.url), resolve_dns=True)
        if not ok_final:
            return ""
        ctype = (r.headers.get("content-type") or "").lower()
        if "html" not in ctype and "text" not in ctype:
            return ""
        txt = _strip_html(r.text)
        # Filtrar líneas cortas de menús/nav para ir directo a párrafos con sustancia
        good_lines = [ln for ln in txt.splitlines() if len(ln) >= 45]
        joined = "\n".join(good_lines) if good_lines else txt
        return joined[:max_chars].strip()
    except Exception:
        return ""


def web_search(query: str, max_results: int = 6) -> ToolResult:
    """Busca en internet con cascada multi-motor (ddgs DuckDuckGo/Bing/Google -> DDG HTML -> Wikipedia) sin claves API."""
    q = query.strip()
    if not q:
        return ToolResult(ok=False, output="La consulta de búsqueda está vacía.")
    limit = max(1, min(int(max_results), 15))
    try:
        source, results = _search_ddgs_multi(q, limit)
        if not results:
            results = _search_ddg_html_direct(q, limit)
            if results:
                source = "ddg_html"
        if not results:
            results = _search_wikipedia_api(q, limit)
            if results:
                source = "wikipedia"
        if not results:
            return ToolResult(
                ok=False,
                output=(
                    f"No se obtuvieron resultados web para '{q}'. "
                    "Intenta reformular la consulta con palabras clave más simples o abrir una página específica con `fetch_url`."
                ),
            )
        payload: dict[str, Any] = {"query": q, "source": source, "results": results}
        # Enriquecer con extracto real del primer resultado legible (o Wikipedia si los snippets son cortos)
        if source != "wikipedia":
            for item in results[:2]:
                ex = _fetch_quick_excerpt(item.get("url", ""), max_chars=1200)
                if len(ex) >= 160:
                    payload["top_excerpt"] = {"url": item.get("url", ""), "text": ex}
                    break
        return ToolResult(ok=True, output=payload)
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
