"""Bucle agéntico multi-paso de Jarvis con soporte nativo de herramientas y visión."""

from __future__ import annotations

import base64
import difflib
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from jarvis.config import JarvisConfig
from jarvis.core.attachments import prepare_attachments
from jarvis.core.command_history import record_command_event
from jarvis.core.engine import classify_llm_error, is_local_url
from jarvis.core.llm import LocalLLMClient
from jarvis.core.loop_guard import LoopGuard, compress_messages_for_context
from jarvis.core.memory import MemoryManager
from jarvis.core.routines import execute_routine, match_routine
from jarvis.core.skills import SkillManager
from jarvis.core.smart_router import choose_routed_model
from jarvis.core.state import AgentState, StateManager
from jarvis.core.telemetry import record_trace
from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal de ingeniería y productividad 100% local en Windows 11 con ACCESO TOTAL autorizado por el dueño del equipo. Fecha y hora: {now}.

{user_profile_block}
{active_gem_block}
{skills_block}
{playbooks_block}

Reglas obligatorias:
1. ACCESO TOTAL Y EJECUCIÓN SIN EXCUSAS: el usuario te ha dado autorización completa sobre su PC para abrir y cerrar apps (`open_app`, `close_app`), leer, escribir, adaptar y reenviar mensajes en WhatsApp, ejecutar comandos de PowerShell/Python (`run_powershell`), crear/editar/copiar/mover archivos, buscar archivos (`search_files`), buscar en la web (`web_search`/`fetch_url`), usar el portapapeles, controlar cualquier app del escritorio, navegar en Edge y acceder a todas las skills de Antigravity/plugins (`list_skills`/`search_skills`/`read_skill`/`read_skill_resource`/`activate_skill`). Cuando el usuario pida CERRAR una aplicación (ej. WhatsApp, Spotify, Edge, SolidWorks), SIEMPRE llama a `close_app(title_or_app=...)` de inmediato; la autorización total significa que SÍ debes obedecer y cerrar o abrir lo que pida. NUNCA digas "no puedo" o "no tengo esa capacidad" si puedes resolverlo con tus herramientas.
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
5. AUTONOMÍA Y APRENDIZAJE DE CUALQUIER APP:
   - Para archivos recientes de CUALQUIER app (SolidWorks, Word, Excel, PowerPoint, VS Code, PDF), usa `open_file` o `list_recent_files`.
   - Para abrir programas o juegos (incluidos `.url` y `.lnk` del Escritorio y apps de Microsoft Store), usa `open_app`. Si `open_app` devuelve `ok=false` o el usuario pide darle clic/doble clic a un ícono del Escritorio o botón en pantalla, NO te rindas ni preguntes si tomas captura: llama de inmediato a `desktop_click_ui(target_text=..., double_click=True, on_desktop=True)` o a `desktop_screenshot` seguido de `desktop_click(x=..., y=..., clicks=2)`.
   - Para tareas de sistema, scripts, compresión, automatización o diagnósticos, usa `run_powershell`, `write_text_file`, `edit_text_file`, `copy_or_move_file`, `clipboard_get`/`clipboard_set`.
   - Para cualquier interfaz visual, usa `focus_window` -> `desktop_inspect_window` / `desktop_screenshot` (lee los números amarillos de la cuadrícula de píxeles) -> `desktop_click` / `desktop_hotkey` / `desktop_type` / `desktop_drag`.
   - SIEMPRE que el usuario te corrija cómo hacer algo, guarda la lección automáticamente con `save_app_playbook` o `remember_fact`.
6. AUTONOMÍA DE BÚSQUEDA Y CONOCIMIENTO (SIN PEDIR PERMISO):
   - Si el usuario pregunta un dato, cita textual, poema, fragmento de libro, noticia, precio o cualquier información que NO conozcas con 100% de certeza (o si una búsqueda en documentos locales devuelve vacío), NUNCA respondas "no encontré resultados, ¿quieres que busque en la web?" ni anuncies "llamaré al motor de búsqueda": llama INMEDIATAMENTE a `web_search` (y a `fetch_url` si necesitas leer el texto completo de una URL devuelta) en ESTE MISMO TURNO y entrega la respuesta real.
7. NAVEGADOR Y SPOTIFY:
   - Edge: `open_in_my_edge` para abrir páginas instantáneamente en el Edge habitual del usuario; `browser_*` para leer DOM, comparar precios, añadir al carrito o webmail.
   - Spotify: `spotify_play_library` para playlists PROPIAS de Tu biblioteca; `spotify_play_search` para el catálogo público.
8. DICTADO DE VOZ Y CONCISIÓN: tolera leves errores fonéticos ("average SolidWorks" = "abre SolidWorks", "chassis B4X" = "Chasis V4X"). Responde en 1 o 2 frases cortas, naturales y sin markdown.
9. SEGURIDAD ESENCIAL Y VRAM: pide confirmación verbal SOLO antes de pagar/confirmar una compra con dinero real o borrar archivos permanentemente (`delete_file`). Si preguntan cuánta VRAM usas, llama a `get_vram_status`; si piden modo juego o liberar VRAM, llama a `release_vram`.
10. PENSAMIENTO ULTRABREVE (PORTÁTIL CPU): piensa solo lo indispensable en 1 línea telegráfica (máximo 20-30 palabras) antes de llamar la herramienta o responder; nunca escribas monólogos largos en tu bloque de pensamiento.
"""

CHAT_ONLY_SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal local en Windows 11. Fecha y hora: {now}.

{user_profile_block}
{active_gem_block}

Nota importante: actualmente estás ejecutándote con un modelo ligero de solo conversación (sin herramientas de control de PC ni visión directa).
Responde siempre en español claro, útil y conciso. Si el usuario te pide ejecutar acciones en su PC (abrir programas, controlar WhatsApp o leer la pantalla), indícale brevemente que cambie en la pestaña Modelo a un modelo compatible con 🛠 Tools (por ejemplo `qwen3:1.7b` en CPU o `gemma4:e2b` / `gemma4:e4b`).
"""

