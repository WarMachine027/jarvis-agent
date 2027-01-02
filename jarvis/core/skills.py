"""Gestor dinámico de Skills locales y de Antigravity para Jarvis."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from jarvis.config import JarvisConfig, SkillsConfig
from jarvis.core.redact import scan_skill_security
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


@dataclass
class SkillMeta:
    skill_id: str
    name: str
    description: str
    source: str
    skill_md_path: Path
    skill_dir: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "source": self.source,
            "path": str(self.skill_md_path),
        }


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Extrae metadatos YAML simples (name, description) del encabezado de un SKILL.md."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    fm_raw, body = parts[1], parts[2]
    meta: dict[str, str] = {}
    current_key: Optional[str] = None
    for line in fm_raw.splitlines():
        if re.match(r"^[a-zA-Z0-9_-]+\s*:", line):
            key, val = line.split(":", 1)
            key = key.strip().lower()
            val = val.strip().strip('"').strip("'")
            meta[key] = val
            current_key = key
        elif current_key and line.startswith((" ", "\t")):
            meta[current_key] = (meta[current_key] + " " + line.strip()).strip()
    return meta, body.strip()


def _source_label(path: Path) -> str:
    parts = [p.lower() for p in path.parts]
    if "plugins" in parts:
        idx = parts.index("plugins")
        if idx + 1 < len(path.parts):
            return f"plugin:{path.parts[idx + 1]}"
    if "builtin" in parts:
        return "antigravity:builtin"
    return "local"


class SkillManager:
    """Descubre, busca, lee y activa skills (SKILL.md) desde Antigravity y carpetas locales."""

    def __init__(self, config: SkillsConfig, app_config: Optional[JarvisConfig] = None) -> None:
        self.config = config
        self.app_config = app_config
        self._skills: dict[str, SkillMeta] = {}
        self.active_skills: list[str] = list(config.active_skills or [])
        if self.config.enabled:
            self.refresh()

    def _resolve_root(self, raw: str) -> Path:
        if self.app_config is not None:
            return self.app_config.resolve_path(raw)
        return Path(raw).expanduser().resolve()

    def refresh(self) -> int:
        """Vuelve a escanear todas las raíces configuradas en busca de archivos SKILL.md."""
        found: dict[str, SkillMeta] = {}
        if not self.config.enabled:
            self._skills = found
            return 0

        import hashlib

        seen_hashes: set[str] = set()
        seen_names: set[str] = set()
        skipped_dups = 0

        for raw_root in self.config.roots:
            root = self._resolve_root(raw_root)
            if not root.exists():
                continue
            candidates: list[Path] = []
            try:
                import os

                skip = {"node_modules", ".git", "__pycache__", ".venv", "venv", "target"}
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d.lower() not in skip]
                    if "SKILL.md" in filenames:
                        candidates.append(Path(dirpath) / "SKILL.md")
                # Priorizar rutas `skills/` canónicas antes que carpetas espejo (`skills-figquery/`, etc.)
                candidates.sort(key=lambda p: (1 if "figquery" in str(p).lower() else 0, str(p).lower()))
            except Exception as exc:
                logger.warning("No se pudo escanear la raíz de skills %s: %s", root, exc)
                continue

            for md_path in candidates:
                try:
                    raw_bytes = md_path.read_bytes()
                    raw = raw_bytes.decode("utf-8", errors="replace")
                except Exception:
                    continue
                content_hash = hashlib.sha256(raw_bytes.strip()).hexdigest()
                meta, body = _parse_frontmatter(raw)
                name = meta.get("name") or md_path.parent.name
                name_key = name.strip().lower()
                if content_hash in seen_hashes or name_key in seen_names:
                    skipped_dups += 1
                    continue
                seen_hashes.add(content_hash)
                seen_names.add(name_key)
                desc = meta.get("description") or ""
                if not desc:
                    for ln in body.splitlines():
                        s = ln.strip().lstrip("#").strip()
                        if s:
                            desc = s[:200]
                            break
                source = _source_label(md_path)
                skill_id = f"{source}:{name}".lower()
                found[skill_id] = SkillMeta(
                    skill_id=skill_id,
                    name=name,
                    description=desc,
                    source=source,
                    skill_md_path=md_path,
                    skill_dir=md_path.parent,
                )

        self._skills = found
        logger.info("Skills descubiertas: %d (duplicadas omitidas: %d)", len(self._skills), skipped_dups)
        return len(self._skills)

    def count(self) -> int:
        return len(self._skills)

    def all_skills(self) -> list[SkillMeta]:
        return sorted(self._skills.values(), key=lambda s: (s.source, s.name.lower()))

    def _find_skill(self, query: str) -> Optional[SkillMeta]:
        q = query.strip().lower()
        if not q:
            return None
        if q in self._skills:
            return self._skills[q]
        # Coincidencia exacta por nombre
        for s in self._skills.values():
            if s.name.lower() == q:
                return s
        # Coincidencia parcial por nombre o id
        for s in self._skills.values():
            if q in s.name.lower() or q in s.skill_id:
                return s
        # Coincidencia por descripción
        for s in self._skills.values():
            if q in s.description.lower():
                return s
        return None

    def list_skills(self, query: str = "", limit: int = 50) -> ToolResult:
        q = query.strip().lower()
        items = []
        for s in self.all_skills():
            if q and q not in s.name.lower() and q not in s.description.lower() and q not in s.source.lower():
                continue
            items.append(
                {
                    "id": s.skill_id,
                    "name": s.name,
                    "source": s.source,
                    "description": s.description[:200],
                    "active": s.skill_id in self.active_skills or s.name in self.active_skills,
                }
            )
            if len(items) >= max(1, min(int(limit), 200)):
                break
        return ToolResult(
            ok=True,
            output={
                "total_installed": len(self._skills),
                "active_skills": list(self.active_skills),
                "returned": len(items),
                "skills": items,
            },
        )

    def search_skills(self, query: str, limit: int = 15) -> ToolResult:
        tokens = [t for t in re.split(r"\s+", query.strip().lower()) if len(t) >= 2]
        if not tokens:
            return self.list_skills("", limit=limit)
        scored: list[tuple[int, SkillMeta]] = []
        for s in self._skills.values():
            hay_name = s.name.lower()
            hay_desc = s.description.lower()
            hay_src = s.source.lower()
            score = 0
            for t in tokens:
                if t == hay_name:
                    score += 10
                elif t in hay_name:
                    score += 6
                if t in hay_desc:
                    score += 3
                if t in hay_src:
                    score += 2
            if score > 0:
                scored.append((score, s))
        scored.sort(key=lambda x: (-x[0], x[1].name.lower()))
        results = [
            {
                "id": s.skill_id,
                "name": s.name,
                "source": s.source,
                "description": s.description[:220],
            }
            for _, s in scored[: max(1, min(int(limit), 50))]
        ]
        return ToolResult(ok=True, output={"query": query, "matches": results})

    def read_skill(self, skill_name: str, max_chars: int = 8000) -> ToolResult:
        s = self._find_skill(skill_name)
        if s is None:
            return ToolResult(ok=False, output=f"No encontré la skill '{skill_name}'. Usa list_skills o search_skills.")
        try:
            content = s.skill_md_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude leer {s.skill_md_path}: {exc}")
        scan = scan_skill_security(content, source_name=f"{s.name} ({s.source})")
        truncated = False
        if len(content) > max_chars:
            content = content[:max_chars] + "\n... [truncado]"
            truncated = True
        siblings = []
        try:
            for p in sorted(s.skill_dir.rglob("*")):
                if p.is_file() and p != s.skill_md_path:
                    siblings.append(str(p.relative_to(s.skill_dir)).replace("\\", "/"))
                    if len(siblings) >= 30:
                        break
        except Exception:
            pass
        out_payload: dict[str, Any] = {
            "id": s.skill_id,
            "name": s.name,
            "source": s.source,
            "skill_dir": str(s.skill_dir),
            "companion_files": siblings,
            "truncated": truncated,
            "security_safe": bool(scan.get("safe", True)),
            "content": content,
        }
        if scan.get("findings"):
            out_payload["security_warning"] = "; ".join(f["reason"] for f in scan["findings"][:3])
        return ToolResult(ok=True, output=out_payload)

    def read_skill_resource(self, skill_name: str, relative_path: str, max_chars: int = 8000) -> ToolResult:
        s = self._find_skill(skill_name)
        if s is None:
            return ToolResult(ok=False, output=f"No encontré la skill '{skill_name}'.")
        target = (s.skill_dir / relative_path).resolve()
        try:
            target.relative_to(s.skill_dir.resolve())
        except ValueError:
            return ToolResult(ok=False, output="Ruta fuera del directorio de la skill (bloqueado por seguridad).")
        if not target.exists() or not target.is_file():
            return ToolResult(ok=False, output=f"Archivo no encontrado en la skill: {relative_path}")
        try:
            content = target.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude leer {relative_path}: {exc}")
        if len(content) > max_chars:
            content = content[:max_chars] + "\n... [truncado]"
        return ToolResult(ok=True, output={"skill": s.name, "file": relative_path, "content": content})

    def scan_skill(self, skill_name: str) -> ToolResult:
        """Escanea localmente una skill antes de usarla para detectar inyección de prompts o comandos peligrosos."""
        s = self._find_skill(skill_name)
        if s is None:
            return ToolResult(ok=False, output=f"No encontré la skill '{skill_name}'.")
        try:
            raw = s.skill_md_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No pude leer '{s.name}': {exc}")
        report = scan_skill_security(raw, source_name=f"{s.name} ({s.source})")
        return ToolResult(ok=True, output=report)

    def activate_skill(self, skill_name: str) -> ToolResult:
        s = self._find_skill(skill_name)
        if s is None:
            return ToolResult(ok=False, output=f"No encontré la skill '{skill_name}'.")
        # Escaneo automático en dispositivo antes de activar skills de terceros / no integradas
        warn_note = ""
        try:
            raw = s.skill_md_path.read_text(encoding="utf-8", errors="replace")
            scan = scan_skill_security(raw, source_name=s.name)
            if not scan["safe"]:
                reasons = "; ".join(f["reason"] for f in scan["findings"])
                return ToolResult(
                    ok=False,
                    output=f"Activación bloqueada por escáner de seguridad local en '{s.name}': {reasons}",
                )
            if scan["findings"]:
                warn_note = f" [Aviso seguridad: {scan['findings'][0]['reason']}]"
        except Exception:
            pass
        if s.skill_id not in self.active_skills:
            self.active_skills.append(s.skill_id)
            self.config.active_skills = list(self.active_skills)
        return ToolResult(ok=True, output=f"Skill '{s.name}' activada ({s.source}).{warn_note}")

    def deactivate_skill(self, skill_name: str) -> ToolResult:
        q = skill_name.strip().lower()
        removed = []
        keep = []
        for sid in self.active_skills:
            meta = self._skills.get(sid)
            if sid.lower() == q or (meta and meta.name.lower() == q):
                removed.append(meta.name if meta else sid)
            else:
                keep.append(sid)
        self.active_skills = keep
        self.config.active_skills = list(self.active_skills)
        if not removed:
            return ToolResult(ok=False, output=f"La skill '{skill_name}' no estaba activa.")
        return ToolResult(ok=True, output=f"Skill desactivada: {', '.join(removed)}.")

    def get_active_skills_prompt(self, max_chars: int = 2600) -> str:
        if not self.active_skills:
            return ""
        chunks: list[str] = []
        used = 0
        for sid in self.active_skills:
            s = self._find_skill(sid)
            if s is None:
                continue
            try:
                raw = s.skill_md_path.read_text(encoding="utf-8", errors="replace")
                _, body = _parse_frontmatter(raw)
            except Exception:
                continue
            remaining = max_chars - used
            if remaining < 120:
                break
            budget = min(900, remaining)
            excerpt = body[:budget]
            if len(body) > budget:
                excerpt += "\n... (usa read_skill para ver completo)"
            chunk = f"--- SKILL ACTIVA: {s.name} ({s.source}) ---\n{excerpt}"
            chunks.append(chunk)
            used += len(chunk)
        return "\n\n".join(chunks)

    def get_skills_summary_index(self, max_items: int = 40) -> str:
        skills = self.all_skills()
        if not skills:
            return ""
        by_source: dict[str, int] = {}
        for s in skills:
            by_source[s.source] = by_source.get(s.source, 0) + 1
        summary = ", ".join(f"{k} ({v})" for k, v in sorted(by_source.items()))
        sample = ", ".join(s.name for s in skills[:max_items])
        return (
            f"Tienes acceso a {len(skills)} skills de Antigravity/plugins: {summary}. "
            f"Ejemplos: {sample}. "
            "Usa `search_skills` o `list_skills` para descubrirlas y `read_skill` / `read_skill_resource` para leer sus instrucciones antes de aplicarlas."
        )


def register_skill_tools(registry: ToolRegistry, manager: SkillManager) -> None:
    registry.register(
        ToolSpec(
            name="scan_skill",
            description="Audita localmente la seguridad de una skill (SKILL.md) para detectar prompt injection o comandos riesgosos.",
            parameters={
                "type": "object",
                "properties": {"skill_name": {"type": "string", "description": "Nombre o ID de la skill."}},
                "required": ["skill_name"],
            },
            handler=manager.scan_skill,
        )
    )
    registry.register(
        ToolSpec(
            name="list_skills",
            description="Lista las skills de Antigravity y plugins instalados en este equipo disponibles para Jarvis.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filtro opcional por nombre, fuente o descripción."},
                    "limit": {"type": "integer", "description": "Máximo de resultados (predeterminado 50)."},
                },
                "required": [],
            },
            handler=manager.list_skills,
        )
    )
    registry.register(
        ToolSpec(
            name="search_skills",
            description="Busca skills relevantes por palabra clave (ej. 'canva', 'figma', 'pdf', 'gmail', 'chembl', 'android').",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Palabras clave a buscar."},
                    "limit": {"type": "integer", "description": "Máximo de resultados (predeterminado 15)."},
                },
                "required": ["query"],
            },
            handler=manager.search_skills,
        )
    )
    registry.register(
        ToolSpec(
            name="read_skill",
            description="Lee el contenido completo (SKILL.md) y los archivos auxiliares de una skill para seguir sus instrucciones.",
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Nombre o ID de la skill."},
                    "max_chars": {"type": "integer", "description": "Límite de caracteres (predeterminado 8000)."},
                },
                "required": ["skill_name"],
            },
            handler=manager.read_skill,
        )
    )
    registry.register(
        ToolSpec(
            name="read_skill_resource",
            description="Lee un archivo auxiliar dentro de la carpeta de una skill (ej. referencias, scripts o plantillas).",
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Nombre o ID de la skill."},
                    "relative_path": {"type": "string", "description": "Ruta relativa dentro de la carpeta de la skill."},
                    "max_chars": {"type": "integer", "description": "Límite de caracteres (predeterminado 8000)."},
                },
                "required": ["skill_name", "relative_path"],
            },
            handler=manager.read_skill_resource,
        )
    )
    registry.register(
        ToolSpec(
            name="activate_skill",
            description="Activa una skill para inyectar sus instrucciones automáticamente en el prompt del sistema de Jarvis.",
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Nombre o ID de la skill a activar."},
                },
                "required": ["skill_name"],
            },
            handler=manager.activate_skill,
        )
    )
    registry.register(
        ToolSpec(
            name="deactivate_skill",
            description="Desactiva una skill previamente fijada en el prompt de Jarvis.",
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {"type": "string", "description": "Nombre o ID de la skill a desactivar."},
                },
                "required": ["skill_name"],
            },
            handler=manager.deactivate_skill,
        )
    )
