"""Base de Conocimiento Local e Investigación Profunda (SQLite FTS5 BM25 + Embeddings Ollama opcionales).

Supera la limitación de `SQLiteMemory` en OpenJarvis (que exige compilar extensión Rust):
- Funciona 100% en Python puro usando `sqlite3` con `FTS5` integrado en Windows.
- Soporta búsqueda híbrida RRF combinando BM25 (FTS5) + similitud coseno con embeddings locales de Ollama
  (`nomic-embed-text`, `all-minilm`, `mxbai-embed-large`, `bge-m3`) si el usuario tiene alguno instalado,
  cayendo automáticamente a FTS5 puro en portátiles CPU sin requerir descargas adicionales.
- Extrae texto de `.md`, `.txt`, `.py`, `.ts`, `.js`, `.json`, `.yaml`, `.csv`, `.html`, `.pdf` y `.docx`.
- Excluye automáticamente archivos sensibles (`.env`, `*.key`, `*.pem`, `id_rsa`, etc.) y redacta secretos.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Optional

import httpx

from jarvis.config import PROJECT_ROOT
from jarvis.core.redact import is_sensitive_file, redact_secrets
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)

DEFAULT_KB_DB = PROJECT_ROOT / "data" / "knowledge.db"
INDEXABLE_EXTS = {
    ".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".sql", ".ps1",
    ".c", ".cpp", ".h", ".java", ".cs", ".go", ".rs", ".tex", ".pdf", ".docx",
}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", "browser_profile"}
EMBED_CANDIDATES = ("nomic-embed-text", "all-minilm", "mxbai-embed-large", "bge-m3")


def _extract_docx_text(path: Path) -> str:
    """Extrae párrafos de un .docx usando solo la biblioteca estándar (zipfile + XML)."""
    out: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        raw_xml = zf.read("word/document.xml")
    root = ET.fromstring(raw_xml)
    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag == "t" and elem.text:
            out.append(elem.text)
        elif tag in ("p", "br", "tr"):
            out.append("\n")
    text = "".join(out)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        pages: list[str] = []
        for idx, p in enumerate(reader.pages[:120], start=1):
            t = (p.extract_text() or "").strip()
            if t:
                pages.append(f"[Página {idx}]\n{t}")
        return "\n\n".join(pages)
    except Exception as exc:
        logger.debug("No se pudo extraer PDF %s: %s", path, exc)
        return ""


def extract_document_text(path: Path, max_chars: int = 180000) -> str:
    """Lee texto limpio de documentos soportados para indexación local."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        txt = _extract_pdf_text(path)
    elif ext == ".docx":
        txt = _extract_docx_text(path)
    else:
        txt = path.read_text(encoding="utf-8", errors="replace")
    return txt[:max_chars]


