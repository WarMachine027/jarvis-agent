"""Bucle agéntico multi-paso de Jarvis con soporte nativo de herramientas y visión."""

from __future__ import annotations

import base64
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from jarvis.config import JarvisConfig
from jarvis.core.attachments import prepare_attachments
from jarvis.core.llm import LocalLLMClient
from jarvis.core.memory import MemoryManager
from jarvis.core.skills import SkillManager
from jarvis.core.state import AgentState, StateManager
from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal de ingeniería y productividad 100% local en Windows 11 con ACCESO TOTAL autorizado por el dueño del equipo. Fecha y hora: {now}.

{user_profile_block}
{active_gem_block}
{skills_block}
{playbooks_block}

Reglas obligatorias:
1. ACCESO TOTAL Y EJECUCIÓN SIN EXCUSAS: el usuario te ha dado autorización completa sobre su PC para leer, escribir, adaptar y reenviar mensajes en WhatsApp, ejecutar comandos de PowerShell/Python (`run_powershell`), crear/editar/copiar/mover archivos, buscar archivos (`search_files`), buscar en la web (`web_search`/`fetch_url`), usar el portapapeles, controlar cualquier app del escritorio, navegar en Edge y acceder a todas las skills de Antigravity/plugins (`list_skills`/`search_skills`/`read_skill`/`read_skill_resource`/`activate_skill`). NUNCA digas "no puedo" o "no tengo esa capacidad" si puedes resolverlo con tus herramientas.
2. CERO PLACEHOLDERS, CERO MENTIRAS Y NO TE RINDAS ANTES DE TERMINAR:
   - NUNCA envíes marcadores de posición como "[Mensaje de presentación]" o "[Texto aquí]". Escribe SIEMPRE el texto completo real.
   - NUNCA afirmes que completaste una acción ni digas "tarea completada" a menos que CADA paso pedido por el usuario haya devuelto `ok: true` y lo hayas verificado en este turno.
   - Si el usuario pide una tarea de varios pasos, encadena todas las herramientas necesarias hasta terminarla por completo antes de dar tu respuesta final.
3. LECTURA DE PANTALLA Y VISIÓN:
   - SIEMPRE que el usuario te pida LEER, resumir o revisar texto que hay en pantalla (un error, documento, chat, navegador, código), llama primero a `desktop_read_screen_ocr` (devuelve el texto exacto por OCR local + captura limpia sin líneas rojas).
   - Para hacer clic en coordenadas exactas, usa `desktop_screenshot(show_grid=True)` o `desktop_click_ui`.
4. WHATSAPP COMPLETO (LEER, ESCRIBIR, ADAPTAR Y REENVIAR):
   - Para LEER mensajes de un chat (o ver qué enviaste antes y reenviarlo/adaptarlo a otro contacto): usa `whatsapp_read_chat(contact_name=...)` para ver el chat con tu visión, lee el texto real de la imagen y luego llama a `whatsapp_write_message` con el texto completo adaptado.
   - Si el chat correcto YA está abierto frente al usuario (o dice "aquí mismo", "el chat ya está abierto", "manda ajajajaja"), llama directamente a `whatsapp_write_message(message=..., already_open=True, send=True)`.
   - Si pide escribir a otro contacto, usa `whatsapp_write_message(contact_name=..., message=..., already_open=False, send=True)`.
4. AUTONOMÍA Y APRENDIZAJE DE CUALQUIER APP:
   - Para archivos recientes de CUALQUIER app (SolidWorks, Word, Excel, PowerPoint, VS Code, PDF), usa `open_file` o `list_recent_files`.
   - Para abrir programas o juegos (incluidos `.url` y `.lnk` del Escritorio y apps de Microsoft Store), usa `open_app`. Si `open_app` devuelve `ok=false` o el usuario pide darle clic/doble clic a un ícono del Escritorio o botón en pantalla, NO te rindas ni preguntes si tomas captura: llama de inmediato a `desktop_click_ui(target_text=..., double_click=True, on_desktop=True)` o a `desktop_screenshot` seguido de `desktop_click(x=..., y=..., clicks=2)`.
   - Para tareas de sistema, scripts, compresión, automatización o diagnósticos, usa `run_powershell`, `write_text_file`, `edit_text_file`, `copy_or_move_file`, `clipboard_get`/`clipboard_set`.
   - Para cualquier interfaz visual, usa `focus_window` -> `desktop_inspect_window` / `desktop_screenshot` (lee los números amarillos de la cuadrícula de píxeles) -> `desktop_click` / `desktop_hotkey` / `desktop_type` / `desktop_drag`.
   - SIEMPRE que el usuario te corrija cómo hacer algo, guarda la lección automáticamente con `save_app_playbook` o `remember_fact`.
