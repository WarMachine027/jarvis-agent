"""Memoria persistente local, aprendizaje autónomo de apps (playbooks) y sistema de Gems locales."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from jarvis.core.redact import contains_prompt_injection, sanitize_for_memory
from jarvis.tools.registry import ToolRegistry, ToolResult, ToolSpec

logger = logging.getLogger(__name__)


def _slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.strip().lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^\w]+", "_", t).strip("_")
    return t or "gem"


class MemoryManager:
    """Administra perfil de usuario, hechos aprendidos, playbooks de apps y Gems locales."""

    def __init__(self, memory_dir: Path) -> None:
        self.memory_dir = Path(memory_dir)
        self.gems_dir = self.memory_dir / "gems"
        self.profile_file = self.memory_dir / "user_profile.md"
        self.facts_file = self.memory_dir / "learned_facts.json"
        self.playbooks_file = self.memory_dir / "learned_playbooks.json"

        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.gems_dir.mkdir(parents=True, exist_ok=True)

        self.active_gem_name: Optional[str] = None

    # ---- Perfil y contexto del usuario ----

    def get_user_profile_summary(self, max_chars: int = 1600) -> str:
        if not self.profile_file.exists():
            return ""
        txt = self.profile_file.read_text(encoding="utf-8", errors="replace").strip()
        if len(txt) > max_chars:
            txt = txt[:max_chars] + "\n..."
        return txt

    # ---- Hechos recordados ----

    def _load_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _save_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def remember_fact(self, category: str, fact: str) -> ToolResult:
        raw_fact = (fact or "").strip()
        if contains_prompt_injection(raw_fact):
            return ToolResult(ok=False, output="Hecho rechazado por contener instrucciones de control sospechosas (anti-inyección).")
        clean_fact = sanitize_for_memory(raw_fact)
        if not clean_fact:
            return ToolResult(ok=False, output="El hecho está vacío tras sanitizar.")
        facts: list[dict[str, str]] = self._load_json(self.facts_file, [])
        entry = {
            "category": (category or "").strip() or "general",
            "fact": clean_fact,
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        # Evitar duplicados exactos (o actualizar si ya existe una versión previa con misma clave)
        if not any(f.get("fact", "").lower() == entry["fact"].lower() for f in facts):
            facts.append(entry)
            self._save_json(self.facts_file, facts[-200:])
        return ToolResult(ok=True, output=f"Recordado en memoria local ({entry['category']}): {entry['fact']}")

    # ---- Aprendizaje autónomo de aplicaciones (Playbooks) ----

    def save_app_playbook(self, app_name: str, task: str, steps: str) -> ToolResult:
        """Guarda un procedimiento aprendido sobre cómo usar una app para reutilizarlo en el futuro."""
        if contains_prompt_injection(steps or ""):
            return ToolResult(ok=False, output="Procedimiento rechazado por contener instrucciones de control sospechosas.")
        playbooks: list[dict[str, str]] = self._load_json(self.playbooks_file, [])
        key_app = sanitize_for_memory(app_name)
        key_task = sanitize_for_memory(task)
        clean_steps = sanitize_for_memory(steps)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")

        updated = False
        for pb in playbooks:
            if pb.get("app", "").lower() == key_app.lower() and pb.get("task", "").lower() == key_task.lower():
                pb["steps"] = clean_steps
                pb["updated_at"] = now
                updated = True
                break
        if not updated:
            playbooks.append(
                {
                    "app": key_app,
                    "task": key_task,
                    "steps": clean_steps,
                    "updated_at": now,
                }
            )
        self._save_json(self.playbooks_file, playbooks[-150:])
        return ToolResult(
            ok=True,
            output=f"Aprendizaje guardado para '{key_app}' ({key_task}). Lo recordaré la próxima vez.",
        )

    def get_playbooks_index(self, max_items: int = 12, query: str = "") -> str:
        playbooks: list[dict[str, str]] = self._load_json(self.playbooks_file, [])
        if not playbooks:
            return ""
        q_tokens = [t for t in re.split(r"\s+", (query or "").lower()) if len(t) >= 3]
        if q_tokens:
            def _score(pb: dict[str, str]) -> int:
                blob = f"{pb.get('app','')} {pb.get('task','')} {pb.get('steps','')}".lower()
                return sum(1 for t in q_tokens if t in blob)
            ranked = sorted(playbooks, key=_score, reverse=True)
            chosen = ranked[:max_items]
        else:
            chosen = playbooks[-max_items:]
        lines = [f"- {pb['app']} ({pb['task']}): {pb['steps'][:260]}" for pb in chosen]
        return "\n".join(lines)

    def get_relevant_facts_block(self, query: str = "", max_items: int = 8) -> str:
        facts: list[dict[str, str]] = self._load_json(self.facts_file, [])
        if not facts:
            return ""
        q_tokens = [t for t in re.split(r"\s+", (query or "").lower()) if len(t) >= 3]
        if q_tokens:
            matched = [
                f for f in facts
                if any(t in f"{f.get('category','')} {f.get('fact','')}".lower() for t in q_tokens)
            ]
        else:
            matched = facts[-max_items:]
        if not matched:
            return ""
        return "\n".join(f"- [{f.get('category','general')}] {f.get('fact','')}" for f in matched[-max_items:])

    def find_saved_spotify_url(self, query: str) -> Optional[str]:
        """Busca un enlace open.spotify.com guardado en hechos aprendidos o playbooks."""
        q_tokens = [t for t in re.split(r"\W+", (query or "").lower()) if len(t) >= 2 and t not in ("mi", "la", "el", "de", "en", "pon", "abre", "abrir", "lista", "reproduccion", "reproducción", "playlist", "spotify")]
        url_re = re.compile(r"https?://open\.spotify\.com/(playlist|track|album|artist)/[A-Za-z0-9]+", re.I)
        candidates: list[tuple[int, str]] = []
        for f in self._load_json(self.facts_file, []):
            txt = f"{f.get('category','')} {f.get('fact','')}"
            m = url_re.search(txt)
            if m:
                score = sum(1 for t in q_tokens if t in txt.lower())
                if score > 0 or not q_tokens:
                    candidates.append((score, m.group(0)))
        for pb in self._load_json(self.playbooks_file, []):
            txt = f"{pb.get('app','')} {pb.get('task','')} {pb.get('steps','')}"
            m = url_re.search(txt)
            if m:
                score = sum(1 for t in q_tokens if t in txt.lower())
                if score > 0 or not q_tokens:
                    candidates.append((score, m.group(0)))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def find_saved_url_for_query(self, query: str) -> Optional[str]:
        """Busca cualquier enlace web (http/https) guardado en hechos o playbooks que coincida con la consulta."""
        stop = {"mi", "la", "el", "los", "las", "de", "en", "un", "una", "por", "favor", "abre", "abrir", "pon", "ve", "ir", "a", "al", "pagina", "página", "link", "enlace", "sitio", "web"}
        q_tokens = [t for t in re.split(r"\W+", (query or "").lower()) if len(t) >= 3 and t not in stop]
        if not q_tokens:
            return None
        url_re = re.compile(r"https?://\S+", re.I)
        best: Optional[tuple[int, str]] = None
        for src in (self._load_json(self.facts_file, []), self._load_json(self.playbooks_file, [])):
            for entry in src:
                txt = " ".join(str(v) for v in entry.values())
                m = url_re.search(txt)
                if not m:
                    continue
                score = sum(1 for t in q_tokens if t in txt.lower())
                if score > 0 and (best is None or score > best[0]):
                    best = (score, m.group(0).rstrip(".,;)"))
        return best[1] if best else None

    def recall_memory(self, query: str = "") -> ToolResult:
        """Busca en el perfil del usuario, hechos aprendidos, playbooks de apps y Gems disponibles."""
        q = query.strip().lower()
        tokens = [t for t in re.split(r"\s+", q) if len(t) >= 2]

        def _matches(text: str) -> bool:
            if not tokens:
                return True
            low = text.lower()
            return any(t in low for t in tokens)

        facts = [f for f in self._load_json(self.facts_file, []) if _matches(f"{f.get('category')} {f.get('fact')}")]
        playbooks = [
            pb
            for pb in self._load_json(self.playbooks_file, [])
            if _matches(f"{pb.get('app')} {pb.get('task')} {pb.get('steps')}")
        ]
        profile_lines = []
        if self.profile_file.exists():
            for ln in self.profile_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.strip() and _matches(ln):
                    profile_lines.append(ln.strip())

        return ToolResult(
            ok=True,
            output={
                "profile_matches": profile_lines[:15],
                "facts": facts[-15:],
                "learned_playbooks": playbooks[-15:],
                "available_gems": self._list_gem_names(),
                "active_gem": self.active_gem_name,
            },
        )

    # ---- Sistema de Gems locales (equivalente offline a Gemini Gems) ----

    def _list_gem_names(self) -> list[dict[str, str]]:
        gems = []
        for p in sorted(self.gems_dir.glob("*.md")):
            first_line = ""
            try:
                for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
                    if ln.strip():
                        first_line = ln.lstrip("# ").strip()
                        break
            except Exception:
                pass
            gems.append({"id": p.stem, "title": first_line or p.stem})
        return gems

    def list_gems(self) -> ToolResult:
        return ToolResult(
            ok=True,
            output={"active_gem": self.active_gem_name, "gems": self._list_gem_names()},
        )

    def activate_gem(self, gem_name: str) -> ToolResult:
        q = _slug(gem_name)
        q_tokens = [t for t in q.split("_") if len(t) >= 2]
        scored: list[tuple[int, Path]] = []
        for p in sorted(self.gems_dir.glob("*.md")):
            stem = _slug(p.stem)
            first = ""
            try:
                first = _slug(p.read_text(encoding="utf-8", errors="replace").splitlines()[0])
            except Exception:
                pass
            if q == stem:
                scored.append((100, p))
            elif stem.startswith(q):
                scored.append((90, p))
            elif q in stem:
                scored.append((80, p))
            elif q in first:
                scored.append((65, p))
            elif q_tokens and all(t in f"{stem}_{first}" for t in q_tokens):
                scored.append((55, p))
        if not scored:
            avail = [g["title"] for g in self._list_gem_names()]
            return ToolResult(ok=False, output=f"No encontré el Gem '{gem_name}'. Disponibles: {', '.join(avail)}")
        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[0][1]
        self.active_gem_name = best.stem
        return ToolResult(ok=True, output=f"Gem '{best.stem}' activado. Ahora responderé con sus instrucciones especializadas.")

    def deactivate_gem(self) -> ToolResult:
        prev = self.active_gem_name
        self.active_gem_name = None
        return ToolResult(ok=True, output=f"Gem '{prev}' desactivado. Volví al modo general." if prev else "Ya estaba en modo general.")

    def create_or_update_gem(self, name: str, instructions: str) -> ToolResult:
        slug = _slug(name)
        path = self.gems_dir / f"{slug}.md"
        content = f"# {name.strip()}\n\n{instructions.strip()}\n"
        path.write_text(content, encoding="utf-8")
        return ToolResult(ok=True, output=f"Gem '{name}' guardado localmente en {path.name}.")

    def get_gem_content(self, gem_id: str) -> tuple[str, str]:
        """Devuelve (título, instrucciones) leyendo data/memory/gems/<gem_id>.md."""
        path = self.gems_dir / f"{gem_id}.md"
        if not path.exists():
            return gem_id, ""
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        lines = raw.splitlines()
        if lines and lines[0].lstrip().startswith("#"):
            title = lines[0].lstrip("# ").strip() or gem_id
            body = "\n".join(lines[1:]).strip()
            return title, body
        return gem_id, raw

    def delete_gem(self, gem_id: str) -> ToolResult:
        """Elimina un Gem local y lo desactiva si estaba en uso."""
        path = self.gems_dir / f"{gem_id}.md"
        if not path.exists():
            return ToolResult(ok=False, output=f"No existe el Gem '{gem_id}'.")
        try:
            path.unlink()
            if self.active_gem_name == gem_id:
                self.active_gem_name = None
            return ToolResult(ok=True, output=f"Gem '{gem_id}' eliminado correctamente.")
        except Exception as exc:
            return ToolResult(ok=False, output=f"No se pudo eliminar '{gem_id}': {exc}")

    def get_active_gem_instructions(self, max_chars: int = 1600) -> str:
        if not self.active_gem_name:
            return ""
        path = self.gems_dir / f"{self.active_gem_name}.md"
        if not path.exists():
            return ""
        txt = path.read_text(encoding="utf-8", errors="replace").strip()
        if len(txt) > max_chars:
            txt = txt[:max_chars] + "\n..."
        return txt


def register_memory_tools(registry: ToolRegistry, memory: MemoryManager) -> None:
    registry.register(
        ToolSpec(
            name="recall_memory",
            description="Consulta el perfil del usuario (proyectos de ingeniería, contexto previo), hechos guardados y playbooks aprendidos sobre cómo usar distintas apps.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Tema, proyecto o nombre de app a recordar (vacío = resumen general)."}
                },
                "required": [],
            },
            handler=memory.recall_memory,
        )
    )
    registry.register(
        ToolSpec(
            name="remember_fact",
            description="Guarda un dato importante del usuario, proyecto de ingeniería, carpeta o preferencia en la memoria permanente local.",
            parameters={
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "Categoría (ej. 'ingenieria', 'proyecto', 'preferencia', 'contacto')."},
                    "fact": {"type": "string", "description": "Dato concreto a recordar."},
                },
                "required": ["category", "fact"],
            },
            handler=memory.remember_fact,
        )
    )
    registry.register(
        ToolSpec(
            name="save_app_playbook",
            description="Guarda un procedimiento aprendido tras descubrir cómo realizar una tarea en cualquier app (ej. abrir recientes en Excel, Blender, Discord) para reutilizarlo en el futuro.",
            parameters={
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Nombre de la aplicación."},
                    "task": {"type": "string", "description": "Tarea aprendida (ej. 'abrir archivo reciente', 'exportar PDF')."},
                    "steps": {"type": "string", "description": "Pasos o atajos exactos que funcionaron."},
                },
                "required": ["app_name", "task", "steps"],
            },
            handler=memory.save_app_playbook,
        )
    )
    registry.register(
        ToolSpec(
            name="list_gems",
            description="Lista los Gems locales disponibles (perfiles especializados de ingeniería, IEEE/LaTeX, código, etc.) y cuál está activo.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=memory.list_gems,
        )
    )
    registry.register(
        ToolSpec(
            name="activate_gem",
            description="Activa un Gem local para adoptar sus instrucciones especializadas (ej. 'ingeniero_mecanico', 'redactor_ieee_latex', 'asistente_codigo_pc', 'tutor_javeriana' o cualquier Gem importado de Gemini).",
            parameters={
                "type": "object",
                "properties": {
                    "gem_name": {"type": "string", "description": "Nombre o palabra clave del Gem a activar."}
                },
                "required": ["gem_name"],
            },
            handler=memory.activate_gem,
        )
    )
    registry.register(
        ToolSpec(
            name="deactivate_gem",
            description="Desactiva el Gem actual y vuelve al modo Jarvis general.",
            parameters={"type": "object", "properties": {}, "required": []},
            handler=memory.deactivate_gem,
        )
    )
    registry.register(
        ToolSpec(
            name="create_or_update_gem",
            description="Crea o actualiza un Gem local con instrucciones personalizadas del usuario.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Nombre del Gem."},
                    "instructions": {"type": "string", "description": "Instrucciones de comportamiento y conocimiento del Gem."},
                },
                "required": ["name", "instructions"],
            },
            handler=memory.create_or_update_gem,
        )
    )