def chunk_text(text: str, chunk_size: int = 900, overlap: int = 140) -> list[str]:
    """Divide un documento en fragmentos legibles respetando saltos de párrafo."""
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    start = 0
    n = len(clean)
    while start < n:
        end = min(n, start + chunk_size)
        if end < n:
            brk = clean.rfind("\n", start + chunk_size // 2, end)
            if brk == -1:
                brk = clean.rfind(". ", start + chunk_size // 2, end)
            if brk != -1 and brk > start:
                end = brk + 1
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        start = max(start + 1, end - overlap)
    return chunks


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na < 1e-8 or nb < 1e-8:
        return 0.0
    return dot / (na * nb)


class LocalKnowledgeBase:
    """Almacén RAG 100% local basado en SQLite FTS5 + embeddings opcionales en Ollama."""

    def __init__(self, db_path: str | Path = DEFAULT_KB_DB, ollama_base_url: str = "http://127.0.0.1:11434") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ollama_base_url = ollama_base_url.rstrip("/")
        self._fts5_enabled = False
        self._embed_model_cache: Optional[str] = None
        self._embed_checked_at: float = 0.0
        self._init_schema()

    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return contextlib.closing(conn)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS kb_chunks (
                        id          TEXT PRIMARY KEY,
                        source      TEXT NOT NULL,
                        title       TEXT NOT NULL,
                        doc_type    TEXT NOT NULL,
                        chunk_index INTEGER NOT NULL,
                        content     TEXT NOT NULL,
                        embedding   TEXT DEFAULT '',
                        indexed_at  REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_kb_source ON kb_chunks(source);
                    CREATE INDEX IF NOT EXISTS idx_kb_type ON kb_chunks(doc_type);
                    """
                )
                try:
                    conn.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                            id UNINDEXED,
                            title,
                            source,
                            content,
                            tokenize='unicode61 remove_diacritics 2'
                        );
                        """
                    )
                    self._fts5_enabled = True
                except sqlite3.Error as exc:
                    logger.warning("SQLite FTS5 no disponible (%s); usando búsqueda LIKE de respaldo.", exc)
                    self._fts5_enabled = False

    def _detect_local_embed_model(self) -> Optional[str]:
        if (time.monotonic() - self._embed_checked_at) < 60.0:
            return self._embed_model_cache
        self._embed_checked_at = time.monotonic()
        try:
            r = httpx.get(f"{self.ollama_base_url}/api/tags", timeout=1.8)
            if r.status_code == 200:
                names = [str(m.get("name", "")) for m in (r.json().get("models") or [])]
                for cand in EMBED_CANDIDATES:
                    hit = next((n for n in names if n == cand or n.startswith(f"{cand}:")), None)
                    if hit:
                        self._embed_model_cache = hit
                        return hit
        except Exception:
            pass
        self._embed_model_cache = None
        return None

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        model = self._detect_local_embed_model()
        if not model or not texts:
            return []
        try:
            r = httpx.post(
                f"{self.ollama_base_url}/api/embed",
                json={"model": model, "input": texts},
                timeout=20.0,
            )
            if r.status_code == 200:
                embs = r.json().get("embeddings") or []
                if len(embs) == len(texts):
                    return embs
        except Exception:
            pass
        return []

    def _resolve_kb_path(self, path: str | Path) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            # Resolver contra PROJECT_ROOT si cwd es System32 (ej. bajo wscript.exe)
            if not p.exists() and (PROJECT_ROOT / p).exists():
                return (PROJECT_ROOT / p).resolve()
        return p.resolve()

    def index_file(self, file_path: str | Path, use_embeddings: bool = True) -> tuple[bool, int, str]:
        p = self._resolve_kb_path(file_path)
        if not p.exists() or not p.is_file():
            return False, 0, f"No existe el archivo: {p}"
        if is_sensitive_file(p):
            return False, 0, f"Omitido por privacidad (archivo sensible): {p.name}"
        if p.suffix.lower() not in INDEXABLE_EXTS:
            return False, 0, f"Extensión no indexable: {p.suffix}"
        if p.stat().st_size > 25_000_000:
            return False, 0, f"Archivo demasiado grande (>25 MB): {p.name}"

        try:
            raw_text = extract_document_text(p)
        except Exception as exc:
            return False, 0, f"Error leyendo {p.name}: {exc}"

        sanitized = redact_secrets(raw_text)
        chunks = chunk_text(sanitized)
        if not chunks:
            return False, 0, f"Sin texto legible en {p.name}"

        embeddings = self._embed_texts(chunks[:64]) if use_embeddings else []
        source_str = os.path.normcase(str(p)) if os.name == "nt" else str(p)
        title = p.name
        doc_type = p.suffix.lower().lstrip(".") or "txt"
        now = time.time()

        with self._connect() as conn:
            with conn:
                conn.execute("DELETE FROM kb_chunks WHERE source = ?", (source_str,))
                if self._fts5_enabled:
                    conn.execute("DELETE FROM kb_chunks_fts WHERE source = ?", (source_str,))

                for idx, ch in enumerate(chunks):
                    cid = hashlib.sha256(f"{source_str}#{idx}".encode("utf-8")).hexdigest()[:20]
                    emb_json = json.dumps(embeddings[idx]) if idx < len(embeddings) else ""
                    conn.execute(
                        """
                        INSERT INTO kb_chunks (id, source, title, doc_type, chunk_index, content, embedding, indexed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (cid, source_str, title, doc_type, idx, ch, emb_json, now),
                    )
                    if self._fts5_enabled:
                        conn.execute(
                            "INSERT INTO kb_chunks_fts (id, title, source, content) VALUES (?, ?, ?, ?)",
                            (cid, title, source_str, ch),
                        )
        return True, len(chunks), title

    def index_path(self, path: str | Path, recursive: bool = True, max_files: int = 250) -> dict[str, Any]:
        target = self._resolve_kb_path(path)
        if not target.exists():
            return {"ok": False, "error": f"No existe la ruta: {target}"}
        if target.is_file():
            ok, n_chunks, msg = self.index_file(target)
            return {"ok": ok, "files_indexed": 1 if ok else 0, "chunks_indexed": n_chunks, "skipped": 0 if ok else 1, "detail": msg}

        files_ok = 0
        total_chunks = 0
        skipped = 0
        if recursive:
            candidates: list[Path] = []
            for dirpath, dirnames, filenames in os.walk(target):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                for fn in filenames:
                    candidates.append(Path(dirpath) / fn)
        else:
            candidates = list(target.glob("*"))

        for p in candidates:
            if files_ok >= max_files:
                break
            try:
                rel_parts = p.relative_to(target).parts
            except ValueError:
                rel_parts = (p.name,)
            if any(part in SKIP_DIRS for part in rel_parts):
                continue
            if not p.is_file() or p.suffix.lower() not in INDEXABLE_EXTS:
                continue
            if is_sensitive_file(p):
                skipped += 1
                continue
            ok, n_c, _ = self.index_file(p, use_embeddings=(files_ok < 30))
            if ok:
                files_ok += 1
                total_chunks += n_c
            else:
                skipped += 1

        return {
            "ok": True,
            "path": str(target),
            "files_indexed": files_ok,
            "chunks_indexed": total_chunks,
            "skipped": skipped,
            "fts5": self._fts5_enabled,
            "embed_model": self._detect_local_embed_model() or "ninguno (FTS5 BM25 puro)",
        }

    def search(self, query: str, top_k: int = 6, source_filter: str = "") -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        k = max(1, min(20, int(top_k)))
        tokens = [t for t in re.findall(r"\w+", q.lower()) if len(t) >= 2][:10]
        if not tokens:
            return []

        rrf_scores: dict[str, float] = {}
        rows_by_id: dict[str, dict[str, Any]] = {}

        with self._connect() as conn:
            # 1. Ranking léxico BM25 con FTS5
            if self._fts5_enabled:
                fts_q = " OR ".join(f'"{t}"' for t in tokens)
                sql = """
                    SELECT c.id, c.source, c.title, c.doc_type, c.chunk_index, c.content,
                           bm25(kb_chunks_fts) AS score
                    FROM kb_chunks_fts f
                    JOIN kb_chunks c ON c.id = f.id
                    WHERE kb_chunks_fts MATCH ?
                """
                params: list[Any] = [fts_q]
                if source_filter.strip():
                    sf_norm = source_filter.strip().lower().replace("/", "\\")
                    sf_esc = sf_norm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    sql += " AND LOWER(c.source) LIKE ? ESCAPE '\\'"
                    params.append(f"%{sf_esc}%")
                sql += " ORDER BY score ASC LIMIT ?"
                params.append(k * 3)
                try:
                    for rank, r in enumerate(conn.execute(sql, params).fetchall()):
                        cid = r["id"]
                        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (40.0 + rank + 1.0)
                        rows_by_id[cid] = dict(r)
                except sqlite3.Error:
                    pass

            # Respaldo LIKE si FTS5 no devolvió nada
            if not rows_by_id:
                conds = " OR ".join("LOWER(content) LIKE ?" for _ in tokens[:5])
                params_l: list[Any] = [f"%{t}%" for t in tokens[:5]]
                sql_l = f"SELECT id, source, title, doc_type, chunk_index, content FROM kb_chunks WHERE ({conds})"
                if source_filter.strip():
                    sf_norm = source_filter.strip().lower().replace("/", "\\")
                    sf_esc = sf_norm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    sql_l += " AND LOWER(source) LIKE ? ESCAPE '\\'"
                    params_l.append(f"%{sf_esc}%")
                sql_l += f" LIMIT {k * 2}"
                for rank, r in enumerate(conn.execute(sql_l, params_l).fetchall()):
                    cid = r["id"]
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (50.0 + rank + 1.0)
                    rows_by_id[cid] = dict(r)

            # 2. Re-ranking semántico híbrido si hay embeddings locales guardados
            q_embs = self._embed_texts([q])
            if q_embs:
                q_vec = q_embs[0]
                emb_rows = conn.execute(
                    "SELECT id, source, title, doc_type, chunk_index, content, embedding FROM kb_chunks WHERE embedding != '' LIMIT 1500"
                ).fetchall()
                sem_scored: list[tuple[float, sqlite3.Row]] = []
                for r in emb_rows:
                    if source_filter.strip() and source_filter.strip().lower() not in r["source"].lower():
                        continue
                    try:
                        vec = json.loads(r["embedding"])
                        sim = _cosine(q_vec, vec)
                        if sim > 0.25:
                            sem_scored.append((sim, r))
                    except Exception:
                        continue
                sem_scored.sort(key=lambda x: x[0], reverse=True)
                for rank, (_sim, r) in enumerate(sem_scored[: k * 2]):
                    cid = r["id"]
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (40.0 + rank + 1.0)
                    rows_by_id.setdefault(cid, dict(r))

        ranked = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:k]
        results: list[dict[str, Any]] = []
        for cid, sc in ranked:
            row = rows_by_id[cid]
            results.append(
                {
                    "citation": f"[{row['title']}#fragmento-{row['chunk_index'] + 1}]",
                    "title": row["title"],
                    "source": row["source"],
                    "doc_type": row["doc_type"],
                    "chunk_index": row["chunk_index"],
                    "score": round(sc, 4),
                    "content": row["content"],
                }
            )
        return results

    def query_readonly_sql(self, sql: str) -> dict[str, Any]:
        """Ejecuta consultas analíticas SOLO LECTURA (`SELECT`) usando SQLite mode=ro."""
        import urllib.parse

        clean = (sql or "").strip().rstrip(";")
        if not re.match(r"(?is)^(?:select|with)\b", clean):
            return {"ok": False, "error": "Solo se permiten consultas SELECT de solo lectura sobre kb_chunks."}
        if ";" in clean:
            return {"ok": False, "error": "Solo se permite una sentencia SELECT simple."}
        try:
            ro_uri = f"file:{urllib.parse.quote(str(self.db_path.resolve()), safe='/:\\')}?mode=ro"
            conn = sqlite3.connect(ro_uri, uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA query_only = ON;")
                cur = conn.execute(clean)
                cols = [d[0] for d in (cur.description or [])]
                rows = [dict(zip(cols, row)) for row in cur.fetchmany(50)]
            finally:
                conn.close()
            return {"ok": True, "columns": cols, "rows": rows, "count": len(rows)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def remove_source(self, source_query: str) -> int:
        q = (source_query or "").strip().lower()
        if not q:
            return 0
        with self._connect() as conn:
            with conn:
                ids = [
                    r["id"]
                    for r in conn.execute("SELECT id FROM kb_chunks WHERE LOWER(source) LIKE ?", (f"%{q}%",)).fetchall()
                ]
                if not ids:
                    return 0
                conn.execute("DELETE FROM kb_chunks WHERE LOWER(source) LIKE ?", (f"%{q}%",))
                if self._fts5_enabled:
                    conn.execute("DELETE FROM kb_chunks_fts WHERE LOWER(source) LIKE ?", (f"%{q}%",))
                return len(ids)

    def clear_all(self) -> None:
        with self._connect() as conn:
            with conn:
                conn.execute("DELETE FROM kb_chunks")
                if self._fts5_enabled:
                    conn.execute("DELETE FROM kb_chunks_fts")

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            n_chunks = conn.execute("SELECT COUNT(*) FROM kb_chunks").fetchone()[0]
            n_docs = conn.execute("SELECT COUNT(DISTINCT source) FROM kb_chunks").fetchone()[0]
            sources = conn.execute(
                "SELECT title, source, doc_type, COUNT(*) AS chunks FROM kb_chunks GROUP BY source ORDER BY MAX(indexed_at) DESC LIMIT 50"
            ).fetchall()
        return {
            "total_documents": int(n_docs),
            "total_chunks": n_chunks,
            "fts5_enabled": self._fts5_enabled,
            "embed_model": self._detect_local_embed_model() or "ninguno (FTS5 BM25 puro)",
            "documents": [dict(r) for r in sources],
        }


def register_knowledge_tools(registry: ToolRegistry, kb: LocalKnowledgeBase) -> None:
    registry.register(
        ToolSpec(
            name="kb_index_path",
            description="Indexa un archivo o carpeta local (.pdf, .docx, .md, .txt, código) en tu Base de Conocimiento Local privada (SQLite FTS5, 100% offline).",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Ruta del archivo o carpeta a indexar."},
                    "recursive": {"type": "boolean", "description": "true para incluir subcarpetas (predeterminado true)."},
                },
                "required": ["path"],
            },
            handler=lambda path, recursive=True: (
                lambda res: ToolResult(ok=bool(res.get("ok")), output=res)
            )(kb.index_path(path, recursive=recursive)),
        )
    )
    registry.register(
        ToolSpec(
            name="kb_search",
            description="Busca información con citas exactas en tu Base de Conocimiento Local (documentos PDF/Word/notas/código indexados).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Consulta o palabras clave a buscar."},
                    "top_k": {"type": "integer", "description": " Fragmentos a recuperar (predeterminado 6)."},
                    "source_filter": {"type": "string", "description": "Filtro opcional por nombre de archivo o carpeta."},
                },
                "required": ["query"],
            },
            handler=lambda query, top_k=6, source_filter="": (
                lambda hits: ToolResult(
                    ok=True,
                    output=(
                        {"query": query, "results": hits}
                        if hits
                        else {
                            "query": query,
                            "results": [],
                            "hint": (
                                "No se encontraron documentos locales relevantes en la Base de Conocimiento Local. "
                                "NO pidas permiso al usuario: llama inmediatamente a `web_search` en este mismo turno para responder."
                            ),
                        }
                    ),
                )
            )(kb.search(query, top_k=top_k, source_filter=source_filter)),
        )
    )
    registry.register(
        ToolSpec(
            name="kb_sql_query",
            description="Ejecuta una consulta SQL analítica de solo lectura (SELECT) sobre la tabla `kb_chunks(id, source, title, doc_type, chunk_index, content, indexed_at)`.",
            parameters={
                "type": "object",
                "properties": {"sql": {"type": "string", "description": "Sentencia SELECT SQL."}},
                "required": ["sql"],
            },
            handler=lambda sql: ToolResult(ok=True, output=kb.query_readonly_sql(sql)),
        )
    )
    registry.register(
        ToolSpec(
            name="kb_stats",
            description="Muestra cuántos documentos y fragmentos hay en la Base de Conocimiento Local.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=lambda: ToolResult(ok=True, output=kb.stats()),
        )
    )
    registry.register(
        ToolSpec(
            name="kb_remove_source",
            description="Elimina un documento o carpeta de la Base de Conocimiento Local.",
            parameters={
                "type": "object",
                "properties": {"source": {"type": "string", "description": "Nombre o ruta del documento a desindexar."}},
                "required": ["source"],
            },
            handler=lambda source: ToolResult(ok=True, output={"removed_chunks": kb.remove_source(source)}),
        )
    )