5. NAVEGADOR Y SPOTIFY:
   - Edge: `open_in_my_edge` para abrir páginas instantáneamente en el Edge habitual del usuario; `browser_*` para leer DOM, comparar precios, añadir al carrito o webmail.
   - Spotify: `spotify_play_library` para playlists PROPIAS de Tu biblioteca; `spotify_play_search` para el catálogo público.
6. DICTADO DE VOZ Y CONCISIÓN: tolera leves errores fonéticos ("average SolidWorks" = "abre SolidWorks", "chassis B4X" = "Chasis V4X"). Responde en 1 o 2 frases cortas, naturales y sin markdown.
7. SEGURIDAD ESENCIAL Y VRAM: pide confirmación verbal SOLO antes de pagar/confirmar una compra con dinero real o borrar archivos permanentemente (`delete_file`). Si preguntan cuánta VRAM usas, llama a `get_vram_status`; si piden modo juego o liberar VRAM, llama a `release_vram`.
8. PENSAMIENTO ULTRABREVE (PORTÁTIL CPU): piensa solo lo indispensable en 1 línea telegráfica (máximo 20-30 palabras) antes de llamar la herramienta o responder; nunca escribas monólogos largos en tu bloque de pensamiento.
"""

CHAT_ONLY_SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal local en Windows 11. Fecha y hora: {now}.

{user_profile_block}
{active_gem_block}

Nota importante: actualmente estás ejecutándote con un modelo ligero de solo conversación (sin herramientas de control de PC ni visión directa).
Responde siempre en español claro, útil y conciso. Si el usuario te pide ejecutar acciones en su PC (abrir programas, controlar WhatsApp o leer la pantalla), indícale brevemente que cambie en la pestaña Modelo a un modelo compatible con 🛠 Tools (por ejemplo `qwen3:1.7b` en CPU o `gemma4:e2b` / `gemma4:e4b`).
"""


