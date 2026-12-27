"""Centro interactivo de Ayuda y Preguntas Frecuentes (Q&A) para usuarios de todos los niveles.

Responde de forma clara y cotidiana dudas reales sobre motores de inferencia, modelos para portátil CPU
vs RTX 5070, voces offline vs Edge, clonación, Mandala/Caleidoscopio, Modo Piloto, RAG local, rutinas y privacidad.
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
    QAEntry(
        category="Primeros pasos",
        question="¿Cómo hablo con el asistente por voz en cualquier momento (24/7)?",
        answer=(
            "Tienes 3 formas instantáneas:\n"
            "1. Por palabra de activación: di su nombre (por defecto «Jarvis», o el nombre que le pongas en la pestaña Voz, ej. «Viernes, abre Spotify»).\n"
            "2. Por atajo global desde cualquier programa: pulsa Ctrl+Espacio (personalizable en Sistema → Atajos globales).\n"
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
            "El asistente actualiza al instante su identidad, ventana, ícono de bandeja y autoconciencia."
        ),
        action_key="tab_voice",
        action_label="Cambiar nombre ahora →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Qué diferencia hay entre el modo 'local', 'hybrid' y 'openai_compat' en Motor de Inferencia?",
        answer=(
            "• `local` (Recomendado por privacidad): usa 100% Ollama en tu propio PC sin internet ni claves API.\n"
            "• `hybrid`: conecta un servidor compatible con OpenAI (como LM Studio, llama.cpp, vLLM, o APIs gratuitas como NVIDIA NIM / OpenRouter) "
            "y si falla el internet o se acaba la cuota gratuita, cae AUTOMÁTICAMENTE a tu modelo local de Ollama sin interrumpirte.\n"
            "• `openai_compat`: usa directamente el servidor OpenAI-compatible configurado.\n"
            "Nota de seguridad: jamás guardamos tu API key en `config.yaml`; solo indicas el NOMBRE de la variable de entorno (ej. `JARVIS_OPENAI_API_KEY`)."
        ),
        action_key="tab_model",
        action_label="Configurar Motor de Inferencia →",
    ),
    QAEntry(
        category="Modelos e Inferencia",
        question="¿Para qué sirve el 'Smart Router local (rápido / pesado / visión)'?",
        answer=(
            " Si tienes varios modelos instalados en Ollama, el Smart Router elige automáticamente el ideal para cada mensaje:\n"
            "• Modelo Rápido (ej. `qwen3:1.7b` o `gemma4:e2b`): responde al instante saludos y órdenes cortas.\n"
            "• Modelo Pesado (ej. `gemma4:e4b` o `gemma4:12b`): se activa cuando pides código complejo, ingeniería o investigación profunda.\n"
            "• Modelo Visión (ej. `qwen3-vl:4b` o `gemma4:e4b`): se activa cuando adjuntas imágenes, lees la pantalla o usas la cámara web."
        ),
        action_key="tab_model",
        action_label="Ver Smart Router →",
    ),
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
        question="¿Cómo libero toda la memoria de video (0 MB VRAM) cuando voy a jugar?",
        answer=(
            "Pulsa el botón «⏻ VRAM» arriba en la barra superior, o simplemente dile por voz: «Modo juego» / «Voy a jugar» / «Libera la VRAM».\n"
            "Descarga de inmediato todos los modelos de la tarjeta gráfica dejando 0 MB ocupados sin cerrar el asistente."
        ),
        action_key="open_vram",
        action_label="Gestionar VRAM →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cuáles voces funcionan 100% sin internet y suenan más humanas?",
        answer=(
            "• `kokoro` (Kokoro-82M ONNX): la calidad más natural y expresiva 100% offline (`ef_dora`, `em_alex`, `em_santa`).\n"
            "• `piper`: voces neuronales ultraligeras ideales para CPU (`es_MX-claude-high`, `es_AR-daniela-high`, `es_ES-davefx-medium`, `es_MX-ald-medium`).\n"
            "• `sapi`: voces integradas de Windows 11 (cero peso extra).\n"
            "• `edge`: voces neuronales de Microsoft en la nube; suenan excelente pero requieren conexión a internet porque Microsoft las procesa en sus servidores."
        ),
        action_key="open_voices",
        action_label="Instalar / Probar Voces →",
    ),
    QAEntry(
        category="Voz y Clonación",
        question="¿Cómo clono mi propia voz o importo una voz personalizada?",
        answer=(
            "En la pestaña «Voz» pulsa «🎙 Clonar / Importar mi voz...». Tienes dos caminos:\n"
            "1. Importar un modelo Piper `.onnx` + `.onnx.json` (ultraligero, funciona en cualquier portátil CPU).\n"
            "2. Clonar con Coqui XTTS-v2 grabando de 12 a 20 segundos de voz limpia sin ruido de fondo (recomendado en PCs con GPU NVIDIA por el peso de PyTorch)."
        ),
        action_key="open_clone",
        action_label="Abrir Clonador de Voz →",
    ),
    QAEntry(
        category="Visualizador y Diseño",
        question="¿Cómo funciona el Mandala / Caleidoscopio de fondo y cómo oculto el chat para verlo mejor?",
        answer=(
            "El fondo del chat renderiza en tiempo real un modelo matemático inspirado en la matriz neural de Jarvis y Ultron en "
            "Avengers: Age of Ultron y en visualizadores circulares de audio:\n"
            "• Cambia automáticamente sus colores según tu paleta activa en la pestaña «Tema».\n"
            "• Respira suavemente en reposo, aumenta de tamaño cuando el asistente piensa y vibra al ritmo exacto de la voz y los sonidos.\n"
            "• Pulsa el botón «👁 Chat» en la barra sobre el cuadro de texto para ocultar o mostrar las burbujas con animación fluida de paneo y difuminado.\n"
            "• En la pestaña «Tema» puedes cambiar entre Mandala Jarvis/Ultron, Caleidoscopio, Núcleo de Partículas o Desactivado."
        ),
        action_key="tab_theme",
        action_label="Personalizar Mandala y Tema →",
    ),
    QAEntry(
        category="Modo Piloto y Seguridad",
        question="¿Cómo detengo al asistente al instante si está moviendo el ratón o hablando?",
        answer=(
            "Tienes 4 frenos de emergencia inmediatos:\n"
            "1. Pulsa la tecla `Esc` dos veces seguidas (`Esc×2`) durante el Modo Piloto.\n"
            "2. Mueve físicamente tu ratón para retomar el control.\n"
            "3. Pulsa el botón rojo «■ Cancelar» en el chat (o desde el ícono de la bandeja del sistema).\n"
            "4. Usa el atajo global de cancelación (por defecto `Ctrl+Alt+C`, configurable en «Sistema»)."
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
            "• Si tienes abierta una ventana de banco o gestor de contraseñas (Bitwarden, 1Password, KeePass), oculta automáticamente las capturas y bloquea el tecleo.\n"
            "• Desde «🔒 Privacidad, Permisos y Conectores» tú decides con interruptores ON/OFF qué herramientas puede usar."
        ),
        action_key="open_privacy",
        action_label="Abrir Centro de Privacidad →",
    ),
    QAEntry(
        category="Memoria, RAG y Rutinas",
        question="¿Cómo hago que lea y recuerde mis PDFs, Word, tesis o carpetas de código (RAG Local)?",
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
            "• Escribe todas las frases equivalentes que quieras (una por línea, ej. `modo estudio`, `voy a estudiar`, `hora de diseñar`).\n"
            "• Añade pasos instantáneos (`open_app:SolidWorks`, `open_url:https://...`, `wait:1.5`, `hotkey:ctrl+t`, `type:texto`, `release_vram`).\n"
            "Se ejecutan en menos de 0.5 segundos sin gastar CPU/GPU en el modelo."
        ),
        action_key="open_routines",
        action_label="Abrir Gestor de Rutinas →",
    ),
    QAEntry(
        category="Memoria, RAG y Rutinas",
        question="¿Cómo le enseño gustos, enlaces o corrijo datos viejos en su memoria?",
        answer=(
            "Solo díselo naturalmente en el chat o por voz:\n"
            "• «Recuerda que mi playlist favorita es https://open.spotify.com/...»\n"
            "• «Recuerda que vivo en Bogotá» (si antes habías dicho otra ciudad, reemplaza automáticamente el dato antiguo).\n"
            "• «Olvida mi playlist anterior» para borrar un recuerdo, o edítalos visualmente en «🧠 Gestionar Memoria y Playbooks»."
        ),
        action_key="open_memory",
        action_label="Abrir Memoria y Playbooks →",
    ),
    QAEntry(
        category="Solución de Errores",
        question="Aparece 'Ollama OFF' o el asistente tarda mucho en responder, ¿qué hago?",
        answer=(
            "1. Abre «🩺 Diagnóstico del sistema (Doctor)» en la pestaña «Sistema» para ver en 2 segundos qué falla.\n"
            "2. Si estás en un portátil sin GPU NVIDIA, aplica el perfil «💻 Portátil CPU» en la pestaña «Modelo» y usa `qwen3:1.7b` o `gemma4:e2b`.\n"
            "3. Puedes comparar la velocidad real (tokens/segundo y consumo en Wh) de tus modelos instalados en «⚡ Benchmark local»."
        ),
        action_key="open_doctor",
        action_label="Ejecutar Diagnóstico (Doctor) →",
    ),
)

QA_CATEGORIES: tuple[str, ...] = (
    "Todas",
    "Primeros pasos",
    "Modelos e Inferencia",
    "Portátil vs RTX 5070",
    "Voz y Clonación",
    "Visualizador y Diseño",
    "Modo Piloto y Seguridad",
    "Memoria, RAG y Rutinas",
    "Solución de Errores",
)
