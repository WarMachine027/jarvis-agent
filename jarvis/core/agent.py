"""Bucle agéntico multi-paso de Jarvis con soporte nativo de herramientas y visión."""

from __future__ import annotations

import base64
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


def _select_relevant_tool_schemas(
    user_text: str,
    all_schemas: list[dict[str, Any]],
    has_attachments: bool = False,
) -> list[dict[str, Any]]:
    """Selecciona únicamente las herramientas relevantes para evitar desbordar num_ctx=4096 y acelerar CPU 5x–10x."""
    if not all_schemas:
        return []
    q = (user_text or "").lower()
    # Conjunto base compacto (siempre útil para abrir/cerrar apps/archivos y ejecutar tareas simples)
    selected: set[str] = {
        "open_app",
        "close_app",
        "open_file",
        "focus_window",
        "run_powershell",
    }

    if any(k in q for k in ("whatsapp", "wsp", "chat", "mensaje", "escrib", "escríb", "mand", "mánd", "envi", "enví", "reenv", "respond", "dile", "digas", "avis", "avís", "chate", "contacto")):
        selected.update({"whatsapp_open_chat", "whatsapp_read_chat", "whatsapp_write_message", "desktop_read_screen_ocr"})

    if any(k in q for k in ("spotify", "música", "musica", "canción", "cancion", "playlist", "álbum", "album", "reproduce", "pausa", "siguiente", "volumen", "pon ", "youtube music", "sonando", "qué suena", "que suena")):
        selected.update({"spotify_open", "spotify_control", "spotify_play_search", "spotify_play_library", "spotify_list_library", "universal_media_control"})

    if any(k in q for k in ("edge", "navegador", "chrome", "web", "página", "pagina", "url", "http", "www", "google", "youtube", "correo", "gmail", "outlook", "email", "precio", "compra", "carrito", "amazon", "mercado libre", "busca", "buscar", "internet")):
        selected.update({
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
            "browser_screenshot",
        })

    if has_attachments or any(k in q for k in ("pantalla", "monitor", "segundo monitor", "lee", "leer", "mira", "ve ", "ver ", "captura", "screenshot", "ocr", "clic", "click", "botón", "boton", "arrastra", "escribe en", "tecla", "atajo", "escríb", "scroll", "baja", "sube")):
        selected.update({
            "desktop_list_monitors",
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
            "desktop_wait",
        })

    if any(k in q for k in ("archivo", "carpeta", "documento", "txt", "pdf", "word", "excel", "código", "codigo", "parche", "patch", "copia", "mueve", "borra", "elimina", "busca archivo", "reciente", "portapapeles", "clipboard", "crea", "edita", "escribe")):
        selected.update({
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
        })

    if any(k in q for k in ("app", "programa", "abre", "abrir", "cierra", "cerrar", "ciérr", "cierre", "apaga", "quita", "mata", "termina", "ventana", "lista de apps", "instalada", "solidworks", "shell:appsfolder")):
        selected.update({"open_app", "close_app", "list_apps", "list_recent_files", "focus_window", "desktop_list_windows"})

    if any(k in q for k in ("recuerda", "recuerdame", "olvida", "olvidar", "aprende", "guarda", "siempre", "cuando te pida", "regla", "preferencia", "playbook", "skill", "gem", "mcp", "memoria")):
        selected.update({
            "remember_fact",
            "forget_fact",
            "recall_memory",
            "save_app_playbook",
            "scan_skill",
            "list_skills",
            "search_skills",
            "read_skill",
            "read_skill_resource",
            "activate_skill",
            "deactivate_skill",
            "list_gems",
            "activate_gem",
            "deactivate_gem",
            "create_or_update_gem",
            "mcp_list_servers",
        })

    if any(k in q for k in ("base de conocimiento", "indexa", "indexar", "kb_", "documento", "pdf", "tesis", "apuntes", "investiga", "cita", "fuente")):
        selected.update({"kb_index_path", "kb_search", "kb_sql_query", "kb_stats", "kb_remove_source", "web_search"})

    if any(k in q for k in ("clima", "tiempo", "lluvia", "temperatura", "noticias", "titulares", "calendario", "agenda", "reunión", "reunion", "evento", "resumen matutino", "morning brief", "buenos días", "buenos dias", "mi día", "mi dia")):
        selected.update({"weather_forecast", "news_briefing", "calendar_ics_events", "morning_brief", "list_reminders"})

    if any(k in q for k in ("recordatorio", "recuérdame en", "recuerdame en", "alarma", "temporizador", "avísame", "avisame", "en 10 minutos", "en 20 minutos", "a las ")):
        selected.update({"set_reminder", "list_reminders", "cancel_reminder"})

    if any(k in q for k in ("volumen", "silencia", "mute", "brillo", "batería", "bateria", "cpu", "ram", "salud del pc", "temporales", "limpia", "inicio de windows", "bloquea", "bloquear", "suspende", "apaga el pc", "reinicia el pc")):
        selected.update({"pc_volume_brightness", "pc_system_health", "pc_startup_apps", "pc_clean_temp_files", "pc_lock_or_power"})

    if any(k in q for k in ("cámara", "camara", "webcam", "qué tengo en la mano", "que tengo en la mano", "mira por la cámara", "mira esto")):
        selected.update({"webcam_look"})

    if any(k in q for k in ("calcula", "cuánto es", "cuanto es", "convierte", "unidades", "mpa", "psi", "pulgadas", "milímetros", "milimetros", "coseno", "seno", "raíz", "raiz", "git", "commits", "rama", "python", "ecuación", "ecuacion", "matriz", "estadística", "estadistica", "csv")):
        selected.update({"calc_math", "convert_units", "git_repo_status", "run_python_sandbox"})

    if any(k in q for k in ("vram", "gpu", "memoria de video", "modo juego", "libera")):
        selected.update({"get_vram_status", "release_vram"})

    # Si no se activó ningún dominio adicional, añadir utilidades básicas esenciales
    if len(selected) <= 4:
        selected.update({"web_search", "list_recent_files", "close_app", "desktop_read_screen_ocr", "remember_fact", "save_app_playbook"})

    filtered = [s for s in all_schemas if s.get("function", {}).get("name") in selected]
    return filtered or all_schemas[:10]