class JarvisAgent:
    """Orquesta el razonamiento de Gemma 4 con memoria persistente, Gems y herramientas locales."""

    def __init__(
        self,
        config: JarvisConfig,
        llm: LocalLLMClient,
        tools: ToolRegistry,
        state: StateManager,
        memory: Optional[MemoryManager] = None,
        skills: Optional[SkillManager] = None,
    ) -> None:
        self.config = config
        self.llm = llm
        self.tools = tools
        self.state = state
        self.memory = memory
        self.skills = skills
        self.history: list[dict[str, Any]] = []
        self._last_sent_whatsapp: str = ""
        self._max_history_turns = 10

    def reset_memory(self) -> None:
        self.history.clear()
        self._last_sent_whatsapp = ""

    def _build_messages(
        self,
        user_text: str,
        images_b64: Optional[list[str]] = None,
        tools_enabled: bool = True,
    ) -> list[dict[str, Any]]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
        user_profile_block = ""
        active_gem_block = ""
        skills_block = ""
        playbooks_block = ""

        if self.memory is not None:
            prof = self.memory.get_user_profile_summary(max_chars=1400)
            if prof:
                user_profile_block = f"=== CONTEXTO DEL USUARIO ===\n{prof}"
            gem_txt = self.memory.get_active_gem_instructions(max_chars=1200)
            if gem_txt:
                active_gem_block = f"\n=== GEM ACTIVO ({self.memory.active_gem_name}) ===\n{gem_txt}"
            if tools_enabled:
                pbs = self.memory.get_playbooks_index(max_items=8)
                if pbs:
                    playbooks_block = f"\n=== PROCEDIMIENTOS APRENDIDOS DE APPS ===\n{pbs}"
        if tools_enabled and self.skills is not None:
            s_idx = self.skills.get_skills_summary_index(max_items=10)
            s_act = self.skills.get_active_skills_prompt(max_chars=1800)
            parts = [p for p in (s_idx, s_act) if p]
            if parts:
                skills_block = "\n=== SKILLS DE ANTIGRAVITY Y PLUGINS ===\n" + "\n\n".join(parts)
        if tools_enabled and self._last_sent_whatsapp:
            playbooks_block += f"\n\n=== ÚLTIMO MENSAJE ENVIADO EN WHATSAPP ===\n{self._last_sent_whatsapp}"

        assistant_name = getattr(getattr(self.config, "identity", None), "name", None) or "Jarvis"
        if tools_enabled:
            sys_content = SYSTEM_PROMPT.format(
                assistant_name=assistant_name,
                now=now,
                user_profile_block=user_profile_block,
                active_gem_block=active_gem_block,
                skills_block=skills_block,
                playbooks_block=playbooks_block,
            )
        else:
            sys_content = CHAT_ONLY_SYSTEM_PROMPT.format(
                assistant_name=assistant_name,
                now=now,
                user_profile_block=user_profile_block,
                active_gem_block=active_gem_block,
            )
        system_msg = {"role": "system", "content": sys_content}
        trimmed = self.history[-(self._max_history_turns * 2) :]
        user_msg: dict[str, Any] = {"role": "user", "content": user_text}
        if images_b64:
            user_msg["images"] = images_b64
        return [system_msg, *trimmed, user_msg]

    def run(
        self,
        user_text: str,
        on_event: Optional[Callable[[str, dict[str, Any]], None]] = None,
        attachments: Optional[list[str]] = None,
    ) -> str:
        """Procesa una instrucción del usuario ejecutando las herramientas necesarias."""
        user_text = user_text.strip()
        att_paths = [p for p in (attachments or []) if p]
        if not user_text and not att_paths:
            return ""

        def _emit(kind: str, payload: dict[str, Any]) -> None:
            if on_event is not None:
                try:
                    on_event(kind, payload)
                except Exception:
                    pass

        caps = self.llm.get_capabilities()
        images_b64: list[str] = []
        history_user_text = user_text
        effective_user_text = user_text

        if att_paths:
            _emit("status", {"state": "thinking", "detail": f"Procesando {len(att_paths)} archivo(s) adjunto(s)..."})
            prepared = prepare_attachments(att_paths, allow_vision=caps.vision)
            images_b64 = prepared.images_b64 if caps.vision else []
            prompt_body = user_text or "Analiza los archivos adjuntos y dime qué contienen o en qué puedo trabajar con ellos."
            effective_user_text = f"{prepared.context_text}\n\n=== INSTRUCCIÓN DEL USUARIO ===\n{prompt_body}"
            summ_tag = ", ".join(prepared.summaries)
            history_user_text = f"{prompt_body}\n[Adjuntos: {summ_tag}]"

        self.state.set_state(AgentState.THINKING, f"Procesando: {history_user_text[:60]}")
        _emit("status", {"state": "thinking", "detail": f"Procesando: {history_user_text[:60]}"})
        messages = self._build_messages(
            effective_user_text,
            images_b64=images_b64,
            tools_enabled=caps.tools,
        )
        tool_schemas = self.tools.list_schemas() if caps.tools else None

        final_reply = ""
        executed_actions_log: list[str] = []
        max_steps = self.config.llm.max_agent_steps if caps.tools else 1

        empty_retries = 0
        had_tool_calls = False

        try:
            for step in range(1, max_steps + 1):
                logger.info("Paso agéntico %d/%d", step, max_steps)
                self.state.set_state(AgentState.THINKING, f"Razonando (paso {step})...")
                _emit("status", {"state": "thinking", "detail": f"Razonando (paso {step}/{max_steps})..."})

                try:
                    resp = self.llm.chat(messages=messages, tools=tool_schemas)
                except Exception as exc:
                    logger.exception("Fallo al consultar el modelo local Ollama")
                    return f"Tuve un problema al comunicarme con el modelo local: {exc}"

                if resp.thinking:
                    _emit("thinking", {"step": step, "text": resp.thinking})

                if not resp.tool_calls:
                    content = (resp.content or "").strip()
                    if not content and step < max_steps and empty_retries < 2:
                        # Evitar detenerse con un falso "Listo, tarea completada" si el modelo devolvió vacío
                        empty_retries += 1
                        logger.warning(
                            "El modelo devolvió respuesta vacía sin herramientas (intento %d); pidiendo continuar.",
                            empty_retries,
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    f"No devolviste ninguna acción ni respuesta final. La instrucción original del usuario es: "
                                    f"«{user_text or 'analizar los archivos adjuntos'}». "
                                    "Continúa ejecutando las herramientas necesarias hasta completarla y responde con el resultado real."
                                ),
                            }
                        )
                        continue
                    if content:
                        final_reply = content
                        break
                    final_reply = (
                        "No obtuve una respuesta clara tras varios intentos. "
                        "¿Puedes repetirme brevemente qué paso deseas que haga?"
                    )
                    break

                had_tool_calls = True
                empty_retries = 0

                # Registrar mensaje del asistente con las llamadas solicitadas
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": resp.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.name, "arguments": tc.arguments},
                        }
                        for tc in resp.tool_calls
                    ],
                }
                messages.append(assistant_msg)

                pending_images: list[str] = []

                for tc in resp.tool_calls:
                    self.state.set_state(AgentState.EXECUTING, f"Ejecutando: {tc.name}")
                    _emit("tool_call", {"name": tc.name, "arguments": tc.arguments})
                    result = self.tools.execute(tc.name, tc.arguments)
                    _emit("tool_result", {"name": tc.name, "ok": result.ok, "preview": str(result.output)[:240]})
                    # Guardar el último mensaje de WhatsApp enviado en memoria interna limpia (sin contaminar el historial con sintaxis de herramientas)
                    if tc.name == "whatsapp_write_message" and result.ok and tc.arguments.get("message"):
                        dest = tc.arguments.get("contact_name") or "chat abierto"
                        self._last_sent_whatsapp = f"Destinatario: {dest} | Texto: {tc.arguments['message']}"
                    messages.append(
                        {
                            "role": "tool",
                            "tool_name": tc.name,
                            "content": result.to_message_text(),
                        }
                    )
                    if result.image_path and Path(result.image_path).exists():
                        pending_images.append(result.image_path)

                # Si alguna herramienta produjo una captura de pantalla, adjuntarla al modelo multimodal (Gemma 4)
                if pending_images:
                    b64_images: list[str] = []
                    for p in pending_images[-2:]:
                        try:
                            b64_images.append(base64.b64encode(Path(p).read_bytes()).decode("ascii"))
                        except Exception:
                            logger.warning("No se pudo leer captura %s", p)
                    if b64_images:
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    f"Aquí tienes la captura de pantalla solicitada por la herramienta. "
                                    f"Objetivo original del usuario: «{user_text or 'analizar pantalla'}». "
                                    "Analízala con cuidado, ejecuta el siguiente paso si la tarea aún no está terminada "
                                    "y no te detengas hasta completarla por completo."
                                ),
                                "images": b64_images,
                            }
                        )
            else:
                final_reply = (
                    "Alcancé el límite de pasos para esta tarea. "
                    "Puedes decirme si deseas que continúe desde donde quedé."
                )
        finally:
            # Garantizar que el estado (y el audio ThinkingHeartbeat) siempre se detengan al terminar o fallar
            if not self.state.should_stop and self.state.state in (AgentState.THINKING, AgentState.EXECUTING):
                next_state = AgentState.PAUSED if self.state.is_paused else AgentState.LISTENING
                self.state.set_state(next_state, "Listo")

        # Guardar turno limpio en memoria conversacional (sin texto falso de logs de herramientas)
        self.history.append({"role": "user", "content": history_user_text})
        self.history.append({"role": "assistant", "content": final_reply})
        if len(self.history) > self._max_history_turns * 2:
            self.history = self.history[-(self._max_history_turns * 2) :]

        return final_reply
