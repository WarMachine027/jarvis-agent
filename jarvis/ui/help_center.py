"""Centro interactivo de Ayuda y Preguntas Frecuentes (Q&A) para usuarios de todos los niveles.

Responde de forma clara y cotidiana dudas reales sobre motores de inferencia, modelos para portátil CPU
vs RTX 5070, 8 motores TTS y 6 personajes RVC v2 (incluida E.D.I.T.H.), 18 modelos matemáticos de fondo,
modo solo fondo, Modo Piloto, tiling de ventanas, pestañas Edge, Core Audio, Known Folders, observadores,
adjuntos, Spotify/Edge/WhatsApp, Gems/Skills, RAG local, MCP, rutinas, ingeniería y privacidad.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class QAEntry:
    category: str
    question: str
    answer: str
    action_key: Optional[str] = None
    action_label: Optional[str] = None


QA_CATALOG: tuple[QAEntry, ...] = (
    # --- PRIMEROS PASOS ---
    QAEntry(
        category="Primeros pasos",
        question="¿Qué atajos globales incluye el asistente (invocar, cancelar, pausar y abrir panel)?",
        answer=(
            "En **Sistema → Atajos globales de teclado** puedes personalizar los 4 atajos que funcionan desde cualquier programa o juego:\n"
            "• **Invocar escucha manual:** `ctrl+space` (por defecto).\n"
            "• **Cancelar ejecución / voz actual:** `ctrl+alt+c` (o `ctrl+shift+x`).\n"
            "• **Pausar / reanudar escucha 24/7:** `ctrl+alt+p` (por defecto; emite un tono corto y cambia el ícono de bandeja entre verde y gris).\n"
            "• **Abrir panel de control / chat:** `ctrl+alt+j` (por defecto)."
        ),
        action_key="tab_sys",
        action_label="Personalizar atajos →",
    ),
    QAEntry(
        category="Primeros pasos",
        question="¿Cómo hablo con el asistente por voz en cualquier momento (24/7)?",
        answer=(
            "Tienes 3 formas instantáneas:\n"
            "1. Por palabra de activación: di su nombre (por defecto «Jarvis», o el nombre que le pongas en la pestaña Voz, ej. «Viernes, abre Spotify»).\n"
            "2. Por atajo global desde cualquier programa o juego: pulsa `Ctrl+Espacio` (personalizable en Sistema → Atajos globales).\n"
            "3. Desde el chat Studio: pulsa el botón «🎤 Dictar» abajo a la derecha o haz clic sobre el Orbe flotante."
        ),
        action_key="tab_voice",
        action_label="Ir a pestaña Voz →",
    ),
    QAEntry(
        category="Primeros pasos",
        question="¿Cómo cambio el nombre 'Jarvis' por otro (ej. Viernes, Ultron, Cortana)?",
        answer=(
            "Ve a la pestaña «Voz» en el panel derecho → escribe el nuevo nombre en «Nombre del asistente» y pon sus variantes "
            "en «Wake words» (ej. `viernes, oye viernes, hey viernes`) → pulsa «Aplicar nombre y wake words».\n"
            "El asistente actualiza al instante su identidad, título, ícono de bandeja y autoconciencia."
        ),
        action_key="tab_voice",
        action_label="Cambiar nombre ahora →",
    ),
    QAEntry(
        category="Primeros pasos",
        question="¿Puedo cerrar la ventana de chat y seguir hablándole por micrófono?",
        answer=(
            "¡Sí! Por defecto se ejecuta en **1 solo proceso Python unificado** (Studio + Voz 24/7 + Bandeja del sistema con aro de colores), ahorrando cientos de MB de RAM (y puedes cambiar al motor opcional **Rust nativo** desde Sistema → Interfaz Gráfica).\n"
            "Al cerrar la ventana del chat con `X`, el asistente se minimiza a la bandeja (0% CPU gráfico) y sigue escuchando tu palabra de activación y atajos globales. Para apagar todo por completo, haz clic derecho en el ícono de la bandeja → «Salir»."
        ),
        action_key="tab_sys",
        action_label="Ver opciones de Sistema →",
    ),
    QAEntry(
        category="Primeros pasos",
        question="¿Cómo puedo instalar el asistente en otro PC (o compartirlo con alguien que no sabe usar comandos ni Git)?",
        answer=(
            "Solo tiene que descargar **`Asistente_IA_Local_Setup.exe`** desde la sección **Releases** de GitHub "
            "(`releases/latest/download/Asistente_IA_Local_Setup.exe`), hacer **doble clic** y pulsar **`Instalar en 1 Clic`**.\n"
            "El instalador gráfico detecta automáticamente si el PC tiene GPU NVIDIA o es portátil CPU, instala **Python 3.13**, "
            "**Ollama**, las librerías, las voces locales en español y el modelo inicial, crea el acceso directo **`Asistente de IA Local`** "
            "en el Escritorio y Menú Inicio y lo registra en *Aplicaciones instaladas* de Windows (0% consola, 0% Git)."
        ),
        action_key="open_updater",
        action_label="Abrir actualizador →",
    ),
    QAEntry(
        category="Primeros pasos",
        question="¿Cómo actualizo el asistente cuando sale una nueva mejora en GitHub?",
        answer=(
            "Pulsa el botón «⟳ Actualizar» arriba en la barra superior → «⬇ Actualizar y reiniciar ahora».\n"
            "Descarga los cambios de GitHub, conserva intactos tu `config.yaml`, tus recuerdos (`data/memory`), tus voces y sesiones web, regenera el acceso directo único del Escritorio y se reinicia solo."
        ),
        action_key="open_updater",
        action_label="Buscar actualizaciones →",
    ),

    # --- MODELOS E INFERENCIA ---
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Qué ya tiene el asistente frente a OpenUltron y Stanford OpenJarvis?",
        answer=(
            "**Todo ya integrado en nuestro asistente (100% local, 0% telemetría externa):**\n"
            "• **Modo Piloto Visual avanzado (`OpenUltron #494 + #515 + #516`)**: cápsula flotante *click-through*, curva suave del ratón, parada física (`Esc×2` / mover ratón), **caché de OCR por hash perceptual**, **respaldo OCR BoundingRect para menús dibujados/juegos**, **límite de 3 reintentos en pantalla sin cambios**, omisión de ventanas fantasma `DWMWA_CLOAKED` y enrutamiento coherente con el chat.\n"
            "• **Resiliencia (`OpenUltron #525, #526, #527` + `OpenJarvis #1469`)**: guardado JSON atómico, orden estable en empates de timestamp, validación y auto-pausa de tareas programadas inválidas, revalidación antes de despachar y `memory.flush()` al cerrar.\n"
            "• **Inferencia y Aprendizaje (`OpenJarvis #1588 + learning/`)**: reenvío completo de `top_p`, `top_k`, `min_p`, `repeat_penalty` y `stop` a Ollama; fusión segura de `tool_calls` JSON mixtos; y módulo `learning.py` que aprende localmente qué herramientas aciertan mejor por consulta.\n"
            "• **Voz ultrarrápida (`OpenJarvis #1586` + optimizaciones CPU)**: doble motor Whisper (`tiny` ~500 ms para wake words, `base`/`small` para comandos con `without_timestamps=True` y respaldo CUDA→CPU), pre-filtro **Silero VAD v6**, recorte de cabeza en ráfagas `>2.6 s`, **caché cálida de `EspeakBackend`** (elimina reinicios repetidos de `espeak-1.52.0`) y **TTS streaming frase a frase**.\n"
            "• **Notificaciones del teléfono (`OpenUltron #447`)**: endpoints locales `/api/phone/notification` y `/api/phone/notification/reply` con filtro de contenido sensible de Android 15+ y confirmación obligatoria antes de responder."
        ),
        action_key="tab_model",
        action_label="Abrir pestaña Modelo →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Por qué antes se activaba con ruido o TV aunque tenía Voice ID activado, y cómo quedó corregido?",
        answer=(
            "Se corrigieron **3 causas raíz** reales:\n"
            "1. **Sesgo de `initial_prompt` en Whisper `tiny`:** pasar el nombre del asistente (ej. `Ultrón.`) hacía que `tiny` inventara ese nombre sobre toses o ruido. Ahora `tiny` corre sin prompt sesgado y filtra segmentos con `no_speech_prob > 0.58`, `avg_logprob < -1.05`, `compression_ratio > 2.1` y bucles repetitivos (*«si, si, si...»*).\n"
            "2. **Umbral de Voice ID real sin descuentos ocultos:** antes rebajaba en secreto `-0.14` en comandos y `-0.18` en wake words (dejando pasar TV con `0.58` aunque el deslizador dijera `0.70`). Ahora **comandos completos exigen el umbral exacto** y las wake words solo usan un margen pequeño (`0.08`) con filtro de varianza espectral.\n"
            "3. **Posición estricta de wake word:** solo se activa si tu palabra de activación aparece al principio de la frase (máximo 2 palabras previas como *«oye»* / *«hey»*), nunca en medio de una frase de TV."
        ),
        action_key="tab_voice",
        action_label="Ajustar Voice ID →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Cómo evitar que el asistente se quede colgado minutos en un portátil de baja gama?",
        answer=(
            "Usa el nuevo perfil **🪶 Gama Baja** (o **💻 Portátil CPU**) en **Modelo → Perfiles rápidos de hardware**:\n"
            "• Evita usar un modelo de visión pesado (como `qwen3-vl:4b`, `2–3 tok/s` en CPU) para tareas diarias; el perfil configura `qwen3:1.7b` para texto/herramientas y activa `smart_routing` para usar `qwen3-vl:4b` **solo** cuando adjuntas una imagen o captura.\n"
            "• Incluye **protección anti-agotamiento de `thinking`** (inyecta `/no_think` tras 1 solo reintento) y **presupuesto máximo por turno** (`95 s` en portátil) para cortar cualquier bucle automáticamente."
        ),
        action_key="tab_model",
        action_label="Elegir perfil Gama Baja →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo calibro Voice ID (CAM++ Neural) y mis Wake Words para que solo me reconozca a mí sin errores?",
        answer=(
            "En **Voz → Verificación de voz (Voice ID · CAM++ / MFCC)** pulsa **«🎙 Calibración Guiada (Guion + Wake)...»**:\n"
            "1. **Motor neural CAM++ ONNX (28 MB, 0 MB VRAM, 0.68% EER):** crea una huella biométrica de **512 dimensiones** (inmune a TV/terceros y mucho más precisa que el antiguo MFCC, incluso si hablas suave o lejos del portátil).\n"
            "2. **Paso 1 (Guion fonético de 5 frases):** lee 3–5 frases preescritas balanceadas en español (o usa **⚡ Usar mi_voz.wav** si ya clonaste tu voz) para crear tu galería multi-centroide y auto-calibrar el umbral ideal.\n"
            "3. **Paso 2 (DTW Multi-Wake-Word):** elige cada palabra de activación que uses (ej. `Ultrón`, `oye ultrón`, `emerge`) y pronúnciala 4 veces. Así se activa en **~5 ms** incluso si STT escribe mal la palabra.\n"
            "4. **Paso 3 (🎧 Probar en vivo):** verifica al instante tu similitud CAM++, distancia DTW y transcripción STT."
        ),
        action_key="tab_voice",
        action_label="Abrir Calibración Guiada →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo se acelera y mejora la transcripción de las wake words y comandos en español?",
        answer=(
            "El asistente usa un **doble motor STT local** en `jarvis/voice/stt.py` con pre-acondicionamiento de audio (filtro 80 Hz + nivelador -18 dBFS) y **Hotwords**:\n"
            "• **Detección de wake word (`wake_model_size: \"base\"`):** mucho más preciso en español que `tiny` (~0.7 s en CPU, sin devoluciones vacías) y combinado con **plantillas acústicas DTW (~5 ms)**.\n"
            "• **Transcripción de comandos (`model_size: \"small\"` o `\"parakeet-tdt-v3\"`):** `small` (faster-whisper int8) ofrece gran fidelidad en español latino, y opcionalmente puedes elegir **`parakeet-tdt-v3`** (NVIDIA Parakeet TDT 0.6B v3 INT8 ONNX vía `onnx-asr`).\n"
            "• **Hotwords personalizados:** en **Voz → Reconocimiento de voz** añade tus apps o nombres propios (ej. `SolidWorks, Spotify, WhatsApp`) para que el modelo los priorice sin alucinar."
        ),
        action_key="tab_voice",
        action_label="Ir a pestaña Voz →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿El asistente recorre las 90+ herramientas en cada pregunta? ¿Cómo se priorizan para no perder tiempo?",
        answer=(
            "NO las recorre todas en cada mensaje. Antes de llamar al modelo, `_select_relevant_tool_schemas()` filtra dinámicamente "
            "solo las herramientas relevantes (normalmente **~4 a 14 de las 104**):\n"
            "• **Grupo núcleo (siempre listo y ligero):** `open_app`, `open_file`, `focus_window`, `run_powershell`.\n"
            "• **Grupos bajo demanda (solo si tu frase los menciona):** navegador/Edge/web, Spotify/música, WhatsApp, escritorio/OCR, RAG/KB, ingeniería, etc.\n"
            "• **Atajos cero-LLM (instantáneos):** saludos puros y rutinas por voz no cargan herramientas ni pierden tiempo pensando."
        ),
        action_key="tab_skills",
        action_label="Ver Skills y Herramientas →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Se puede hacer que RVC v2 sea tan rápido como Piper o Kokoro en un portátil sin GPU?",
        answer=(
            "No de forma idéntica en CPU pura porque **RVC v2** ejecuta 3 redes pesadas por frase (**ContentVec-768** + **SwiftF0/RMVPE** + **HiFi-GAN NSF 40/48 kHz**), "
            "donde HiFi-GAN por sí solo tarda **`1.5–2.1 s` en CPU** (total ~3–5 s por frase). En cambio:\n"
            "• **En PC con GPU NVIDIA (ej. RTX 5070):** el mismo RVC v2 tarda **`~0.05–0.15 s`** (instantáneo).\n"
            "• **En portátil sin GPU:** si necesitas respuesta instantánea (`0.08–0.15 s`), usa el motor **`piper`** (ej. `es_MX-cortana-19669-epoch-high` o `es_MX-claude-high`) o **`edge`**. "
            "Para RVC en CPU, ya integramos exportación automática del decodificador **`net_g.dec` a ONNX FP32** (`1.46×` más rápido sin pérdida de calidad; se descartó **INT8** porque las pruebas reales en Intel i5 demostraron que `quantize_dynamic` en `Conv1d` es `5.5×` más lento)."
        ),
        action_key="tab_voice",
        action_label="Cambiar motor de voz →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Cuál es la diferencia entre Ollama y LM Studio y cuál me conviene más?",
        answer=(
            "Ambos ejecutan modelos de IA locales (como Gemma 4, Qwen 3, Llama, DeepSeek) en tu PC usando el mismo motor base (`llama.cpp`), pero están pensados para usos distintos:\n"
            "• **Ollama (Recomendado para este asistente 24/7):** ligero (~13 MB en reposo), corre en segundo plano sin ventana, se gestiona automático por API, permite descargar/desinstalar modelos desde Studio y **libera VRAM/RAM solo con `keep_alive` o «Modo juego»**.\n"
            "• **LM Studio:** trae una interfaz gráfica muy bonita para chatear, comparar cuantizaciones exactas (`Q4_K_M`, `Q8_0`), ajustar capas GPU a mano y activar un servidor local OpenAI-compatible en `http://127.0.0.1:1234/v1`.\n"
            "• **Veredicto:** sigue usando **Ollama** para el asistente 24/7. Si algún día quieres probar LM Studio (o tienes otro PC más potente con LM Studio abierto), puedes conectarlo sin dejar Ollama usando el modo **`hybrid`**."
        ),
        action_key="tab_model",
        action_label="Abrir Motor de Inferencia →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Cómo configuro la conexión `hybrid` paso a paso (API gratuita, LM Studio o mi otro PC RTX 5070)?",
        answer=(
            "El modo **`hybrid`** usa primero un servidor OpenAI-compatible y, si falla el internet o se acaba la cuota, cae **automáticamente** a tu Ollama local.\n"
            "En **Studio → pestaña `Modelo` → Motor de Inferencia**:\n"
            "1. Pon **Modo:** `hybrid`.\n"
            "2. Rellena **URL OAI** y **Modelo** según lo que quieras conectar:\n"
            "   • **Groq (rápido, tier gratis):** URL `https://api.groq.com/openai/v1` · Modelo ej. `llama-3.3-70b-versatile` · Var. clave `GROQ_API_KEY`.\n"
            "   • **OpenRouter (modelos `:free`):** URL `https://openrouter.ai/api/v1` · Modelo ej. `google/gemma-3-27b-it:free` · Var. clave `OPENROUTER_API_KEY`.\n"
            "   • **LM Studio en este PC:** URL `http://127.0.0.1:1234/v1` · Modelo exacto que cargaste en LM Studio · Sin clave.\n"
            "   • **Tu otro PC con RTX 5070 (Ollama en red/Tailscale):** URL `http://<IP_RTX5070>:11434/v1` · Modelo ej. `gemma4:12b` · Sin clave.\n"
            "3. Si usas API en la nube, guarda la clave en Windows (nunca en `config.yaml`) en PowerShell:\n"
            "   `setx GROQ_API_KEY \"gsk_tu_clave\"` (y reinicia el asistente).\n"
            "4. Pulsa **«Guardar modo y enrutador»**."
        ),
        action_key="tab_model",
        action_label="Configurar Modo Híbrido →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Para qué sirve el Motor de Inferencia y qué hace cada ajuste (num_ctx, temperature, num_predict, keep_alive)?",
        answer=(
            "El Motor de Inferencia es el «cerebro» que ejecuta el modelo de lenguaje (LLM) para entenderte, razonar y decidir qué herramientas usar (abrir apps, leer archivos, buscar en web, etc.).\n"
            "• `local`: ejecuta el modelo en TU PC con Ollama (privacidad total, 0% internet, 0% costo).\n"
            "• `hybrid`: intenta usar un servidor OpenAI-compatible (LM Studio, llama.cpp, vLLM, NVIDIA NIM u OpenRouter) y si falla el internet o se agota la cuota, cae automáticamente a Ollama local.\n"
            "• `openai_compat`: usa siempre el servidor OpenAI-compatible que pongas en URL OAI.\n"
            "Ajustes clave:\n"
            "• `num_ctx` (contexto): cuánta conversación/documentos recuerda a la vez (`4096` en portátil CPU, `12288+` en RTX 5070).\n"
            "• `temperature` (creatividad): `0.15` = preciso y obediente con herramientas; `0.7` = más creativo.\n"
            "• `num_predict` (largo máx.): cuántos tokens puede escribir por respuesta.\n"
            "• `keep_alive`: cuánto tiempo deja el modelo en memoria tras usarlo (`25m` en portátil RAM para no recargarlo; `90s` en GPU para liberar VRAM rápido)."
        ),
        action_key="tab_model",
        action_label="Abrir Motor de Inferencia →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Qué diferencia hay entre el modo 'local', 'hybrid' y 'openai_compat' en Motor de Inferencia?",
        answer=(
            "• `local` (Recomendado por privacidad): usa 100% Ollama en tu propio PC sin internet ni claves API.\n"
            "• `hybrid`: conecta un servidor compatible con OpenAI (como LM Studio, llama.cpp, vLLM, o APIs gratuitas como NVIDIA NIM / OpenRouter) "
            "y si falla el internet o se acaba la cuota, cae AUTOMÁTICAMENTE a tu modelo local de Ollama sin interrumpirte.\n"
            "• `openai_compat`: usa directamente el servidor OpenAI-compatible configurado.\n"
            "Nota de seguridad: jamás guardamos tu API key en `config.yaml`; solo indicas el NOMBRE de la variable de entorno (ej. `JARVIS_OPENAI_API_KEY`)."
        ),
        action_key="tab_model",
        action_label="Configurar Motor de Inferencia →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Cómo descargo nuevos modelos de IA o desinstalo los que ya no uso para liberar disco?",
        answer=(
            "En la pestaña «Modelo» pulsa «＋ Añadir / Cambiar modelo...».\n"
            "• Verás un catálogo de 58 modelos filtrables por creador (Google Gemma 4, Qwen 3, DeepSeek, Llama, Mistral), capacidad (Visión, Tools, Código) y límite de VRAM.\n"
            "• Pulsa «Descargar» para ver la barra de progreso en vivo, o selecciona cualquiera de tu lista superior y pulsa «🗑 Desinstalar seleccionado» para liberar GB al instante."
        ),
        action_key="open_models",
        action_label="Abrir Gestor de Modelos →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Para qué sirve el 'Smart Router local (rápido / pesado / visión)'?",
        answer=(
            "Si tienes varios modelos instalados en Ollama, el Smart Router elige automáticamente el ideal para cada mensaje:\n"
            "• Modelo Rápido (ej. `qwen3:1.7b` o `gemma4:e2b`): responde al instante saludos y órdenes cortas.\n"
            "• Modelo Pesado (ej. `gemma4:e4b` o `gemma4:12b`): se activa cuando pides código complejo, ingeniería o análisis profundo.\n"
            "• Modelo Visión (ej. `qwen3-vl:4b` o `gemma4:e4b`): se activa cuando adjuntas fotos, lees la pantalla o usas la cámara web."
        ),
        action_key="tab_model",
        action_label="Ver Smart Router →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Debo activar o desactivar el modo 'Pensamiento profundo (think)'?",
        answer=(
            "• Desactivado (`OFF`, recomendado para uso diario y portátiles CPU): el asistente responde y ejecuta herramientas hasta 3 veces más rápido sin gastar segundos redactando monólogos internos.\n"
            "• Activado (`ON`, ideal en GPU para matemáticas complejas, depuración de código o arquitectura): el modelo razona paso a paso antes de contestar. Puedes ver ese pensamiento activando «Mostrar pensamiento» debajo del chat."
        ),
        action_key="tab_model",
        action_label="Ajustar parámetros del modelo →",
    ),

    # --- PORTÁTIL VS RTX 5070 ---
    QAEntry(
        category="Portátil vs RTX 5070",
        question="¿Qué configuración debo usar en un portátil solo con CPU vs un PC con GPU (ej. RTX 5070)?",
        answer=(
            "En la pestaña «Modelo → Perfiles rápidos de hardware» tienes botones de 1 clic:\n"
            "• 💻 Portátil CPU: ajusta `num_ctx=4096`, apaga `think`, mantiene el modelo caliente en RAM (`25m`) y usa `beam=1` en Whisper. "
            "Modelos ideales: `qwen3:1.7b` (el más veloz) o `gemma4:e2b`.\n"
            "• 🖥 Escritorio GPU (RTX 4070/5070 12 GB): sube `num_ctx=12288`, `num_predict=1024` y `keep_alive=90s` (para liberar la VRAM a 0 MB "
            "cuando entras a un juego). Modelos ideales: `gemma4:12b`, `gemma4:e4b` o `qwen3:14b`.\n"
            "También puedes pulsar «⚡ Auto-calibrar según este PC» para que detecte tu hardware automáticamente."
        ),
        action_key="open_models",
        action_label="Abrir Catálogo de Modelos →",
    ),
    QAEntry(
        category="Portátil vs RTX 5070",
        question="¿Por qué `ollama.exe` / `llama-server.exe` usa ~2.6 GB de RAM en reposo y cómo bajo ese consumo?",
        answer=(
            "El servicio `ollama.exe` en sí solo usa **~13 MB**. Lo que ves ocupando ~2.6 GB es el proceso hijo **`llama-server.exe`**, "
            "que mantiene el modelo (ej. `qwen3:1.7b`) y su caché de contexto cargados en RAM para responder rápido.\n"
            "• **Opción 1 — Bajar `keep_alive` en la pestaña `Modelo`:** cámbialo de `25m` a **`2m` o `90s`** y apaga **`warmup_on_start`**. Así Ollama descarga el modelo automáticamente cuando no le hablas y baja de ~2.6 GB a **~13 MB** (la primera respuesta tras un rato tardará ~1–2 s extra al recargarlo).\n"
            "• **Opción 2 — Botón `⏻ VRAM` o voz «Modo juego»:** descarga el modelo de RAM/VRAM al instante en cualquier momento.\n"
            "• **Opción 3 — Reducir `num_ctx` y cuantizar caché KV:** baja `num_ctx` a `2048–4096` y ejecuta una vez en PowerShell:\n"
            "  `setx OLLAMA_FLASH_ATTENTION 1` y `setx OLLAMA_KV_CACHE_TYPE q8_0` (reduce el uso de RAM/VRAM mientras está activo).\n"
            "• **Opción 4 — Modo `hybrid`:** si no quieres que tu portátil cargue ningún modelo en RAM, puedes usar un servidor OpenAI-compatible remoto/red local y dejar Ollama solo como respaldo."
        ),
        action_key="tab_model",
        action_label="Ajustar keep_alive y RAM →",
    ),
    QAEntry(
        category="Portátil vs RTX 5070",
        question="¿Cómo libero toda la memoria de video (0 MB VRAM) cuando voy a jugar o usar SolidWorks pesado?",
        answer=(
            "Pulsa el botón «⏻ VRAM» arriba en la barra superior, o simplemente dile por voz: «Modo juego» / «Voy a jugar» / «Libera la VRAM».\n"
            "Descarga de inmediato todos los modelos de la tarjeta gráfica dejando 0 MB ocupados sin cerrar el asistente."
        ),
        action_key="open_vram",
        action_label="Gestionar VRAM →",
    ),
    QAEntry(
        category="Portátil vs RTX 5070",
        question="¿Cómo mido cuántos tokens por segundo y cuánta energía (Wh) consume cada modelo en mi PC?",
        answer=(
            "En la pestaña «Modelo» pulsa «⚡ Benchmark local y Minero de Rutinas».\n"
            "Ejecuta pruebas reales sobre tus modelos instalados midiendo tiempo al primer token (`TTFT`), velocidad (`tok/s`), energía en `Wh` (leyendo `nvidia-smi` en GPUs RTX o TDP en CPU) y eficiencia `tok/Wh`."
        ),
        action_key="open_benchmark",
        action_label="Abrir Benchmark Local →",
    ),

    # --- VOZ Y CLONACIÓN ---
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo activo las 6 voces icónicas en Español Latino (Ultrón, Jarvis, Viernes, Cortana, CIRC y E.D.I.T.H.)?",
        answer=(
            "En la pestaña «Voz → Personajes icónicos · Español Latino (1 clic)» funcionan **100% sin internet** en calidad 40 kHz RVC v2:\n"
            "• ★ Ultrón (Moisés Palacios · Español Latino)\n"
            "• ★ Jarvis (Milton Wolch · Iron Man Español Latino)\n"
            "• ★ Viernes / Friday (Cony Madera · MCU Español Latino)\n"
            "• ★ Cortana / Joyeuse (Erica Edwards · Piper 19,669 ep integrado)\n"
            "• ★ CIRC (Claudia Garzón · Halo Infinite Español Latino)\n"
            "• ★ E.D.I.T.H. (Claudia Beck · VisionQuest Español Latino)\n"
            "Elige cualquiera en el desplegable, marca opcionalmente «Cambiar también nombre y wake words al personaje» y pulsa «⚡ Activar personaje» o «▶ Probar»."
        ),
        action_key="tab_voice",
        action_label="Elegir voz de personaje →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cuáles motores de voz incluye el proyecto (8 motores) y cuáles funcionan sin internet?",
        answer=(
            "• `rvc` (RVC v2 40 kHz + FAISS + ONNX, 100% offline): los 6 personajes icónicos reales en Español Latino y tus paquetes `.pth` + `.index` personalizados.\n"
            "• `kokoro` (Kokoro-82M ONNX 24 kHz, 100% offline CPU puro): calidad humana rival de Edge con los 6 packs de personajes y 54 voces base.\n"
            "• `piper` (100% offline, ultraligero CPU): voces entrenadas dedicadas (Cortana, Claude High, Ald, DaveFX, etc.).\n"
            "• `edge` (Microsoft Edge Neural, requiere internet): 50+ voces neuronales de toda Hispanoamérica con caída automática a voz local.\n"
            "• `elevenlabs` y `openai_tts` (opcionales *opt-in* por variable de entorno `JARVIS_ELEVENLABS_API_KEY` / `JARVIS_OPENAI_API_KEY`, compatibles con Fish Audio y Kokoro-FastAPI local).\n"
            "• `sapi` (voces nativas de Windows 11) y `clone` (Coqui XTTS-v2 opcional para GPU)."
        ),
        action_key="open_voices",
        action_label="Instalar / Probar Voces →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo clono mi propia voz en 1 segundo en un portátil sin PyTorch ni GPU?",
        answer=(
            "En la pestaña «Voz» pulsa «🎙 Clonar / Importar mi voz...»:\n"
            "1. Graba 12–15 segundos con «📖 Texto guiado (15 s)» o importa cualquier audio (`.wav`, `.mp3`, `.m4a`).\n"
            "2. Pulsa el botón principal «⚡ Clonar en Kokoro ONNX (1 s · Sin PyTorch)».\n"
            "El adaptador ONNX local analiza tu timbre, tono F0 y cadencia y genera tu voz `custom_<nombre>` de 24 kHz al instante sin instalar gigabytes de PyTorch."
        ),
        action_key="open_clone",
        action_label="Abrir Clonador de Voz →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Por qué se demora en activarse con mi voz, se activa con ruido de fondo o ignora mis comandos?",
        answer=(
            "• **Filtro rápido Voice ID antes de Whisper (`5 ms` vs `4500 ms`):** ahora el verificador de voz descarta TV o voces ajenas en **5 ms** *antes* de ejecutar Whisper, acelerando enormemente la respuesta cuando sí hablas tú.\n"
            "• **Sin alucinaciones de alias (ej. `'joyeuse'`):** el prompt interno de Whisper solo usa el nombre actual del asistente y descarta cualquier alias repetido como si fuera un comando.\n"
            "• **Calibración consistente entre wake word y comando:** si tus muestras de voz tienen ruido o mucha distancia, borra y vuelve a registrar 2–3 muestras limpias en la pestaña **Voz → Voice ID** (umbral recomendado: `0.72–0.80`).\n"
            "• **Cancelar detiene también la respuesta pendiente:** si pulsas `ctrl+alt+c` o `ctrl+alt+p`, la respuesta que Ollama estaba generando se descarta y no habla después."
        ),
        action_key="tab_voice",
        action_label="Ajustar Voice ID →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo hago para que solo obedezca a MI voz y no a otras personas o videos (Voice ID)?",
        answer=(
            "En la pestaña «Voz» baja hasta la tarjeta «Verificación de hablante (Voice ID local)»:\n"
            "1. Pulsa «🎙 Registrar mi huella de voz (5 s)» y habla con normalidad.\n"
            "2. Activa el interruptor «Exigir mi huella de voz».\n"
            "Utiliza análisis espectral NumPy/SciPy 100% local (0 MB de descarga y cero envío de audio a internet)."
        ),
        action_key="tab_voice",
        action_label="Configurar Voice ID →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo silencio todos los sonidos rápidamente si estoy en clase o en una reunión?",
        answer=(
            "Pulsa el botón «🔔 Audio» en la barra superior para pasarlo a «🔇 Silencio», o desactiva «Leer respuestas en voz alta» debajo del chat.\n"
            "En Modo Silencio el asistente sigue respondiendo por texto y ejecutando tus órdenes sin emitir voz, tonos ni latido de pensamiento."
        ),
        action_key=None,
        action_label=None,
    ),

    # --- VISUALIZADOR Y DISEÑO ---
    QAEntry(
        category="Visualizador y Diseño",
        question="¿Qué modelos matemáticos incluye el fondo animado y cómo cambio también el logo con ellos?",
        answer=(
            "En la pestaña «Tema → Fondo Neural y Logo Dinámico» tienes 18 opciones (17 modelos activos + Desactivado). "
            "El modelo que elijas se aplica TANTO al fondo animado audio-reactivo COMO al logo oficial (cabecera, barra de tareas, bandeja del sistema y acceso directo del Escritorio), adoptando tu paleta de colores:\n"
            "• Matriz Neural Jarvis / Ultron (Avengers) · Mandala Estrella Clásico (12 Puntas) · Caleidoscopio Sagrado D10\n"
            "• Núcleo de Partículas 3D (OpenUltron) · Reactor Arc (Turbinas y Bobinas) · Hipercubo 4D (Teseracto Giratorio)\n"
            "• Atractor Caótico de Lorenz 3D · Armonógrafo de Lissajous · Epiciclos de Fourier y Espirógrafo\n"
            "• Toroide Hiperbólico 4D (Clifford) · Espiral Áurea de Fibonacci (Phi) · Cimática de Chladni\n"
            "• Merkaba 3D y Flor de la Vida · Fractal Triángulo de Sierpinski · Rosa Polar de Maurer\n"
            "• Orbitales Cuánticos (Modelo Atómico) · Banda de Möbius 3D (Infinito) · Desactivado (0% CPU).\n"
            "También puedes cambiarlos escribiendo: `modo reactor`, `modo teseracto`, `modo sierpinski`, `modo orbital`, `modo mobius`, `modo clasico`, `modo lorenz`, etc."
        ),
        action_key="tab_theme",
        action_label="Elegir modelo matemático →",
    ),
    QAEntry(
        category="Visualizador y Diseño",
        question="¿Cómo dejo SOLO el fondo animado sin que salten las burbujas de texto cuando escribo o hablo?",
        answer=(
            "1. Pulsa «👁 Ocultar chat» en la barra sobre el cuadro de texto para desvanecer la conversación.\n"
            "2. En la pestaña «Tema → Fondo Neural Animado» deja activado el interruptor «Mantener solo el fondo al escribir o hablar».\n"
            "Así podrás seguir escribiendo o conversando por voz viendo únicamente el Mandala reaccionar a tu voz y a la respuesta, mientras el historial se guarda silenciosamente para cuando pulses «✦ Mostrar chat»."
        ),
        action_key="tab_theme",
        action_label="Ajustar Modo Solo Fondo →",
    ),
    QAEntry(
        category="Visualizador y Diseño",
        question="¿Cómo cambio los colores del asistente, del logo Jarvis/Ultron y la posición de las burbujas?",
        answer=(
            "En la pestaña «Tema»:\n"
            "• Elige un preset en «Paleta rápida» (Ámbar Jarvis, Carmesí Ultron, Azul Cobalto, Esmeralda, Violeta, Cian) o haz clic en cualquier cuadro de color para elegir un color HEX personalizado → pulsa «Aplicar y guardar tema».\n"
            "• El nuevo logo Matriz Neural Jarvis/Ultron de la barra superior, modales, bandeja del sistema, acceso directo y fondo matemático cambiará automáticamente a tu paleta.\n"
            "• En «Estilo de conversación» elige si prefieres mensajes apilados, tú a la derecha o la IA a la derecha."
        ),
        action_key="tab_theme",
        action_label="Personalizar Colores y Burbujas →",
    ),

    # --- ARCHIVOS, SPOTIFY, WEB Y APPS ---
    QAEntry(
        category="Archivos, Spotify, Web y Apps",
        question="¿Cómo envío capturas de pantalla, fotos, PDFs, Word, Excel o código al chat?",
        answer=(
            "Tienes 3 métodos directos:\n"
            "1. Pegar con `Ctrl+V`: toma un recorte en Windows (`Win+Shift+S`) y pulsa `Ctrl+V` directamente en la caja de texto.\n"
            "2. Arrastrar y soltar (*Drag & Drop*): arrastra cualquier imagen, PDF, `.docx`, `.xlsx`, `.py` o carpeta desde el Explorador de Windows hacia la ventana.\n"
            "3. Botones «🖼 Foto» (requiere modelo con visión como `qwen3-vl:4b` o `gemma4:e4b`) y «📎 Archivo»."
        ),
        action_key=None,
        action_label=None,
    ),
    QAEntry(
        category="Archivos, Spotify, Web y Apps",
        question="¿Cómo hago que controle Spotify, mis páginas web con sesión iniciada en Edge o WhatsApp?",
        answer=(
            "• Spotify: dile «Pon música en Spotify», «Siguiente canción», «Pausa la música» o enséñale tu playlist una vez diciendo «Recuerda que mi playlist de estudio en Spotify es https://open.spotify.com/playlist/...».\n"
            "• Microsoft Edge con tus cuentas: pulsa «🌐 Abrir Edge rápido (CDP)» en la pestaña «Sistema» (o desde el ícono de bandeja) e inicia sesión una sola vez en tu correo, campus o tiendas; el perfil persiste en `data/browser_profile`.\n"
            "• Programas de escritorio: dile «Abre SolidWorks», «Abre Calculadora», «Sube el volumen al 60%» o « Pon el brillo al 80%»."
        ),
        action_key="tab_sys",
        action_label="Ver herramientas de Sistema →",
    ),
    QAEntry(
        category="Archivos, Spotify, Web y Apps",
        question="¿Cómo uso la cámara web de forma privada o pido el Resumen Matutino (clima + noticias + agenda)?",
        answer=(
            "• Cámara web 100% local: si tienes un modelo con visión activo, dile «Mira por mi cámara web y dime qué tengo en la mano». La captura se procesa en RAM local y se borra al instante.\n"
            "• Resumen Matutino sin API keys: abre «📋 Recetas» arriba → «☀ Resumen Matutino Local», o pregúntale directamente «¿Qué clima hace hoy en Bogotá?» / «Dame los titulares de tecnología»."
        ),
        action_key="open_recipes",
        action_label="Abrir Recetas en 1 Clic →",
    ),

    # --- GEMS, SKILLS Y AUTOMATIZACIÓN ---
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Qué son las 'Gems' y cómo creo personalidades o expertos a mi medida?",
        answer=(
            "Las Gems cambian el rol especializado del asistente (por ejemplo: *Tutor de Ingeniería Mecánica*, *Revisor de Código Python*, *Traductor Técnico* o *Asistente Conciso*).\n"
            "En la pestaña «Skills → Gem / Personalidad activa» puedes elegir una al vuelo o pulsar «✦ Gestionar Gems (Crear / Editar / Borrar)» para diseñar las tuyas."
        ),
        action_key="open_gems",
        action_label="Gestionar mis Gems →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Qué son las 'Skills' (SKILL.md) y cómo verifico que una Skill descargada sea segura?",
        answer=(
            "Las Skills son guías modulares (`SKILL.md`) en `data/skills/` que enseñan procedimientos expertos al asistente sin inflar su memoria base.\n"
            "En la pestaña «Skills» puedes activarlas con doble clic, importar nuevas o pulsar «🛡 Auditar» para que el escáner de seguridad local detecte intentos de descarga remota, robo de `.env` o inyección de prompts."
        ),
        action_key="tab_skills",
        action_label="Ir a pestaña Skills →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Cómo programo tareas automáticas 24/7 (ej. todos los días a las 7:30 AM o cada 30 min) y recordatorios?",
        answer=(
            "• Recordatorios rápidos por voz o chat: dile «Recuérdame en 20 minutos revisar el horno» o «Recuérdame a las 16:30 enviar el informe».\n"
            "• Tareas recurrentes Cron 24/7: en la pestaña «Sistema» abre «⏰ Tareas Programadas 24/7 (Cron)» y usa horarios como `daily:07:30` o `interval:45m`."
        ),
        action_key="open_scheduler",
        action_label="Programar Tareas 24/7 →",
    ),

    # --- MODO PILOTO Y SEGURIDAD ---
    QAEntry(
        category="Modo Piloto y Seguridad",
        question="¿Cómo detengo al asistente al instante si está moviendo el ratón o hablando?",
        answer=(
            "Tienes 4 frenos de emergencia inmediatos:\n"
            "1. Pulsa la tecla `Esc` dos veces seguidas (`Esc×2`) durante el Modo Piloto.\n"
            "2. Mueve físicamente tu ratón hacia cualquier esquina para retomar el control.\n"
            "3. Pulsa el botón rojo «■ Cancelar» en el chat (o desde el ícono de la bandeja del sistema).\n"
            "4. Usa el atajo global de cancelación (configurable en «Sistema → Atajos globales»)."
        ),
        action_key="open_privacy",
        action_label="Permisos de Modo Piloto →",
    ),
    QAEntry(
        category="Modo Piloto y Seguridad",
        question="¿El asistente envía telemetría o mis datos personales a algún servidor?",
        answer=(
            "NO. Tiene 0% de telemetría externa garantizada en código (`EXTERNAL_TELEMETRY_ENABLED = False`).\n"
            "• Tus trazas, historial, voz, huella vocal (Voice ID) y documentos quedan únicamente en la carpeta `data/` de tu PC.\n"
            "• Redacta automáticamente contraseñas, tokens API, tarjetas (algoritmo de Luhn) y códigos OTP antes de guardar logs.\n"
            "• Si tienes abierta una ventana de banco o gestor de contraseñas (Bitwarden, 1Password, KeePass), bloquea capturas y tecleo.\n"
            "• Desde «🔒 Privacidad, Permisos y Conectores» tú decides con interruptores ON/OFF qué herramientas puede usar."
        ),
        action_key="open_privacy",
        action_label="Abrir Centro de Privacidad →",
    ),

    # --- MEMORIA, RAG Y RUTINAS ---
    QAEntry(
        category="Memoria, RAG y Rutinas",
        question="¿Cómo hago que lea y recuerde mis PDFs, Word, libros o carpetas de código (RAG Local)?",
        answer=(
            "Abre «📚 Base de Conocimiento Local (RAG FTS5)» en la pestaña «Skills» o «Sistema».\n"
            "Pulsa «＋ Indexar archivo(s)» o «📁 Indexar carpeta». Todo se indexa localmente en `data/knowledge.db` con SQLite FTS5 "
            "(sin subir nada a la nube y excluyendo archivos `.env` o claves privadas). Luego pregúntale sobre tus documentos y te responderá con citas exactas."
        ),
        action_key="open_kb",
        action_label="Abrir Base de Conocimiento →",
    ),
    QAEntry(
        category="Memoria, RAG y Rutinas",
        question="¿Cómo creo Rutinas rápidas con varias frases o Macros sin esperar al modelo?",
        answer=(
            "Abre «⚡ Gestionar Rutinas por Voz» en la pestaña «Skills»:\n"
            "• Escribe todas las frases equivalentes que quieras (una por línea, ej. `modo diseño`, `abre trabajo`, `activa la mark 3`).\n"
            "• Añade pasos instantáneos (`open_app:SolidWorks`, `open_url:https://...`, `wait:1.5`, `hotkey:ctrl+t`, `type:texto`, `release_vram`).\n"
            "Se ejecutan en menos de 0.5 segundos sin consumir CPU/GPU en el modelo."
        ),
        action_key="open_routines",
        action_label="Abrir Gestor de Rutinas →",
    ),
    QAEntry(
        category="Memoria, RAG y Rutinas",
        question="¿Cómo le enseño gustos, enlaces o corrijo datos viejos en su memoria permanente?",
        answer=(
            "Solo díselo naturalmente en el chat o por voz:\n"
            "• «Recuerda que mi playlist favorita es https://open.spotify.com/...»\n"
            "• «Recuerda que vivo en Bogotá» (si antes habías dicho otra ciudad, reemplaza automáticamente el dato antiguo).\n"
            "• «Olvida mi playlist anterior» para borrar un recuerdo, o edítalos visualmente en «🧠 Gestionar Memoria y Playbooks»."
        ),
        action_key="open_memory",
        action_label="Abrir Memoria y Playbooks →",
    ),

    # --- INGENIERÍA, CÓDIGO Y API LOCAL ---
    QAEntry(
        category="Ingeniería, Código y API Local",
        question="¿Puede hacer cálculos exactos de ingeniería, convertir unidades (psi a MPa, in a mm) y revisar Git?",
        answer=(
            "¡Sí! Cuenta con herramientas deterministas exactas (sin errores aritméticos del LLM):\n"
            "• Calculadora científica AST (`calc_math`): soporta `sin`, `cos`, `sind`, `cosd`, `sqrt`, `cbrt`, `log`, `pi`, `g0`, potencias (ej. «Calcula 245 * sind(35) + sqrt(18.4^2 + 9.2^2)»).\n"
            "• Conversor físico (`convert_units`): convierte presión (`psi`, `MPa`, `bar`, `kPa`), longitud (`mm`, `in`, `ft`), par/fuerza (`N`, `lbf`), potencia (`kW`, `hp`) y temperatura (`°C`, `°F`, `K`).\n"
            "• Git local (`git_repo_status`): consulta rama, cambios y últimos commits de tus proyectos."
        ),
        action_key=None,
        action_label=None,
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo mejoro la naturalidad y quito el siseo o pérdida de letras finales en Kokoro y en los personajes?",
        answer=(
            "• **Kokoro FP16/FP32 en lugar de INT8:** el motor detecta automáticamente `models/kokoro/kokoro-v1.0.fp16.onnx` o `kokoro-v1.0.onnx` si están presentes, eliminando el siseo de cuantización del archivo ligero `int8`.\n"
            "• **Protección de la última letra (`+110 ms` de cola silenciosa):** `LocalTTS._play_pcm24k()` añade un margen silencioso al final de cada frase para que el controlador de audio de Windows nunca recorte la `'s'`, `'r'` o `'n'` final.\n"
            "• **Masterización cálida sin resonancias metálicas:** se quitaron los filtros *comb* y realces de agudos (`3–3.6 kHz`) que amplificaban las eses y se dejó una banda limpia de `65 Hz – 9.6 kHz`.\n"
            "• **Modelos RVC v2 preentrenados con GAN vs adaptaciones locales:** los modelos RVC entrenados con discriminador GAN (Ultrón, Cortana, Jarvis) suenan mucho más limpios y fieles que los adaptados sin GPU. Si alguna voz no te convence, puedes importar un `.zip`/`.pth` GAN desde **Opción 3: Modelo RVC v2** o usar `piper` (`es_MX-cortana-19669-epoch-high` / `es_MX-claude-high`) para respuesta instantánea en CPU."
        ),
        action_key="tab_voice",
        action_label="Abrir Voces →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Qué hago si una voz RVC v2 se oye con ruido de fondo, se demora en portátil CPU o hace pausas largas en comas?",
        answer=(
            "El motor RVC v2 ahora incluye limpieza automática de estudio:\n"
            "• **Compuerta de ruido y filtro anti-siseo (`70 Hz – 10.5 kHz`):** apaga el ruido de fondo entre palabras (SNR de 47–53 dB en Viernes y Cortana).\n"
            "• **Recorte de pausas largas en comas (máx. `0.16 s`) y protección de consonantes finales (`'s'`, `'r'`, `'n'`):** evita esperas eternas en signos de puntuación y protege la última letra de cada palabra.\n"
            "• **Velocidad en portátil CPU vs GPU:** RVC v2 tarda ~4–6 s por frase en CPU (`<0.1 s` en RTX 5070). Si quieres respuesta instantánea en un portátil sin GPU, cambia el motor a `piper` (ej. `es_MX-cortana-19669-epoch-high`, `0.15 s` y cero ruido)."
        ),
        action_key="tab_voice",
        action_label="Ajustar Motor de Voz →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Por qué cuando elijo `elevenlabs`, `openai_tts` o `edge` se escucha la voz anterior (respaldo local)?",
        answer=(
            "Si un motor de voz online no responde o le falta su clave de acceso, el asistente cae automáticamente a tu voz local para no dejarte en silencio (ahora muestra el aviso exacto en la consola inferior).\n"
            "• **`elevenlabs` / `openai_tts`:** requieren que configures tu clave API en Windows (no se guarda en `config.yaml` por seguridad):\n"
            "  - `setx JARVIS_ELEVENLABS_API_KEY \"tu_clave\"` (para ElevenLabs)\n"
            "  - `setx JARVIS_OPENAI_API_KEY \"tu_clave\"` (para OpenAI-TTS)\n"
            "  Luego reinicia el asistente para que Windows cargue la variable.\n"
            "• **Alternativa local gratis sin clave para `openai_tts`:** apunta `openai_tts_base_url` en `config.yaml` a un servidor local compatible con `/audio/speech` (ej. Kokoro-FastAPI `http://127.0.0.1:8880/v1`, AllTalk o Fish Audio local).\n"
            "• **Tiempo de espera (`online_timeout_sec`):** se amplió a `30 s` para ElevenLabs / OpenAI-TTS y mínimo `18 s` para Edge Neural."
        ),
        action_key="tab_voice",
        action_label="Configurar Voces →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo funcionan las voces RVC v2 de los actores reales (Ultrón, Jarvis, Viernes, Cortana, CIRC, E.D.I.T.H.) y cómo importo otras?",
        answer=(
            "El motor `rvc` (100% local en PyTorch + ONNX Runtime + FAISS) genera la prosodia nativa en español latino con Kokoro/Piper "
            "y convierte el tracto vocal al timbre real de cada actor en 40 kHz sin internet:\n"
            "• Ultrón (Moisés Palacios), Jarvis (Milton Wolch), Viernes (Cony Madera), Cortana/Joyeuse (Erica Edwards · Piper 19,669 ep), CIRC (Claudia Garzón) y E.D.I.T.H. (Claudia Beck · VisionQuest).\n"
            "• Para importar cualquier otro personaje RVC v2 descargado de Hugging Face o Weights (.zip o .pth + .index), abre «🎙 Clonar / Importar mi voz...» → pestaña «Opción 3: Modelo RVC v2»."
        ),
        action_key="tab_voice",
        action_label="Abrir Voces RVC v2 →",
    ),
    QAEntry(
        category="Ingeniería, Código y API Local",
        question="¿Para qué sirve conectar el teléfono al asistente y cómo se usa en el día a día?",
        answer=(
            "Conectar tu teléfono convierte el navegador de tu celular en un **HUD Móvil privado** para controlar tu PC desde la cama, otra habitación o fuera de casa — sin instalar APKs ni pasar por la nube:\n"
            "• Hablar o escribirle órdenes al asistente (ej. abrir apps, poner música, revisar archivos, preguntarle sobre tus PDFs).\n"
            "• Ver sus respuestas en tiempo real y escucharlas por tu teléfono.\n"
            "• Cambiar entre distintas instancias o PCs (ej. Portátil vs Escritorio RTX 5070) desde el botón `⇄ Instancias`.\n"
            "Pasos rápidos:\n"
            "1. En tu PC ve a «Sistema → 📱 Vincular mi teléfono (HUD Móvil con clave)...» → «🔑 Generar clave y activar HUD Móvil».\n"
            "2. Abre el enlace `http://<IP>:8765/hud?key=...` en Chrome (Android) o Safari (iOS) en la misma red Wi-Fi (o con **Tailscale** si estás fuera de casa).\n"
            "3. (Opcional) Toca Menú / Compartir → «Añadir a pantalla de inicio» para dejarlo como una app.\n"
            "4. Para revocar el acceso en 1 clic pulsa «🔒 Desvincular todos los teléfonos»."
        ),
        action_key="tab_sys",
        action_label="Abrir Vincular Teléfono →",
    ),
    QAEntry(
        category="Ingeniería, Código y API Local",
        question="¿Cómo vinculo mi teléfono a DIFERENTES instancias o PCs de mi asistente local?",
        answer=(
            "Soporta tanto múltiples PCs (ej. Portátil + Escritorio RTX 5070) como múltiples instancias simultáneas en el mismo PC:\n"
            "1. Distintos PCs (Wi-Fi o Tailscale): en cada PC ve a «Sistema → 📱 Vincular mi teléfono... → 🔑 Generar clave». Abre el enlace de cada PC en tu móvil: el HUD Móvil guarda automáticamente la clave de cada IP:puerto.\n"
            "2. Varias instancias simultáneas en el MISMO PC (ej. Jarvis en `:8765` y Cortana en `:8766`): copia `config.yaml` a `config_cortana.yaml`, cambia `api_server.port: 8766` e `identity.name: Cortana`, y ejecútala con `.\\.venv\\Scripts\\python.exe run_jarvis.py --chat --config config_cortana.yaml` (cada puerto usa su propia clave `data/phone_pair_<puerto>.key`).\n"
            "3. Cambiar en 1 toque en el celular: arriba en `/hud` toca «⇄ Instancias», pega los enlaces de tus instancias y cambia entre ellas en 1 toque (o usa «Añadir a pantalla de inicio» en Chrome/Safari para tener íconos separados)."
        ),
        action_key="tab_sys",
        action_label="Vincular instancias →",
    ),
    QAEntry(
        category="Ingeniería, Código y API Local",
        question="¿Cómo vinculo mi teléfono para usar el HUD Móvil privado en mi Wi-Fi o Tailscale?",
        answer=(
            "En la pestaña «Sistema → Servidor API local» pulsa «📱 Vincular mi teléfono (HUD Móvil con clave)...» → «🔑 Generar clave y activar HUD Móvil».\n"
            "• Crea una clave criptográfica local de 256 bits (`data/phone_pair_<puerto>.key`) y copia un enlace privado `http://<TU_IP>:8765/hud?key=...` para abrirlo en el navegador de tu teléfono sin instalar APKs ni pasar por servidores en la nube.\n"
            "• Pulsa «🔒 Desvincular todos los teléfonos» cuando quieras revocar el acceso al instante."
        ),
        action_key="tab_sys",
        action_label="Vincular teléfono →",
    ),

    # --- SOLUCIÓN DE ERRORES ---
    QAEntry(
        category="Solución de Errores",
        question="Aparece 'Ollama OFF' o el asistente tarda mucho en responder, ¿qué hago?",
        answer=(
            "1. Abre «🩺 Diagnóstico del sistema (Doctor)» en la pestaña «Sistema» para ver en 2 segundos qué componente falla.\n"
            "2. Si estás en un portátil sin GPU NVIDIA, aplica el perfil «💻 Portátil CPU» en la pestaña «Modelo», verifica que `think` esté apagado y usa `qwen3:1.7b` o `gemma4:e2b`.\n"
            "3. Compara la velocidad real de tus modelos en «⚡ Benchmark local»."
        ),
        action_key="open_doctor",
        action_label="Ejecutar Diagnóstico (Doctor) →",
    ),
    QAEntry(
        category="Solución de Errores",
        question="El micrófono no me escucha bien o un atajo global dice 'en uso por otra app', ¿cómo lo arreglo?",
        answer=(
            "• Micrófono: ve a la pestaña «Voz → Dispositivos de audio», selecciona explícitamente tu micrófono en vez de 'Predeterminado' y pulsa «Aplicar y guardar voz».\n"
            "• Atajo ocupado: si otra app de Windows ya registró `Ctrl+Alt+C` o `Ctrl+Espacio`, ve a «Sistema → Atajos globales de teclado», cámbialo por ejemplo a `ctrl+shift+space` o `alt+x` y pulsa «Guardar atajos»."
        ),
        action_key="tab_sys",
        action_label="Ajustar Atajos y Sistema →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo funcionan Silero VAD, Barge-in (interrumpir por voz), el Nivelador RMS y la API Realtime WebSocket?",
        answer=(
            "Inspirados en `huggingface/speech-to-speech`, funcionan 100% local con 0 dependencias extra y 0 MB de VRAM:\n"
            "• **Silero VAD v6 ONNX**: reutiliza el modelo incluido en `faster-whisper` (~1 ms/ventana) para ignorar ventiladores/clics y cerrar órdenes cortas más rápido.\n"
            "• **Barge-in (interrupción por voz)**: si hablas mientras el asistente responde, se calla al instante y captura tu nueva orden sin perder las primeras sílabas. Exige 380 ms de voz sostenida y adapta el umbral según el volumen de salida para que los altavoces o una tos no lo corten.\n"
            "• **Nivelador RMS (-16 dBFS)**: iguala el volumen entre RVC v2, Kokoro, Piper y Edge con limitador suave (-1 dBFS).\n"
            "• **API OpenAI Realtime local (`ws://127.0.0.1:8765/v1/realtime`)**: permite conectar clientes compatibles con la Realtime API de OpenAI directamente a tu PC con métricas de latencia por turno (`stt`, `llm_ttft`, `tts_ttfa`, `e2e`)."
        ),
        action_key="tab_voice",
        action_label="Abrir ajustes de Voz →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Por qué una skill (ej. Canva o Figma) no crea diseños o no ejecuta acciones por sí sola?",
        answer=(
            "Una **Skill (`SKILL.md`)** es solo una **guía de instrucciones** en texto; **NO** trae la conexión a la cuenta del servicio. "
            "Para que el asistente cree/edite archivos reales en Canva, Figma o Google Workspace, necesita que el **servidor MCP** de ese servicio esté conectado y autenticado.\n"
            "• **Fichas automáticas en 1 clic:** abre **Skills → Gestionar MCP → Conectar MCP (Fichas)**. Cada plugin/skill instalado (incluyendo **Meshy**, **Canva**, **Figma**, **Gemini API Docs**, o cualquier skill nuevo que añadas luego) aparece automáticamente como su propia ficha con su botón de conexión, API key o guía oficial.\n"
            "• **Node.js LTS (opcional):** solo hace falta para MCPs que usan `npx` (como Canva, Figma, Notion, GitHub o Playwright). Otros como **Meshy**, **Gemini API Docs**, **Fetch Web** o **SQLite** funcionan sin Node.js. Puedes instalar Node.js como opción en el instalador o en 1 clic desde la ventana de MCP.\n"
            "• **Archivo de configuración:** `mcp_config.json` en la carpeta del proyecto (o heredado de `~/.gemini/config/mcp_config.json`).\n"
            "• **Importante:** en la barra superior del chat puedes ver cuántos servidores MCP están activos (`• 0 MCP` = ninguno conectado)."
        ),
        action_key="open_mcp",
        action_label="Abrir Skills y MCP →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Qué skills instaladas necesitan conectar un servidor MCP o API externa para funcionar al 100%?",
        answer=(
            "De tus **130 skills únicas**, estas son las que **requieren MCP o clave/cuenta externa** para ejecutar acciones reales:\n"
            "• **Canva (`plugin:canva`, 15 skills):** `canva-agent-guide`, `canva-create-flyer`, `canva-edit-design`, `canva-autofill`, `canva-brand-check`, `canva-bulk-create`, `canva-instagram-post`, `canva-product-ad`, `canva-resize-for-social-media`, `canva-social-media-campaign`, `canva-template-autofill-setup`, `canva-thumbnail-maker`, `canva-design-feedback`, `canva-implement-feedback`, `canva-cli`.\n"
            "• **Figma (`plugin:figma`, 20 skills):** `figma-use`, `figma-generate-design`, `figma-design-to-code`, `figma-generate-diagram`, `figma-generate-library`, `figma-create-new-file`, `figma-code-connect`, `figma-code-workflows`, `figma-shaders`, `figma-spec`, `figma-swiftui`, `figma-3d-transforms`, `figma-implement-motion`, `figma-use-figjam`, `figma-use-motion`, `figma-use-slides`, `figma-weave-workflows`, `figma-generative-plugins`, etc.\n"
            "• **Google Workspace (6 skills):** `gmail`, `gcalendar`, `gdocs`, `gdrive`, `gsheets`, `gslides`.\n"
            "• **Gemini API (`plugin:gemini-api`, 6 skills):** `gemini-api-dev`, `gemini-api-cli`, `gemini-embeddings-rag`, `gemini-live-api-dev`, `gemini-omni-flash-api`, `genie-4-live-world`.\n"
            "• **Meshy (`plugin:meshy`, 1 skill):** `meshy` (generación 3D).\n\n"
            "**Las demás funcionan sin MCP** (APIs públicas científicas como `chembl`, `pubmed`, `openalex`, `uniprot`, `pdb`, `alphafold`, `clinical-trials`, `android-cli` local y las guías internas `antigravity:builtin` / `local`)."
        ),
        action_key="tab_skills",
        action_label="Ver lista de Skills →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Cómo conecto el MCP de Canva paso a paso?",
        answer=(
            "Canva ofrece un **servidor MCP oficial remoto** (`https://mcp.canva.com/mcp`) con inicio de sesión OAuth en tu navegador:\n"
            "1. Abre **Skills → Gestionar MCP** (o crea/edita `mcp_config.json` en la carpeta del proyecto).\n"
            "2. Añade esta entrada (requiere **Node.js / npx** instalado):\n"
            "   `{\"mcpServers\": {\"canva\": {\"command\": \"npx\", \"args\": [\"-y\", \"mcp-remote\", \"https://mcp.canva.com/mcp\"]}}}`\n"
            "3. Guarda y pulsa **Recargar MCP** (`mcp_reload_servers`). La primera vez se abrirá el navegador para autorizar tu cuenta de Canva.\n"
            "4. Verifica que la barra del chat cambie de `0 MCP` a `1 MCP` (o pregunta `qué servidores MCP tienes`).\n"
            "5. *Alternativa sin MCP:* si solo usas Canva ocasionalmente, puedes pedir «abre Canva» y el asistente abrirá tu app de escritorio o navegador."
        ),
        action_key="open_mcp",
        action_label="Conectar Canva MCP →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Cómo conecto el MCP de Figma paso a paso?",
        answer=(
            "Figma ofrece un servidor MCP oficial remoto (`https://mcp.figma.com/mcp`) o local desde Figma Desktop:\n"
            "1. En `mcp_config.json` (o **Skills → Gestionar MCP**) añade:\n"
            "   `{\"mcpServers\": {\"figma\": {\"command\": \"npx\", \"args\": [\"-y\", \"mcp-remote\", \"https://mcp.figma.com/mcp\"]}}}`\n"
            "   *(Si prefieres el servidor local de Figma Desktop: activa **Dev Mode → Enable MCP server** en Figma Desktop y apunta a `http://127.0.0.1:3845/mcp`.)*\n"
            "2. Guarda y pulsa **Recargar MCP**.\n"
            "3. Autoriza tu cuenta de Figma en el navegador cuando te lo pida.\n"
            "4. Desde ese momento las 20 skills de Figma (`figma-generate-design`, `figma-design-to-code`, etc.) tendrán sus herramientas `mcp_figma_*` activas."
        ),
        action_key="open_mcp",
        action_label="Conectar Figma MCP →",
    ),
    QAEntry(
        category="Gems, Skills y Automatización",
        question="¿Cómo conecto Google Workspace (Gmail, Calendar, Docs, Drive, Sheets, Slides), Gemini API y Meshy?",
        answer=(
            "• **Google Workspace (Gmail / Calendar / Docs / Drive / Sheets / Slides):**\n"
            "  Configura un servidor MCP de Google Workspace (ej. `@modelcontextprotocol` / comunidad en Node/Python con tu OAuth `client_secret.json` de Google Cloud Console) dentro de `mcp_config.json`, o usa la alternativa **100% local sin OAuth** que ya incluye el asistente: **Privacidad → Calendario `.ics`**.\n"
            "• **Gemini API (`plugin:gemini-api`, 6 skills):**\n"
            "  Crea una clave en Google AI Studio y guárdala en Windows (nunca en `config.yaml`):\n"
            "  `setx GEMINI_API_KEY \"tu_clave\"` (reinicia el asistente).\n"
            "  Opcionalmente añade el MCP de documentación en `mcp_config.json` si quieres consulta viva de docs.\n"
            "• **Meshy (`plugin:meshy`):**\n"
            "  Guarda tu clave en Windows (`setx MESHY_API_KEY \"tu_clave\"`) y conecta su servidor MCP si usas generación 3D desde el chat."
        ),
        action_key="open_mcp",
        action_label="Abrir Skills y MCP →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="El asistente no reconoce bien mi voz o confunde mi wake word con otras palabras, ¿cómo lo calibro?",
        answer=(
            "1. Ve a **Voz → Verificación de voz (Voice ID · CAM++)** y pulsa **«🎙 Calibración Guiada (Guion + Wake)...»**.\n"
            "2. Descarga en 1 clic el motor neural **CAM++ ONNX (28 MB, 0.68% EER, 0 MB VRAM)**.\n"
            "3. **Paso 1:** lee las 3 frases preescritas en español (cubre todos los fonemas y calibra tu umbral automáticamente).\n"
            "4. **Paso 2:** pronuncia tu wake word 4 veces; esto crea tus **plantillas acústicas personales (Subsequence DTW)** para que te reconozca incluso si Whisper escribe otra palabra.\n"
            "5. En **Reconocimiento de voz (STT · Whisper)**, cambia *Modelo Wake Word* de `tiny` a **`base`** o **`small`** y añade tus palabras frecuentes en **Hotwords** (ej. `SolidWorks, AliExpress, AC/DC`)."
        ),
        action_key="tab_voice",
        action_label="Abrir Calibración Guiada →",
    ),
)

QA_CATEGORIES: tuple[str, ...] = (
    "Todas",
    "Primeros pasos",
    "Modelos e Inferencia",
    "Portátil vs RTX 5070",
    "Voz y Clonación",
    "Visualizador y Diseño",
    "Archivos, Spotify, Web y Apps",
    "Gems, Skills y Automatización",
    "Modo Piloto y Seguridad",
    "Memoria, RAG y Rutinas",
    "Ingeniería, Código y API Local",
    "Solución de Errores",
)