_FAST_SPOTIFY_URL_RE = re.compile(
    r"(https?://open\.spotify\.com/(playlist|track|album|artist|episode|show)/[A-Za-z0-9]+(?:\?\S*)?)",
    re.IGNORECASE,
)
_FAST_PLAIN_URL_RE = re.compile(r"^\s*(https?://\S+)\s*$", re.IGNORECASE)
_FAST_PREFIX_RE = (
    r"^(?:(?:ok|okay|vale|bueno|listo|perfecto|genial|gracias|muchas\s+gracias|entonces|ahora|pues|oye|hey|"
    r"por\s+el\s+momento\s+solo|por\s+ahora|solo|solamente)[\s,.;:!¡]*)*"
    r"(?:(?:necesito|quiero)\s+que\s+(?:por\s+favor\s+)?)?(?:(?:puedes|podr[ií]as|por\s+favor)\s+)*"
)
_FAST_OPEN_APP_RE = re.compile(
    _FAST_PREFIX_RE
    + r"(?:abre|abres|abras|abrir|inicia|iniciar|lanza|lanzar|ejecuta|ejecutar)\s+"
    r"(?:la\s+app\s+(?:de\s+)?|el\s+programa\s+(?:de\s+)?|la\s+aplicaci[oó]n\s+(?:de\s+)?)?"
    r"([a-záéíóúñ0-9][a-záéíóúñ0-9 .+\-]{1,35}?)"
    r"(?:\s+(?:en\s+mi\s+pc|de\s+mi\s+pc|por\s+favor|ahora|ya))?[\s.!]*$",
    re.IGNORECASE,
)
_FAST_CLOSE_APP_RE = re.compile(
    _FAST_PREFIX_RE
    + r"(?:cierra|ci[eé]rrame|cierres|cerrar|finaliza|finalices|termina|termines|mata|mates|apaga|apagues|quita|quites)\s+"
    r"(?:la\s+app\s+(?:de\s+)?|el\s+programa\s+(?:de\s+)?|la\s+aplicaci[oó]n\s+(?:de\s+)?|la\s+ventana\s+(?:de\s+)?)?"
    r"([a-záéíóúñ0-9][a-záéíóúñ0-9 .+\-]{1,35}?)"
    r"(?:\s+(?:en\s+mi\s+pc|de\s+mi\s+pc|por\s+favor|ahora|ya))?[\s.!]*$",
    re.IGNORECASE,
)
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
    r"^\s*(cuando\s+te\s+pida\s+.+|siempre\s+que\s+.+|cada\s+vez\s+que\s+.+)$",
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
                        res = tools.execute("open_in_my_edge", {"url": saved_url})
                    emit("tool_result", {"name": "spotify_saved_playlist", "ok": res.ok, "preview": saved_url})
                    if res.ok:
                        return f"Abriendo tu {kind} guardada en Spotify."
        elif any(low.startswith(p) for p in ("abre ", "abrir ", "ir a ", "ve a ")):
            saved_web = memory.find_saved_url_for_query(raw)
            if saved_web and "open.spotify.com" not in saved_web.lower():
                state.set_state(AgentState.EXECUTING, "Abriendo enlace recordado")
                emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url": saved_web}})
                res = tools.execute("open_in_my_edge", {"url": saved_web})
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
            res = tools.execute("open_in_my_edge", {"url": url})
        emit("tool_result", {"name": "spotify_url", "ok": res.ok, "preview": url})
        if res.ok:
            return f"Abriendo {kind} en Spotify."
        return None

    # 3. URL sola -> abrir al instante en Edge habitual
    m_url = _FAST_PLAIN_URL_RE.match(raw)
    if m_url:
        url = m_url.group(1)
        state.set_state(AgentState.EXECUTING, "Abriendo enlace en Edge")
        emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url": url}})
        res = tools.execute("open_in_my_edge", {"url": url})
        emit("tool_result", {"name": "open_in_my_edge", "ok": res.ok, "preview": url})
        if res.ok:
            return f"Listo, abrí {url} en Edge."
        return None

    # 3.9. Comandos compuestos simples de abrir/cerrar apps (ej. "Cierra el explorador de archivos y abre WhatsApp")
    if re.search(r"\s+(?:y|luego|despu[eé]s)\s+", raw, re.IGNORECASE) and not any(
        bad in low for bad in ("http", "playlist", "canción", "cancion", "escribe", "escribas", "mensaje")
    ):
        parts = [p.strip(" ,.") for p in re.split(r"\s+(?:y\s+luego|y\s+despu[eé]s|y|luego|despu[eé]s)\s+", raw, flags=re.IGNORECASE) if p.strip(" ,.")]
        if 2 <= len(parts) <= 4:
            parsed: list[tuple[str, str]] = []
            all_ok = True
            for p in parts:
                mc = _FAST_CLOSE_APP_RE.match(p)
                mo = _FAST_OPEN_APP_RE.match(p)
                if mc and len(mc.group(1).split()) <= 4 and mc.group(1).lower() not in ("el pc", "el equipo", "la computadora", "windows", "sesión", "sesion"):
                    parsed.append(("close", mc.group(1).strip()))
                elif mo and len(mo.group(1).split()) <= 4:
                    parsed.append(("open", mo.group(1).strip()))
                else:
                    all_ok = False
                    break
            if all_ok:
                replies: list[str] = []
                for kind, app_name in parsed:
                    if kind == "close":
                        state.set_state(AgentState.EXECUTING, f"Cerrando {app_name}")
                        emit("tool_call", {"name": "close_app", "arguments": {"title_or_app": app_name, "force": False}})
                        res = tools.execute("close_app", {"title_or_app": app_name, "force": False})
                        if not res.ok:
                            res = tools.execute("close_app", {"title_or_app": app_name, "force": True})
                        emit("tool_result", {"name": "close_app", "ok": res.ok, "preview": str(res.output)[:200]})
                        replies.append(f"cerré {app_name}" if res.ok else f"no encontré {app_name} abierto")
                    else:
                        app_low = app_name.lower()
                        state.set_state(AgentState.EXECUTING, f"Abriendo {app_name}")
                        if app_low in ("edge", "microsoft edge", "el navegador", "navegador"):
                            emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url": "https://www.bing.com"}})
                            res = tools.execute("open_in_my_edge", {"url": "https://www.bing.com"})
                            if not res.ok:
                                res = tools.execute("open_app", {"app_name": "Microsoft Edge"})
                            emit("tool_result", {"name": "open_in_my_edge", "ok": res.ok, "preview": str(res.output)[:200]})
                        elif app_low == "spotify":
                            emit("tool_call", {"name": "spotify_open", "arguments": {}})
                            res = tools.execute("spotify_open", {})
                            emit("tool_result", {"name": "spotify_open", "ok": res.ok, "preview": str(res.output)[:200]})
                        else:
                            emit("tool_call", {"name": "open_app", "arguments": {"app_name": app_name}})
                            res = tools.execute("open_app", {"app_name": app_name})
                            emit("tool_result", {"name": "open_app", "ok": res.ok, "preview": str(res.output)[:200]})
                        replies.append(f"abrí {app_name}" if res.ok else f"no pude abrir {app_name}")
                return "Listo: " + "; ".join(replies) + "."

    # 4. "Cierra <app>" simple de 1 solo paso (evita alucinaciones/rechazos de modelos pequeños como qwen3:1.7b)
    if not any(sep in low for sep in (" y ", " luego ", " después ", " despues ", "http", "el pc", "el equipo", "la computadora", "windows", "sesión", "sesion")):
        m_close = _FAST_CLOSE_APP_RE.match(raw)
        if m_close:
            app_name = m_close.group(1).strip()
            app_low = app_name.lower()
            if app_low not in ("el navegador", "todo", "esto", "eso", "la ventana", "el chat") and len(app_name.split()) <= 3:
                state.set_state(AgentState.EXECUTING, f"Cerrando {app_name}")
                emit("tool_call", {"name": "close_app", "arguments": {"title_or_app": app_name, "force": False}})
                res = tools.execute("close_app", {"title_or_app": app_name, "force": False})
                emit("tool_result", {"name": "close_app", "ok": res.ok, "preview": str(res.output)[:200]})
                if res.ok:
                    return f"Listo, cerré {app_name}."
                # Si no se cerró con el intento suave, reintentar con force=True
                res_f = tools.execute("close_app", {"title_or_app": app_name, "force": True})
                emit("tool_result", {"name": "close_app", "ok": res_f.ok, "preview": str(res_f.output)[:200]})
                if res_f.ok:
                    return f"Listo, cerré {app_name}."
                return str(res_f.output)

    # 5. "Abre <app>" simple de 1 solo paso (sin "y", "luego", "después", "playlist", etc.)
    if not any(sep in low for sep in (" y ", " luego ", " después ", " despues ", " con ", " para ", "playlist", "canción", "cancion", "http")):
        m_app = _FAST_OPEN_APP_RE.match(raw)
        if m_app:
            app_name = m_app.group(1).strip()
            app_low = app_name.lower()
            if app_low in ("edge", "microsoft edge", "el navegador", "navegador"):
                state.set_state(AgentState.EXECUTING, "Abriendo Microsoft Edge")
                emit("tool_call", {"name": "open_in_my_edge", "arguments": {"url": "https://www.bing.com"}})
                res = tools.execute("open_in_my_edge", {"url": "https://www.bing.com"})
                if not res.ok:
                    res = tools.execute("open_app", {"app_name": "Microsoft Edge"})
                emit("tool_result", {"name": "open_in_my_edge", "ok": res.ok, "preview": str(res.output)[:200]})
                if res.ok:
                    return "Listo, abrí Microsoft Edge."
                return None

            if app_low in ("spotify",):
                state.set_state(AgentState.EXECUTING, "Abriendo Spotify")
                emit("tool_call", {"name": "spotify_open", "arguments": {}})
                res = tools.execute("spotify_open", {})
                emit("tool_result", {"name": "spotify_open", "ok": res.ok, "preview": str(res.output)[:200]})
                if res.ok:
                    return "Listo, abrí Spotify."
                return None

            if len(app_name.split()) <= 3:
                state.set_state(AgentState.EXECUTING, f"Abriendo {app_name}")
                emit("tool_call", {"name": "open_app", "arguments": {"app_name": app_name}})
                res = tools.execute("open_app", {"app_name": app_name})
                emit("tool_result", {"name": "open_app", "ok": res.ok, "preview": str(res.output)[:200]})
                if res.ok:
                    return f"Listo, abrí {app_name}."
                # Si open_app no la encontró, intentar continuar con el LLM normal
                return None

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
        if getattr(getattr(self.config, "ui", None), "adhd_focus_mode", False):
            sys_content += (
                "\n\n[ACCESIBILIDAD — MODO ENFOQUE / UN PASO A LA VEZ ACTIVO]: "
                "Empieza SIEMPRE tu respuesta con la acción o el siguiente paso inmediato en la primera frase. "
                "Usa oraciones muy breves (máximo 2 o 3 líneas) y entrega un solo paso claro a la vez."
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
        tool_schemas = (
            _select_relevant_tool_schemas(user_text, self.tools.list_schemas(), has_attachments=bool(att_paths))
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
        orig_eng_mode = getattr(getattr(self.config, "engine", None), "mode", "local")
        max_chars_budget = max(8000, int(self.config.llm.num_ctx * 2.6))

        # Guardia de privacidad visual (estilo OpenUltron 1.1): si hay imágenes/capturas y el motor apunta fuera del PC, forzar Ollama local si hay respaldo
        eng_cfg = getattr(self.config, "engine", None)
        if images_b64 and eng_cfg and eng_cfg.mode in ("hybrid", "openai_compat"):
            from jarvis.core.engine import is_local_url

            if eng_cfg.openai_base_url and not is_local_url(eng_cfg.openai_base_url) and eng_cfg.fallback_to_local:
                logger.info("Guardia de privacidad visual: enrutando imagen adjunta a Ollama local en lugar de URL remota.")
                eng_cfg.mode = "local"
                if eng_cfg.vision_model:
                    self.config.llm.model = eng_cfg.vision_model
        if eng_cfg and getattr(eng_cfg, "smart_routing", False):
            inst_set = {m.get("name", "") for m in self.llm.list_models() if m.get("name")}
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
                self.config.llm.model = route.selected_model
                _emit("status", {"state": "thinking", "detail": f"Router -> {route.selected_model} ({route.tier})"})

        try:
            for step in range(1, max_steps + 1):
                if self.cancel_event.is_set():
                    final_reply = "Operación cancelada."
                    break
                messages = compress_messages_for_context(messages, max_chars_budget=max_chars_budget)
                logger.info("Paso agéntico %d/%d", step, max_steps)
                self.state.set_state(AgentState.THINKING, f"Razonando (paso {step})...")
                _emit("status", {"state": "thinking", "detail": f"Razonando (paso {step}/{max_steps})..."})

                try:
                    if on_event is not None:
                        _emit("stream_start", {"step": step})
                        resp = self.llm.chat_stream(
                            messages=messages,
                            tools=tool_schemas,
                            on_token=lambda tok: _emit("token", {"text": tok}),
                            cancel_event=self.cancel_event,
                        )
                    else:
                        resp = self.llm.chat(messages=messages, tools=tool_schemas)
                except Exception as exc:
                    turn_ok = False
                    logger.exception("Fallo al consultar el modelo local Ollama")
                    return f"Tuve un problema al comunicarme con el modelo local: {exc}"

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
                            and step < max_steps
                            and tool_nudge_retries < 2
                            and (
                                fake_completion
                                or promised_next
                                or (
                                    not had_tool_calls
                                    and (
                                        "llamando a las herramientas" in low_c
                                        or "llamamos a " in low_c
                                        or "voy a ejecutar estos pasos" in low_c
                                        or "ejecutando la herramienta" in low_c
                                        or any(tn and f"`{tn}`" in content for tn in selected_tool_names)
                                    )
                                )
                            )
                        )
                        if narrated_tool:
                            tool_nudge_retries += 1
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
                    verdict = loop_guard.check_call(tc.name, tc.arguments)
                    if verdict.blocked:
                        logger.warning("LoopGuard bloqueó llamada en bucle a %s: %s", tc.name, verdict.reason)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_name": tc.name,
                                "content": f'{{"ok": false, "error": "LoopGuard: {verdict.reason} No repitas esta llamada; responde al usuario con lo que ya tienes."}}',
                            }
                        )
                        continue
                    tools_used_names.append(tc.name)
                    self.state.set_state(AgentState.EXECUTING, f"Ejecutando: {tc.name}")
                    _emit("tool_call", {"name": tc.name, "arguments": tc.arguments, "step": step})
                    result = self.tools.execute(tc.name, tc.arguments)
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
                    messages.append(
                        {
                            "role": "tool",
                            "tool_name": tc.name,
                            "content": tool_msg_txt,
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
                        if eng_cfg and eng_cfg.mode in ("hybrid", "openai_compat"):
                            from jarvis.core.engine import is_local_url

                            if eng_cfg.openai_base_url and not is_local_url(eng_cfg.openai_base_url) and eng_cfg.fallback_to_local:
                                eng_cfg.mode = "local"
                                if eng_cfg.vision_model:
                                    self.config.llm.model = eng_cfg.vision_model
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
            self.config.llm.model = orig_cfg_model
            if eng_cfg is not None:
                eng_cfg.mode = orig_eng_mode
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