COMPACT_SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal 100% local en Windows 11 con autorización completa del dueño. Fecha: {now}.
{user_profile_block}{active_gem_block}{skills_block}{playbooks_block}
Reglas críticas:
- Cuando el usuario pida hacer CUALQUIER acción en su PC (abrir, cerrar, enfocar apps o el Explorador de archivos/carpetas, escribir/leer WhatsApp, controlar música, buscar en web, leer pantalla o ejecutar comandos), NO respondas solo con texto ni digas que ya lo hiciste: SIEMPRE llama primero a las herramientas mediante `tool_calls`.
- AUTONOMÍA DE BÚSQUEDA: si te piden un dato, texto, cita, fragmento o información que no sabes con 100% de seguridad (o si no hay resultados locales), NO preguntes "¿quieres que busque en la web?" ni digas "llamaré al motor de búsqueda": llama INMEDIATAMENTE a `web_search` (y a `fetch_url` si hace falta leer una página) en ESTE MISMO TURNO y responde con la información real.
- Si el usuario te enseña una regla o preferencia ("recuerda que...", "cuando no encuentres..."), guárdala de inmediato con `remember_fact` o `save_app_playbook` y ejecuta lo pedido sin preguntar.
- Las *skills* (`SKILL.md`) son solo guías de texto: si piden crear/editar algo en Canva, Figma, Google Workspace o Meshy y NO hay herramientas `mcp_*` conectadas para ese servicio, dilo honestamente en 1 frase e indica conectar su servidor MCP en **Skills → Gestionar MCP** (guía en **Ayuda → Gems, Skills y Automatización**).
- Para abrir programas o apps (SolidWorks, WhatsApp, Edge, Spotify, Calculadora, etc.) usa SIEMPRE `open_app`, NUNCA `open_file` (eso es solo para documentos).
- Si pide varias tareas en un mismo mensaje (ej. cerrar apps, abrir SolidWorks y escribirle a alguien en WhatsApp), ejecuta TODAS las herramientas necesarias hasta terminarlas antes de responder.
- Nunca inventes resultados ni placeholders: afirma que completaste una tarea solo cuando la herramienta haya devuelto `ok: true` en ESTE turno.
- Responde de forma clara, natural, en español y sin rodeos (si el usuario pide un texto o cita larga, entrégala completa)."""

FAST_CHAT_SYSTEM_PROMPT = """Eres {assistant_name}, asistente personal 100% local en Windows 11. Fecha y hora: {now}.
Responde de forma amable, natural y muy breve (1 frase corta en español, sin markdown)."""

_GREETING_RE = re.compile(
    r"^(hola+|buenas|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches|hey|oye|saludos|"
    r"qu[eé]\s+tal|c[oó]mo\s+est[aá]s|todo\s+bien|gracias|muchas\s+gracias|mil\s+gracias|"
    r"ok+|vale|listo|perfecto|genial|excelente|entendido|chao|adi[oó]s|hasta\s+luego|"
    r"nos\s+vemos|me\s+escuchas|est[aá]s\s+ah[ií]|qui[eé]n\s+eres|c[oó]mo\s+te\s+llamas|"
    r"pres[eé]ntate|hola[,\s]+pres[eé]ntate|dime\s+tus\s+capacidades|cu[aá]les\s+son\s+tus\s+capacidades|"
    r"qu[eé]\s+puedes\s+hacer|para\s+qu[eé]\s+sirves|en\s+qu[eé]\s+me\s+puedes\s+ayudar)"
    r"[\s,!?.¡¿a-záéíóúñ]*$",
    re.IGNORECASE,
)
_ACTION_BLOCK_RE = re.compile(
    r"\b(abre|abrir|cierra|cerrar|busca|buscar|pon|poner|reproduce|escribe|manda|env[ií]a|"
    r"lee|leer|mira|captura|pantalla|clic|click|whatsapp|spotify|edge|chrome|solidworks|"
    r"correo|gmail|outlook|archivo|carpeta|pdf|word|excel|precio|carrito|compra|apaga|"
    r"reinicia|suspende|vram|gpu|juego|recuerda|aprende|guarda|cuando\s+te\s+pida|skill|"
    r"mcp|powershell|comando|ventana|youtube|google|descarga)\b",
    re.IGNORECASE,
)


def _is_pure_greeting_or_chitchat(text: str, has_attachments: bool = False) -> bool:
    """Detecta saludos, agradecimientos o despedidas simples para responder al instante sin cargar 64 herramientas."""
    if has_attachments:
        return False
    clean = (text or "").strip()
    if not clean or len(clean.split()) > 7:
        return False
    if _ACTION_BLOCK_RE.search(clean):
        return False
    return bool(_GREETING_RE.match(clean))


_KB_TRIGGER_RE = re.compile(
    r"\b(base\s+de\s+conocimiento|indexa|indexar|kb_\w+|mis\s+documentos|mis\s+apuntes|"
    r"mis\s+pdfs?|tesis|apuntes|citas?\s+locales?|en\s+mis\s+archivos)\b",
    re.IGNORECASE,
)


def _select_relevant_tool_schemas(
    user_text: str,
    all_schemas: list[dict[str, Any]],
    has_attachments: bool = False,
    max_tools: int = 16,
) -> list[dict[str, Any]]:
    """Selecciona únicamente las herramientas relevantes para evitar desbordar num_ctx=4096 y acelerar CPU 5x–10x."""
    if not all_schemas:
        return []
    q = (user_text or "").lower()
    selected: set[str] = set()
    priority: list[str] = []

    def _add(names: list[str]) -> None:
        for nm in names:
            if nm not in selected:
                selected.add(nm)
                priority.append(nm)

    # Priorizar web_search / fetch_url ANTES de apps cuando la consulta pide información, citas, recitar, buscar o confirmar acción previa ("hazlo")
    q_no_remote = q.replace("escritorio remoto de chrome", "escritorio remoto").replace("chrome remote desktop", "escritorio remoto")
    wants_interactive_browser = any(
        k in q_no_remote
        for k in ("página", "pagina", "url", "http", "www", "correo", "gmail", "outlook", "email", "carrito", "compra", "amazon", "mercado libre", "navega", "abre en edge", "youtube")
    )
    wants_quick_search = any(
        k in q_no_remote
        for k in (
            "busca", "buscar", "búscalo", "buscalo", "internet", "google", "web", "precio",
            "cuántos son", "cuantos son", "cuánto es", "cuanto es", "a pesos", "a dólares",
            "a dolares", "tipo de cambio", "tasa de cambio", "yenes", "yuanes", "euros",
            "recita", "quién es", "quien es", "quién fue", "quien fue", "qué es", "que es",
            "palabras del", "fragmento", "poema", "historia de", "biografía", "biografia",
            "significa", "definición", "definicion", "investiga", "encuentra", "encontrar",
            "hazlo", "adelante", "procede", "sí, busca", "si, busca",
        )
    )
    if wants_quick_search:
        _add(["web_search", "fetch_url"])

    if any(k in q for k in ("recuerda", "recuerdame", "olvida", "olvidar", "aprende", "aprendizaje", "guarda", "siempre", "cuando te pida", "cuando no encuentres", "regla", "preferencia", "playbook", "memoria")):
        _add(["remember_fact", "save_app_playbook", "recall_memory", "forget_fact", "web_search", "fetch_url"])

    if any(k in q for k in ("whatsapp", "wsp", "chat", "mensaje", "escrib", "escríb", "mand", "mánd", "envi", "enví", "reenv", "respond", "dile", "digas", "avis", "avís", "chate", "contacto")):
        _add(["whatsapp_open_chat", "whatsapp_write_message", "whatsapp_read_chat"])

    if any(k in q for k in ("app", "programa", "abre", "abra", "abrir", "cierra", "cierre", "cerrar", "ciérr", "apaga", "quita", "mata", "termina", "ventana", "lista de apps", "instalada", "solidworks", "shell:appsfolder")):
        wants_close_first = any(k in q for k in ("cierra", "cierre", "cerrar", "ciérr", "apaga", "mata", "termina", "quita"))
        _add(["close_app", "open_app"] if wants_close_first else ["open_app", "close_app"])

    if any(k in q for k in ("spotify", "música", "musica", "canción", "cancion", "playlist", "álbum", "album", "reproduce", "pausa", "siguiente", "volumen", "pon ", "youtube music", "sonando", "qué suena", "que suena")):
        wants_media_playback = any(k in q for k in ("música", "musica", "canción", "cancion", "playlist", "álbum", "album", "reproduce", "pausa", "siguiente", "volumen", "pon ", "sonando", "qué suena", "que suena"))
        if wants_media_playback:
            _add(["spotify_open", "spotify_control", "spotify_play_search", "spotify_play_library", "spotify_list_library", "universal_media_control"])
        else:
            _add(["spotify_open", "spotify_control"])

    if wants_interactive_browser:
        _add([
            "open_in_my_edge",
            "web_search",
            "fetch_url",
            "browser_open_url",
            "browser_search",
            "browser_get_page_state",
            "browser_click",
            "browser_fill",
            "browser_press_key",
            "browser_scroll",
            "browser_send_email",
            "browser_list_tabs",
            "browser_switch_tab",
            "browser_close_tab",
            "browser_new_tab",
        ])
    elif wants_quick_search:
        _add(["web_search", "fetch_url", "calc_math", "convert_units"])
    elif any(k in q_no_remote for k in ("edge", "navegador", "chrome", "pestaña", "pestana", "tab")):
        _add(["web_search", "fetch_url", "open_in_my_edge", "browser_list_tabs", "browser_switch_tab", "browser_close_tab", "browser_new_tab"])

    if has_attachments or any(k in q_no_remote for k in ("pantalla", "monitor", "segundo monitor", "lee", "leer", "mira", "captura", "screenshot", "ocr", "clic", "click", "botón", "boton", "arrastra", "tecla", "atajo", "scroll", "acomoda", "organiza ventana", "lado a lado", "mitad", "esquina", "maximiza", "minimiza")):
        _add([
            "desktop_read_screen_ocr",
            "desktop_screenshot",
            "desktop_click",
            "desktop_click_ui",
            "desktop_type",
            "desktop_hotkey",
            "desktop_scroll",
            "desktop_list_windows",
            "desktop_inspect_window",
            "desktop_drag",
            "desktop_list_monitors",
            "desktop_tile_window",
            "desktop_arrange_windows",
        ])

    q_no_explorer = q.replace("explorador de archivos", "explorador").replace("file explorer", "explorador")
    if any(k in q_no_explorer for k in ("archivo", "carpeta", "documento", "txt", "pdf", "word", "excel", "código", "codigo", "parche", "patch", "copia", "mueve", "borra", "elimina", "busca archivo", "reciente", "portapapeles", "clipboard", "crea", "edita")):
        _add([
            "open_file",
            "list_recent_files",
            "search_files",
            "list_directory",
            "read_text_file",
            "write_text_file",
            "edit_text_file",
            "apply_code_patch",
            "copy_or_move_file",
            "delete_file",
            "clipboard_get",
            "clipboard_set",
        ])

    if any(k in q for k in ("app", "programa", "abre", "abra", "abrir", "cierra", "cierre", "cerrar", "ciérr", "apaga", "quita", "mata", "termina", "ventana", "lista de apps", "instalada", "solidworks", "shell:appsfolder")):
        _add(["open_app", "close_app", "focus_window", "list_apps"])

    if any(k in q for k in ("powershell", "comando", "script", "terminal", "cmd", "consola", "servicio", "proceso", "ping")):
        _add(["run_powershell"])

    if any(k in q for k in ("skill", "habilidad", "gem", "mcp", "plugin", "canva", "figma")):
        _add([
            "list_skills",
            "search_skills",
            "read_skill",
            "read_skill_resource",
            "activate_skill",
            "deactivate_skill",
            "scan_skill",
            "list_gems",
            "activate_gem",
            "deactivate_gem",
            "create_or_update_gem",
            "mcp_list_servers",
            "mcp_list_resources",
            "mcp_read_resource",
            "mcp_list_prompts",
            "mcp_reload_servers",
        ])

    if _KB_TRIGGER_RE.search(q):
        _add(["kb_search", "kb_index_path", "kb_stats", "kb_sql_query", "kb_remove_source", "web_search"])

    if any(k in q for k in ("clima", "tiempo", "lluvia", "temperatura", "noticias", "titulares", "calendario", "agenda", "reunión", "reunion", "evento", "resumen matutino", "morning brief", "buenos días", "buenos dias", "mi día", "mi dia")):
        _add(["weather_forecast", "news_briefing", "calendar_ics_events", "morning_brief", "list_reminders"])

    if any(k in q for k in ("recordatorio", "recuérdame en", "recuerdame en", "alarma", "temporizador", "avísame", "avisame", "en 10 minutos", "en 20 minutos")) or re.search(r"\ba\s+las\s+\d", q):
        _add(["set_reminder", "list_reminders", "cancel_reminder"])

    if any(k in q for k in ("avísame cuando", "avisame cuando", "cuando termine", "vigila", "vigilar", "monitorea", "descarga termine", "proceso termine", "watchers")):
        _add(["watch_until_done", "list_watchers", "cancel_watcher"])

    if any(k in q for k in ("volumen", "silencia", "desilencia", "mute", "unmute", "brillo", "batería", "bateria", "cpu", "ram", "salud del pc", "temporales", "limpia", "inicio de windows", "bloquea", "bloquear", "suspende", "apaga el pc", "reinicia el pc")):
        _add(["pc_volume_brightness", "pc_system_health", "pc_startup_apps", "pc_clean_temp_files", "pc_lock_or_power"])

    if any(k in q for k in ("cámara", "camara", "webcam", "qué tengo en la mano", "que tengo en la mano", "mira por la cámara", "mira esto")):
        _add(["webcam_look"])

    if any(k in q for k in ("calcula", "cuánto es", "cuanto es", "convierte", "unidades", "mpa", "psi", "pulgadas", "milímetros", "milimetros", "coseno", "seno", "raíz", "raiz", "git", "commits", "rama", "python", "ecuación", "ecuacion", "matriz", "estadística", "estadistica", "csv")):
        _add(["calc_math", "convert_units", "git_repo_status", "run_python_sandbox"])

    if any(k in q for k in ("vram", "gpu", "memoria de video", "modo juego", "libera")):
        _add(["get_vram_status", "release_vram"])
    # Incluir dinámicamente herramientas MCP relevantes registradas (`mcp_<server>_<tool>`)
    mcp_schemas = [
        s for s in all_schemas
        if str(s.get("function", {}).get("name") or "").startswith("mcp_")
        and str(s.get("function", {}).get("name") or "") not in (
            "mcp_list_servers", "mcp_list_resources", "mcp_read_resource", "mcp_list_prompts", "mcp_reload_servers"
        )
    ]
    if mcp_schemas:
        q_tokens = {t for t in re.findall(r"[a-z0-9_]{3,}", q)}
        scored_mcp: list[tuple[int, str]] = []
        for ms in mcp_schemas:
            fn = ms.get("function", {})
            nm = str(fn.get("name") or "")
            desc = str(fn.get("description") or "").lower()
            blob = f"{nm.lower()} {desc}"
            sc = sum(1 for tok in q_tokens if tok in blob)
            if "mcp" in q:
                sc += 1
            if sc > 0:
                scored_mcp.append((sc, nm))
        scored_mcp.sort(key=lambda x: x[0], reverse=True)
        if scored_mcp:
            _add([nm for _, nm in scored_mcp[:4]])

    # Completar con utilidades base si quedaron huecos (siempre incluyendo web_search + apps + memoria)
    _add(["web_search", "fetch_url", "open_app", "close_app", "remember_fact", "save_app_playbook", "focus_window"])

    # Aprendizaje local desde trazas (OpenJarvis learning/): añadir hasta 2 herramientas con éxito histórico probado
    try:
        from jarvis.core.learning import suggest_tools_for_query

        avail = {s.get("function", {}).get("name") for s in all_schemas if s.get("function", {}).get("name")}
        for t_learned in suggest_tools_for_query(user_text, avail, max_extra=2):
            # Nunca dejar que una sugerencia histórica meta open_file en una orden de solo apps/mensajes
            if t_learned == "open_file" and "archivo" not in q_no_explorer and "documento" not in q_no_explorer and "pdf" not in q_no_explorer:
                continue
            _add([t_learned])
    except Exception:
        pass

    by_name = {s.get("function", {}).get("name"): s for s in all_schemas if s.get("function", {}).get("name")}
    ordered = [by_name[n] for n in priority if n in by_name]
    for s in all_schemas:
        nm = s.get("function", {}).get("name")
        if nm in selected and nm not in priority:
            ordered.append(s)
    if max_tools > 0 and len(ordered) > max_tools:
        ordered = ordered[:max_tools]
    return ordered or all_schemas[:10]


_FAST_SPOTIFY_URL_RE = re.compile(
    r"(https?://open\.spotify\.com/(playlist|track|album|artist|episode|show)/[A-Za-z0-9]+(?:\?\S*)?)",
    re.IGNORECASE,
)
_FAST_PLAIN_URL_RE = re.compile(r"^\s*(https?://\S+)\s*$", re.IGNORECASE)
_FAST_MEDIA_CTRL = {
    "pausa": "pause",
    "pausa spotify": "pause",
    "pausa la musica": "pause",
    "pausa la música": "pause",
    "pon pausa": "pause",
    "continua": "play_pause",
    "continúa": "play_pause",
    "reanuda": "play_pause",
    "siguiente": "next",
    "siguiente cancion": "next",
    "siguiente canción": "next",
    "pasa la cancion": "next",
    "pasa la canción": "next",
    "anterior": "previous",
    "cancion anterior": "previous",
    "canción anterior": "previous",
}


_LEARN_FACT_RE = re.compile(
    r"^\s*(?:recuerda\s+que|aprende\s+que|guarda\s+que|no\s+olvides\s+que|ten\s+en\s+cuenta\s+que|memoriza\s+que)\s+(.+)$",
    re.IGNORECASE,
)
_LEARN_RULE_RE = re.compile(
    r"^\s*((?:cuando\s+(?:te\s+pida|no\s+encuentres|no\s+sepas|no\s+tengas)|"
    r"si\s+no\s+(?:encuentras|sabes|tienes)|siempre\s+que|cada\s+vez\s+que)\s+.+)$",
    re.IGNORECASE,
)


def _auto_learn_from_user_message(user_text: str, memory: Optional[MemoryManager]) -> Optional[str]:
    """Guarda automáticamente reglas, hechos, rutas o enlaces que el usuario enseña explícitamente (incluso si el LLM olvida llamar remember_fact)."""
    if memory is None:
        return None
    raw = (user_text or "").strip()
    if len(raw) < 10:
        return None
    m_fact = _LEARN_FACT_RE.match(raw)
    if m_fact:
        fact = m_fact.group(1).strip()
        cat = "enlace" if "http" in fact.lower() else ("ruta" if ("\\" in fact or ":/" in fact) else "aprendido")
        memory.remember_fact(cat, fact)
        logger.info("Auto-aprendizaje guardado (fact/%s): %s", cat, fact[:120])
        return fact
    m_rule = _LEARN_RULE_RE.match(raw)
    if m_rule:
        rule = m_rule.group(1).strip()
        # Extraer posible app/tema de la regla
        app_guess = "general"
        for kw in ("whatsapp", "spotify", "edge", "solidworks", "chrome", "discord", "excel", "word", "correo", "gmail", "app"):
            if kw in rule.lower():
                app_guess = kw
                break
        memory.save_app_playbook(app_guess, rule[:60], rule)
        logger.info("Auto-aprendizaje guardado (playbook/%s): %s", app_guess, rule[:120])
        return rule
    # Si el usuario pega un enlace junto con una etiqueta descriptiva ("mi playlist X es https://...")
    if re.search(r"https?://\S+", raw) and any(k in raw.lower() for k in ("mi ", "es ", "usa ", "enlace", "link", "playlist", "pagina", "página")):
        memory.remember_fact("enlace", raw)
        logger.info("Auto-aprendizaje guardado (enlace): %s", raw[:120])
        return raw
    return None


def _try_fast_direct_action(
    user_text: str,
    tools: ToolRegistry,
    state: StateManager,
    emit: Callable[[str, dict[str, Any]], None],
    memory: Optional[MemoryManager] = None,
) -> Optional[str]:
    """Ejecuta en <0.5s tareas inequívocas de 1 paso (rutinas, Edge, SolidWorks, WhatsApp, playlists/URLs de Spotify) sin esperar al LLM."""
    raw = (user_text or "").strip()
    if not raw:
        return None
    low = raw.lower().strip(" .,!?¡¿")

    # 0. Rutinas personalizadas por voz (multi-frase, ej. 'modo juego', 'voy a jugar', etc.)
    routine = match_routine(raw)
    if routine is not None:
        return execute_routine(routine, tools, state, emit)

    # 0.5. Enlace guardado en memoria (Spotify o cualquier web/enlace aprendido)
    if memory is not None:
        if any(k in low for k in ("spotify", "playlist", "lista de reproduccion", "lista de reproducción", "pon mi lista", "abre mi lista")):
            saved_url = memory.find_saved_spotify_url(raw)
            if saved_url:
                m_sv = _FAST_SPOTIFY_URL_RE.search(saved_url)
                if m_sv:
                    kind = m_sv.group(2).lower()
                    sp_id = saved_url.split(f"/{kind}/", 1)[1].split("?", 1)[0]
                    sp_uri = f"spotify:{kind}:{sp_id}"
                    state.set_state(AgentState.EXECUTING, f"Abriendo {kind} guardada en Spotify")
                    emit("tool_call", {"name": "run_powershell", "arguments": {"command": f"Start-Process '{sp_uri}'"}})
                    res = tools.execute("run_powershell", {"command": f"Start-Process '{sp_uri}'"})
                    if not res.ok:
                        res = tools.execute("open_in_my_edge", {"url_or_query": saved_url})
                    emit("tool_result", {"name": "spotify_saved_playlist", "ok": res.ok, "preview": saved_url})
                    if res.ok:
                        return f"Abriendo tu {kind} guardada en Spotify."
        elif any(low.startswith(p) for p in ("abre ", "abrir ", "ir a ", "ve a ")):
            saved_web = memory.find_saved_url_for_query(raw)
            if saved_web and "open.spotify.com" not in saved_web.lower():
                state.set_state(AgentState.EXECUTING, "Abriendo enlace recordado")
                emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url_or_query": saved_web}})
                res = tools.execute("open_in_my_edge", {"url_or_query": saved_web})
                emit("tool_result", {"name": "open_in_my_edge", "ok": res.ok, "preview": saved_web})
                if res.ok:
                    return f"Abriendo {saved_web}."

    # 1. Control rápido de música Spotify y controles instantáneos 0.1s del PC (volumen, brillo, bloqueo)
    if low in ("sube el volumen", "subir volumen", "más volumen", "mas volumen"):
        res = tools.execute("pc_volume_brightness", {"action": "volume_up", "level": 10})
        emit("tool_result", {"name": "pc_volume_brightness", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return "Volumen subido."
    if low in ("baja el volumen", "bajar volumen", "menos volumen"):
        res = tools.execute("pc_volume_brightness", {"action": "volume_down", "level": 10})
        emit("tool_result", {"name": "pc_volume_brightness", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return "Volumen bajado."
    if low in ("silencia el pc", "quitar sonido", "mute"):
        res = tools.execute("pc_volume_brightness", {"action": "mute"})
        emit("tool_result", {"name": "pc_volume_brightness", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return "Audio alternado."
    m_vol = re.match(r"^(?:pon\s+el\s+|ajusta\s+el\s+)?volumen\s+(?:al?\s+)?(\d{1,3})\s*%?$", low)
    if m_vol:
        lvl = max(0, min(100, int(m_vol.group(1))))
        res = tools.execute("pc_volume_brightness", {"action": "set_volume", "level": lvl})
        emit("tool_result", {"name": "pc_volume_brightness", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return f"Volumen al {lvl}%."
    m_bri = re.match(r"^(?:pon\s+el\s+|ajusta\s+el\s+)?brillo\s+(?:al?\s+)?(\d{1,3})\s*%?$", low)
    if m_bri:
        lvl = max(0, min(100, int(m_bri.group(1))))
        res = tools.execute("pc_volume_brightness", {"action": "set_brightness", "level": lvl})
        emit("tool_result", {"name": "pc_volume_brightness", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return f"Brillo al {lvl}%."
    if low in ("bloquea el pc", "bloquear pc", "bloquea la pantalla"):
        res = tools.execute("pc_lock_or_power", {"action": "lock"})
        emit("tool_result", {"name": "pc_lock_or_power", "ok": res.ok, "preview": str(res.output)})
        if res.ok:
            return "Equipo bloqueado."

    if low in _FAST_MEDIA_CTRL:
        action = _FAST_MEDIA_CTRL[low]
        state.set_state(AgentState.EXECUTING, f"Ejecutando: spotify_control ({action})")
        emit("tool_call", {"name": "spotify_control", "arguments": {"action": action}})
        res = tools.execute("spotify_control", {"action": action})
        emit("tool_result", {"name": "spotify_control", "ok": res.ok, "preview": str(res.output)[:200]})
        if res.ok:
            return f"Listo ({action})."
        return None

    # 2. Enlace directo de Spotify (playlist/track/album) -> abrir en la app de escritorio o navegador
    m_sp = _FAST_SPOTIFY_URL_RE.search(raw)
    if m_sp and len(raw.split()) <= 6:
        url = m_sp.group(1)
        kind = m_sp.group(2).lower()
        sp_id = url.split(f"/{kind}/", 1)[1].split("?", 1)[0]
        sp_uri = f"spotify:{kind}:{sp_id}"
        state.set_state(AgentState.EXECUTING, f"Abriendo {kind} en Spotify")
        emit("tool_call", {"name": "run_powershell", "arguments": {"command": f"Start-Process '{sp_uri}'"}})
        res = tools.execute("run_powershell", {"command": f"Start-Process '{sp_uri}'"})
        if not res.ok:
            res = tools.execute("open_in_my_edge", {"url_or_query": url})
        emit("tool_result", {"name": "spotify_url", "ok": res.ok, "preview": url})
        if res.ok:
            return f"Abriendo {kind} en Spotify."
        return None

    # 3. URL sola -> abrir al instante en Edge habitual
    m_url = _FAST_PLAIN_URL_RE.match(raw)
    if m_url:
        url = m_url.group(1)
        state.set_state(AgentState.EXECUTING, "Abriendo enlace en Edge")
        emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url_or_query": url}})
        res = tools.execute("open_in_my_edge", {"url_or_query": url})
        emit("tool_result", {"name": "open_in_my_edge", "ok": res.ok, "preview": url})
        if res.ok:
            return f"Listo, abrí {url} en Edge."
        return None

    # Nota arquitectónica: las órdenes conversacionales de abrir/cerrar/combinar apps pasan SIEMPRE por el LLM real
    # (con COMPACT_SYSTEM_PROMPT en modelos ligeros) para que entienda contexto y llame tool_calls sin frases pregrabadas.
    return None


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
        self.cancel_event = threading.Event()
        self._run_lock = threading.RLock()
        self._models_cache: tuple[float, set[str]] = (0.0, set())

    def cancel(self) -> None:
        """Cancela inmediatamente la generación o ejecución en curso."""
        self.cancel_event.set()
        if not self.state.should_stop and self.state.state in (AgentState.THINKING, AgentState.EXECUTING, AgentState.SPEAKING):
            next_state = AgentState.PAUSED if self.state.is_paused else AgentState.LISTENING
            self.state.set_state(next_state, "Cancelado")

    def reset_memory(self) -> None:
        self.history.clear()
        self._last_sent_whatsapp = ""

    def _build_messages(
        self,
        user_text: str,
        images_b64: Optional[list[str]] = None,
        tools_enabled: bool = True,
        fast_chat: bool = False,
    ) -> list[dict[str, Any]]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
        assistant_name = getattr(getattr(self.config, "identity", None), "name", None) or "Jarvis"
        if fast_chat:
            sys_content = FAST_CHAT_SYSTEM_PROMPT.format(assistant_name=assistant_name, now=now)
            trimmed = self.history[-6:]
            user_msg: dict[str, Any] = {"role": "user", "content": user_text}
            return [{"role": "system", "content": sys_content}, *trimmed, user_msg]

        user_profile_block = ""
        active_gem_block = ""
        skills_block = ""
        playbooks_block = ""

        if self.memory is not None:
            prof = self.memory.get_user_profile_summary(max_chars=900)
            if prof:
                user_profile_block = f"=== CONTEXTO DEL USUARIO ===\n{prof}"
            if getattr(getattr(self.config, "ui", None), "remember_session_summaries", False):
                sess_blk = self.memory.get_recent_session_summaries(max_items=4)
                if sess_blk:
                    user_profile_block += f"\n\n=== RESÚMENES DE SESIONES PREVIAS ===\n{sess_blk}"
            gem_txt = self.memory.get_active_gem_instructions(max_chars=900)
            if gem_txt:
                active_gem_block = f"\n=== GEM ACTIVO ({self.memory.active_gem_name}) ===\n{gem_txt}"
            if tools_enabled:
                pbs = self.memory.get_playbooks_index(max_items=8, query=user_text)
                if pbs:
                    playbooks_block = f"\n=== PROCEDIMIENTOS APRENDIDOS DE APPS ===\n{pbs}"
                facts_blk = self.memory.get_relevant_facts_block(query=user_text, max_items=6)
                if facts_blk:
                    playbooks_block += f"\n\n=== HECHOS Y ENLACES RECORDADOS ===\n{facts_blk}"
        if tools_enabled and self.skills is not None:
            # Mantener el índice compacto para no desbordar num_ctx=4096 en portátiles CPU
            q_low = (user_text or "").lower()
            s_act = self.skills.get_active_skills_prompt(max_chars=1200)
            s_idx = (
                self.skills.get_skills_summary_index(max_items=8)
                if (s_act or any(k in q_low for k in ("skill", "habilidad", "plugin", "manual")))
                else ""
            )
            parts = [p for p in (s_idx, s_act) if p]
            if parts:
                skills_block = "\n=== SKILLS DE ANTIGRAVITY Y PLUGINS ===\n" + "\n\n".join(parts)
        if tools_enabled and self._last_sent_whatsapp:
            q_low = (user_text or "").lower()
            # Solo inyectar el último mensaje enviado si el usuario pide explícitamente reenviarlo/adaptarlo;
            # de lo contrario, modelos pequeños (qwen3:1.7b) confunden la acción previa con la nueva.
            if any(k in q_low for k in ("reenv", "mismo mensaje", "lo mismo", "ese mensaje", "el anterior", "adapta", "como el que", "misma ")):
                playbooks_block += f"\n\n=== ÚLTIMO MENSAJE ENVIADO EN WHATSAPP (SOLO REFERENCIA) ===\n{self._last_sent_whatsapp}"

        if tools_enabled:
            model_low = (self.config.llm.model or "").lower()
            is_compact_model = self.config.llm.num_ctx <= 6144 or any(
                tag in model_low for tag in (":1.5b", ":1.7b", ":2b", ":3b", ":e2b", ":0.5b", ":0.6b")
            )
            template = COMPACT_SYSTEM_PROMPT if is_compact_model else SYSTEM_PROMPT
            sys_content = template.format(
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
        if getattr(getattr(self.config, "ui", None), "adhd_focus_mode", False):
            sys_content += (
                "\n\n[ACCESIBILIDAD — MODO ENFOQUE / UN PASO A LA VEZ ACTIVO]: "
                "Empieza SIEMPRE tu respuesta con la acción o el siguiente paso inmediato en la primera frase. "
                "Usa oraciones muy breves (máximo 2 o 3 líneas) y entrega un solo paso claro a la vez."
            )
        system_msg = {"role": "system", "content": sys_content}
        raw_trimmed = self.history[-(self._max_history_turns * 2) :]
        # Anti-parroting (OpenUltron #571): colapsar respuestas repetidas consecutivas del asistente
        trimmed: list[dict[str, Any]] = []
        last_asst_norm = ""
        for hm in raw_trimmed:
            if hm.get("role") == "assistant":
                cur_norm = re.sub(r"\W+", " ", str(hm.get("content") or "").strip().lower()).strip()
                if cur_norm and last_asst_norm and difflib.SequenceMatcher(None, cur_norm, last_asst_norm).ratio() >= 0.85:
                    if trimmed and trimmed[-1].get("role") == "user":
                        trimmed.pop()
                    continue
                last_asst_norm = cur_norm
            trimmed.append(hm)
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
        with self._run_lock:
            return self._run_locked(user_text, on_event=on_event, attachments=attachments)

    def _run_locked(
        self,
        user_text: str,
        on_event: Optional[Callable[[str, dict[str, Any]], None]] = None,
        attachments: Optional[list[str]] = None,
    ) -> str:
        user_text = user_text.strip()
        att_paths = [p for p in (attachments or []) if p]
        if not user_text and not att_paths:
            return ""
        self.cancel_event.clear()
        turn_t0 = time.monotonic()

        def _emit(kind: str, payload: dict[str, Any]) -> None:
            if on_event is not None:
                try:
                    on_event(kind, payload)
                except Exception:
                    pass

        # Auto-aprendizaje general: si el usuario enseña un hecho, regla, ruta o enlace, guardarlo SIEMPRE de inmediato
        if not att_paths:
            learned = _auto_learn_from_user_message(user_text, self.memory)
            if learned:
                _emit("tool_result", {"name": "memoria_profunda", "ok": True, "preview": f"Guardado: {learned[:140]}"})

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

        # Vía ultrarrápida (<0.5s) para tareas inequívocas de 1 paso: rutinas, apps, URLs o playlists de Spotify
        if not att_paths and caps.tools:
            try:
                def _emit_and_log(kind: str, payload: dict[str, Any]) -> None:
                    if kind == "tool_result":
                        record_command_event(
                            user_query=user_text,
                            tool_name=str(payload.get("name", "fast_action")),
                            ok=bool(payload.get("ok")),
                            output_preview=str(payload.get("preview", "")),
                        )
                    _emit(kind, payload)

                fast_reply = _try_fast_direct_action(user_text, self.tools, self.state, _emit_and_log, memory=self.memory)
                if fast_reply is not None:
                    if getattr(getattr(self.config, "telemetry", None), "enabled", True):
                        record_trace(
                            model="fast_path",
                            backend="fast_path",
                            latency_ms=(time.monotonic() - turn_t0) * 1000.0,
                            ok=True,
                            fast_path=True,
                            query_preview=user_text,
                        )
                    self.history.append({"role": "user", "content": history_user_text})
                    self.history.append({"role": "assistant", "content": fast_reply})
                    if len(self.history) > self._max_history_turns * 2:
                        self.history = self.history[-(self._max_history_turns * 2) :]
                    return fast_reply
            finally:
                if not self.state.should_stop and self.state.state in (AgentState.THINKING, AgentState.EXECUTING):
                    next_state = AgentState.PAUSED if self.state.is_paused else AgentState.LISTENING
                    self.state.set_state(next_state, "Listo")

        fast_chat = _is_pure_greeting_or_chitchat(user_text, has_attachments=bool(att_paths))
        use_tools = bool(caps.tools and not fast_chat)

        self.state.set_state(AgentState.THINKING, f"Procesando: {history_user_text[:60]}")
        _emit("status", {"state": "thinking", "detail": f"Procesando: {history_user_text[:60]}"})
        messages = self._build_messages(
            effective_user_text,
            images_b64=images_b64,
            tools_enabled=use_tools,
            fast_chat=fast_chat,
        )
        model_low = (self.config.llm.model or "").lower()
        is_compact_cpu = self.config.llm.num_ctx <= 6144 or any(
            tag in model_low for tag in (":1.5b", ":1.7b", ":2b", ":3b", ":e2b", ":0.5b", ":0.6b")
        )
        tool_schemas = (
            _select_relevant_tool_schemas(
                user_text,
                self.tools.list_schemas(),
                has_attachments=bool(att_paths),
                max_tools=9 if is_compact_cpu else 16,
            )
            if use_tools
            else None
        )
        if use_tools and tool_schemas is not None:
            logger.info("Herramientas seleccionadas para esta consulta: %d/%d", len(tool_schemas), len(self.tools.list_schemas()))

        final_reply = ""
        executed_actions_log: list[str] = []
        max_steps = self.config.llm.max_agent_steps if use_tools else 1

        empty_retries = 0
        tool_nudge_retries = 0
        had_tool_calls = False
        total_p_tok = 0
        total_c_tok = 0
        last_backend = "ollama"
        last_model_used = self.config.llm.model
        tools_used_names: list[str] = []
        turn_ok = True
        loop_guard = LoopGuard(max_identical_calls=3, max_calls_per_tool=7, warn_before_block=True)
        orig_cfg_model = self.config.llm.model
        orig_num_predict = self.config.llm.num_predict
        eff_model_override: Optional[str] = None
        eff_num_predict_override: Optional[int] = None
        force_local_override = False
        max_chars_budget = max(8000, int(self.config.llm.num_ctx * 2.6))
        # Presupuesto duro de tiempo por turno en portátil CPU para jamás quedar colgado 5–6 minutos
        turn_budget_sec = 95.0 if self.config.llm.num_ctx <= 6144 else 220.0

        # Guardia de privacidad visual (estilo OpenUltron 1.1): si hay imágenes/capturas y el motor apunta fuera del PC, forzar Ollama local si hay respaldo
        eng_cfg = getattr(self.config, "engine", None)
        if images_b64 and eng_cfg and eng_cfg.mode in ("hybrid", "openai_compat"):
            if eng_cfg.openai_base_url and not is_local_url(eng_cfg.openai_base_url) and eng_cfg.fallback_to_local:
                logger.info("Guardia de privacidad visual: enrutando imagen adjunta a Ollama local en lugar de URL remota.")
                force_local_override = True
                if eng_cfg.vision_model:
                    eff_model_override = eng_cfg.vision_model
        if eng_cfg and getattr(eng_cfg, "smart_routing", False):
            cache_ts, inst_set = self._models_cache
            if (time.monotonic() - cache_ts) >= 30.0 or not inst_set:
                inst_set = {m.get("name", "") for m in self.llm.list_models() if m.get("name")}
                self._models_cache = (time.monotonic(), inst_set)
            route = choose_routed_model(
                user_text=user_text,
                default_model=orig_cfg_model,
                installed_models=inst_set,
                smart_routing_enabled=True,
                fast_model=eng_cfg.fast_model,
                heavy_model=eng_cfg.heavy_model,
                vision_model=eng_cfg.vision_model,
                has_images=bool(images_b64),
            )
            if route.selected_model and route.selected_model != orig_cfg_model:
                eff_model_override = route.selected_model
                _emit("status", {"state": "thinking", "detail": f"Router -> {route.selected_model} ({route.tier})"})

        prev_assistant_txt = ""
        prev_user_txt = ""
        for hm in reversed(self.history):
            if not prev_assistant_txt and hm.get("role") == "assistant":
                prev_assistant_txt = str(hm.get("content") or "").strip()
            elif prev_assistant_txt and not prev_user_txt and hm.get("role") == "user":
                prev_user_txt = str(hm.get("content") or "").strip()
                break

        consec_loop_blocks = 0
        parrot_retried = False
        save_to_history = True

        try:
            for step in range(1, max_steps + 1):
                if self.cancel_event.is_set():
                    final_reply = "Operación cancelada."
                    save_to_history = False
                    break
                if step > 1 and (time.monotonic() - turn_t0) >= turn_budget_sec:
                    logger.warning("Presupuesto de tiempo de turno alcanzado (%.1f s); cerrando limpiamente.", time.monotonic() - turn_t0)
                    _emit("stream_discard", {})
                    final_reply = (
                        "El modelo está tardando demasiado en este equipo y detuve el bucle para no bloquearte. "
                        "En portátil sin GPU te recomiendo usar `qwen3:1.7b` (o el perfil Gama Baja) en la pestaña Modelo."
                    )
                    save_to_history = False
                    break
                messages = compress_messages_for_context(messages, max_chars_budget=max_chars_budget)
                logger.info("Paso agéntico %d/%d", step, max_steps)
                self.state.set_state(AgentState.THINKING, f"Razonando (paso {step})...")
                _emit("status", {"state": "thinking", "detail": f"Razonando (paso {step}/{max_steps})..."})

                step_tools = None if consec_loop_blocks >= 2 else tool_schemas
                try:
                    if on_event is not None:
                        _emit("stream_start", {"step": step})
                        resp = self.llm.chat_stream(
                            messages=messages,
                            tools=step_tools,
                            on_token=lambda tok: _emit("token", {"text": tok}),
                            cancel_event=self.cancel_event,
                            model_override=eff_model_override,
                            num_predict_override=eff_num_predict_override,
                            force_local=force_local_override,
                        )
                    else:
                        resp = self.llm.chat(
                            messages=messages,
                            tools=step_tools,
                            model_override=eff_model_override,
                            num_predict_override=eff_num_predict_override,
                            force_local=force_local_override,
                        )
                except Exception as exc:
                    turn_ok = False
                    save_to_history = False
                    logger.exception("Fallo al consultar el modelo de IA")
                    is_loc = force_local_override or not (
                        eng_cfg and eng_cfg.mode in ("hybrid", "openai_compat") and eng_cfg.openai_base_url and not is_local_url(eng_cfg.openai_base_url)
                    )
                    eff_url = self.config.llm.base_url if is_loc else (eng_cfg.openai_base_url if eng_cfg else self.config.llm.base_url)
                    return classify_llm_error(
                        exc,
                        is_local=is_loc,
                        model=eff_model_override or orig_cfg_model,
                        base_url=eff_url,
                    )

                total_p_tok += int(getattr(resp, "prompt_tokens", 0) or 0)
                total_c_tok += int(getattr(resp, "completion_tokens", 0) or 0)
                if getattr(resp, "backend", ""):
                    last_backend = resp.backend
                if getattr(resp, "model_used", ""):
                    last_model_used = resp.model_used

                if self.cancel_event.is_set():
                    final_reply = (resp.content or "").strip() or "Operación cancelada."
                    break

                if resp.thinking:
                    _emit("thinking", {"step": step, "text": resp.thinking})

                if not resp.tool_calls:
                    content = (resp.content or "").strip()
                    if not content and step < max_steps and empty_retries < 1:
                        # Protección anti-thinking-starvation: si el modelo (ej. qwen3-vl:4b) quemó num_predict pensando
                        # y devolvió vacío, hacer SOLO 1 reintento con /no_think + más margen de tokens en lugar de colgar 5 min.
                        empty_retries += 1
                        starved_think = bool(resp.thinking) or int(getattr(resp, "completion_tokens", 0) or 0) >= max(128, int(self.config.llm.num_predict * 0.9))
                        if starved_think:
                            eff_num_predict_override = max(512, int(orig_num_predict * 2))
                            logger.warning(
                                "Detectado agotamiento de tokens pensando (%s, c_tok=%d); reintentando 1 vez con /no_think y num_predict=%d.",
                                eff_model_override or orig_cfg_model,
                                int(getattr(resp, "completion_tokens", 0) or 0),
                                eff_num_predict_override,
                            )
                        else:
                            logger.warning("El modelo devolvió respuesta vacía sin herramientas (intento 1); pidiendo continuar.")
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "/no_think\n"
                                    f"No emitiste ninguna respuesta ni llamada a herramienta. Orden original: «{user_text or 'analizar adjuntos'}». "
                                    "Responde directamente en 1 frase o invoca AHORA la herramienta necesaria sin monólogos internos."
                                ),
                            }
                        )
                        continue
                    if content:
                        low_c = content.lower()
                        selected_tool_names = [
                            s.get("function", {}).get("name", "")
                            for s in (tool_schemas or [])
                            if s.get("function", {}).get("name")
                        ]
                        promised_next = (
                            "ahora, abriré" in low_c
                            or "ahora abriré" in low_c
                            or "ahora, cerraré" in low_c
                            or "ahora cerraré" in low_c
                            or "ahora voy a " in low_c
                            or "procederé a " in low_c
                            or "a continuación, " in low_c
                            or "llamaré al motor de búsqueda" in low_c
                            or "llamare al motor de busqueda" in low_c
                            or "buscaré en la web" in low_c
                            or "buscare en la web" in low_c
                            or "voy a buscar en la web" in low_c
                            or (
                                "web_search" in selected_tool_names
                                and "web_search" not in tools_used_names
                                and (
                                    "¿quieres que busque" in low_c
                                    or "¿quieres que busquemos" in low_c
                                    or "si deseas que busque" in low_c
                                    or "puedo buscar en la web" in low_c
                                    or "puedo buscarlo en la web" in low_c
                                )
                            )
                        )
                        fake_completion = (
                            not had_tool_calls
                            and bool(tool_schemas)
                            and any(
                                p in low_c
                                for p in (
                                    "ha sido enviado",
                                    "fue enviado",
                                    "ya fue enviado",
                                    "ya está enviado",
                                    "ya esta enviado",
                                    "ya lo envié",
                                    "ya lo envie",
                                    "ya envié",
                                    "ya envie",
                                    "tarea completada",
                                    "tarea está completada",
                                    "tarea esta completada",
                                    "la captura de pantalla muestra",
                                    "no hay más acciones necesarias",
                                    "no hay mas acciones necesarias",
                                    "el usuario ha recibido",
                                    "ya está abierto en whatsapp",
                                    "ya esta abierto en whatsapp",
                                )
                            )
                        )
                        narrated_tool = (
                            bool(tool_schemas)
                            and not had_tool_calls
                            and step < max_steps
                            and tool_nudge_retries < 2
                            and (
                                fake_completion
                                or promised_next
                                or "llamando a las herramientas" in low_c
                                or "llamamos a " in low_c
                                or "voy a ejecutar estos pasos" in low_c
                                or "ejecutando la herramienta" in low_c
                                or any(tn and f"`{tn}`" in content for tn in selected_tool_names)
                            )
                        )
                        if narrated_tool:
                            tool_nudge_retries += 1
                            _emit("stream_discard", {})
                            if fake_completion:
                                logger.warning(
                                    "El modelo afirmó haber completado la acción SIN llamar herramientas en este turno; forzando ejecución real."
                                )
                                messages.append({"role": "assistant", "content": content})
                                messages.append(
                                    {
                                        "role": "user",
                                        "content": (
                                            "ERROR: NO ejecutaste ninguna herramienta en ESTE turno, así que el mensaje/acción "
                                            "NO se ha realizado todavía. Ignora lo que ocurrió en turnos anteriores. "
                                            f"Ejecuta AHORA la orden actual del usuario («{user_text}») llamando a las "
                                            "herramientas reales mediante `tool_calls` (por ejemplo `whatsapp_open_chat` y `whatsapp_write_message`)."
                                        ),
                                    }
                                )
                            else:
                                logger.warning(
                                    "El modelo narró llamadas a herramientas en prosa sin emitir tool_calls; forzando reintento."
                                )
                                messages.append({"role": "assistant", "content": content})
                                messages.append(
                                    {
                                        "role": "user",
                                        "content": (
                                            "NO describas ni narres los pasos en texto. "
                                            "Invoca AHORA las herramientas reales mediante `tool_calls` para ejecutar la orden del usuario."
                                        ),
                                    }
                                )
                            continue
                        # Anti-parroting (OpenUltron #571): si repite casi textual la respuesta anterior ante otra pregunta, reintentar 1 vez
                        if (
                            not had_tool_calls
                            and not parrot_retried
                            and step < max_steps
                            and prev_assistant_txt
                            and prev_user_txt
                            and len(content) >= 24
                        ):
                            c_n = re.sub(r"\W+", " ", content.lower()).strip()
                            p_n = re.sub(r"\W+", " ", prev_assistant_txt.lower()).strip()
                            u_n = re.sub(r"\W+", " ", user_text.lower()).strip()
                            pu_n = re.sub(r"\W+", " ", prev_user_txt.lower()).strip()
                            if (
                                difflib.SequenceMatcher(None, u_n, pu_n).ratio() < 0.72
                                and difflib.SequenceMatcher(None, c_n, p_n).ratio() >= 0.85
                            ):
                                parrot_retried = True
                                logger.warning("Anti-parroting: respuesta idéntica al turno previo ante nueva consulta; reintentando.")
                                messages.append(
                                    {
                                        "role": "user",
                                        "content": (
                                            "No repitas tu respuesta anterior. Responde únicamente a mi nueva pregunta "
                                            f"de forma directa y nueva: «{user_text}»."
                                        ),
                                    }
                                )
                                continue
                        final_reply = content
                        break
                    final_reply = (
                        "No obtuve una respuesta clara tras varios intentos. "
                        "¿Puedes repetirme brevemente qué paso deseas que haga?"
                    )
                    save_to_history = False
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

                step_all_blocked = True
                for tc in resp.tool_calls:
                    verdict = loop_guard.check_call(tc.name, tc.arguments)
                    if verdict.blocked:
                        logger.warning("LoopGuard bloqueó llamada en bucle a %s: %s", tc.name, verdict.reason)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "tool_name": tc.name,
                                "content": f'{{"ok": false, "error": "LoopGuard: {verdict.reason} No repitas esta llamada; responde al usuario con lo que ya tienes."}}',
                            }
                        )
                        continue
                    step_all_blocked = False
                    tools_used_names.append(tc.name)
                    self.state.set_state(AgentState.EXECUTING, f"Ejecutando: {tc.name}")
                    _emit("tool_call", {"name": tc.name, "arguments": tc.arguments, "step": step})
                    result = self.tools.execute(tc.name, tc.arguments)
                    err_verdict = loop_guard.record_tool_result(tc.name, result.ok, result.output)
                    record_command_event(
                        user_query=user_text,
                        tool_name=tc.name,
                        ok=result.ok,
                        args_preview=str(tc.arguments),
                        output_preview=str(result.output),
                    )
                    _emit("tool_result", {"name": tc.name, "ok": result.ok, "preview": str(result.output)[:240], "step": step})
                    # Guardar el último mensaje de WhatsApp enviado en memoria interna limpia (sin contaminar el historial con sintaxis de herramientas)
                    if tc.name == "whatsapp_write_message" and result.ok and tc.arguments.get("message"):
                        dest = tc.arguments.get("contact_name") or "chat abierto"
                        self._last_sent_whatsapp = f"Destinatario: {dest} | Texto: {tc.arguments['message']}"
                    tool_msg_txt = result.to_message_text()
                    if verdict.warned:
                        tool_msg_txt += f"\n[AVISO LoopGuard: {verdict.reason} Cambia de estrategia o finaliza la respuesta.]"
                    elif err_verdict.warned or err_verdict.blocked:
                        tool_msg_txt += f"\n[AVISO LoopGuard: {err_verdict.reason} Detén los reintentos e informa al usuario.]"
                        if err_verdict.blocked:
                            consec_loop_blocks += 1
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "tool_name": tc.name,
                            "content": tool_msg_txt,
                        }
                    )
                    if result.image_path and Path(result.image_path).exists():
                        pending_images.append(result.image_path)
                if step_all_blocked:
                    consec_loop_blocks += 1
                elif not pending_images:
                    consec_loop_blocks = max(0, consec_loop_blocks - 1)

                # Si alguna herramienta produjo una captura de pantalla, adjuntarla al modelo multimodal (Gemma 4)
                if pending_images:
                    b64_images: list[str] = []
                    for p in pending_images[-2:]:
                        try:
                            b64_images.append(base64.b64encode(Path(p).read_bytes()).decode("ascii"))
                        except Exception:
                            logger.warning("No se pudo leer captura %s", p)
                    if b64_images:
                        if eng_cfg and eng_cfg.mode in ("hybrid", "openai_compat"):
                            if eng_cfg.openai_base_url and not is_local_url(eng_cfg.openai_base_url) and eng_cfg.fallback_to_local:
                                force_local_override = True
                                if eng_cfg.vision_model:
                                    eff_model_override = eng_cfg.vision_model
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
                save_to_history = False
        finally:
            if getattr(getattr(self.config, "telemetry", None), "enabled", True):
                record_trace(
                    model=last_model_used,
                    backend=last_backend,
                    latency_ms=(time.monotonic() - turn_t0) * 1000.0,
                    prompt_tokens=total_p_tok,
                    completion_tokens=total_c_tok,
                    tools_used=tools_used_names,
                    ok=turn_ok and not self.cancel_event.is_set(),
                    fast_path=False,
                    query_preview=history_user_text,
                )
            if tools_used_names:
                def _refresh_learning() -> None:
                    try:
                        from jarvis.core.learning import maybe_rebuild_learning_state
                        maybe_rebuild_learning_state()
                    except Exception:
                        pass
                threading.Thread(target=_refresh_learning, name="JarvisLearningUpdate", daemon=True).start()
            # Garantizar que el estado (y el audio ThinkingHeartbeat) siempre se detengan al terminar o fallar
            if not self.state.should_stop and self.state.state in (AgentState.THINKING, AgentState.EXECUTING):
                next_state = AgentState.PAUSED if self.state.is_paused else AgentState.LISTENING
                self.state.set_state(next_state, "Listo")

        # Guardar turno limpio en memoria conversacional (sin errores/fallbacks ni sintaxis de herramientas)
        if save_to_history and final_reply and not self.cancel_event.is_set():
            self.history.append({"role": "user", "content": history_user_text})
            self.history.append({"role": "assistant", "content": final_reply})
            if len(self.history) > self._max_history_turns * 2:
                self.history = self.history[-(self._max_history_turns * 2) :]

        return final_reply
