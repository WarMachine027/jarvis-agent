# Asistente de IA Local — Asistente Personal 24/7 (100% Local para Windows 11)

Agente de voz y panel **Asistente de IA Local** completamente local para Windows 11 (preconfigurado por defecto con la identidad y palabra de activación **"Jarvis"**, personalizable al nombre que desees desde la pestaña **Voz**), impulsado por **Google Gemma 4** (u otro modelo abierto en Ollama), **openWakeWord**, **faster-whisper**, **Kokoro-82M / Piper / SAPI / Edge TTS**, **OCR nativo de Windows 11**, adjuntos multimodales (pegar fotos/archivos con `Ctrl+V`, *drag-and-drop* nativo Win32, imágenes, videos, PDF, Word, Excel, código) y control autónomo del sistema: apps de escritorio y Microsoft Store, juegos (`.url`/`.lnk`), Spotify local, WhatsApp Desktop, Microsoft Edge con sesiones persistentes, PowerShell, archivos recientes, Skills (`SKILL.md`) y servidores MCP.

**Sin APIs externas ni suscripciones obligatorias.**

---

## 🟢 ¿Nunca has usado GitHub ni comandos? Empieza aquí (100% Sin CMD, Sin PowerShell, Sin Git)

Si **no tienes GitHub Desktop**, **no sabes programar** o **no quieres tocar la consola negra**, tienes el **Instalador en 1 Clic (`.exe`)**:

### Opción más fácil — Instalador oficial en 1 clic (`.exe`, Recomendado)
1. **Descarga el instalador directo aquí:**  
   👉 **[⬇ Descargar Asistente_IA_Local_Setup.exe (Última versión)](https://github.com/WarMachine027/jarvis-agent/releases/latest/download/Asistente_IA_Local_Setup.exe)**  
   *(O entra a la sección **[Releases](https://github.com/WarMachine027/jarvis-agent/releases)** a la derecha de GitHub y haz clic en `Asistente_IA_Local_Setup.exe`.)*
2. Haz **doble clic** en **`Asistente_IA_Local_Setup.exe`**.
   - *Si Windows muestra un aviso azul («Windows protegió tu PC»):* pulsa **`Más información`** → **`Ejecutar de todas formas`** *(el código del instalador es 100% abierto en `installer/AsistenteIALocalSetup.cs` y compilado en GitHub Actions)*.
3. Se abrirá una ventana gráfica: ya detecta solo si tu PC tiene tarjeta **NVIDIA** o es un **portátil normal** y marca la opción recomendada. Solo pulsa el botón azul **`Instalar en 1 Clic`** y espera.
   - Instala **Python 3.13**, **Ollama**, las librerías, las voces locales en español y el modelo de IA automáticamente.
   - Al terminar crea el ícono **`Asistente de IA Local`** en tu **Escritorio** y **Menú Inicio**, lo registra en *Aplicaciones instaladas* de Windows y abre el asistente solo.

### Opción alternativa — Sin `.exe` (Descarga ZIP + doble clic)
1. Arriba a la derecha en esta misma página de GitHub, pulsa el botón verde **`<> Code`** → **`Download ZIP`**.
2. En **Descargas**, clic derecho sobre **`jarvis-agent-main.zip`** → **`Extraer todo...`** → elige **`Documentos`** → **`Extraer`**.
3. Abre la carpeta **`jarvis-agent-main`** y haz **doble clic en `INSTALAR_FACIL`** (`INSTALAR_FACIL.bat`).

### Actualizar o desinstalar más adelante (sin comandos)
- **Actualizar desde el asistente:** pulsa el botón **`⟳ Actualizar`** arriba → **`⬇ Actualizar y reiniciar ahora`**.
- **Actualizar sin abrirlo (o sin Git):** vuelve a ejecutar **`Asistente_IA_Local_Setup.exe`** (o **`ACTUALIZAR_SIN_GIT.bat`**). Tus recuerdos (`data\`), voces (`models\`) y `config.yaml` se conservan intactos.
- **Desinstalar:** desde *Configuración de Windows → Aplicaciones instaladas → Asistente de IA Local → Desinstalar* (o doble clic en **`uninstall_jarvis.bat`**).

> ¿Ya usas **Git / GitHub Desktop / PowerShell**? Más abajo tienes toda la guía técnica avanzada y la lista completa de funciones.

---

## Tabla de contenidos

1. [Requisitos previos](#1-requisitos-previos)
2. [Cómo instalar Asistente de IA Local](#2-cómo-instalar-asistente-de-ia-local)
3. [Cómo actualizar a la última versión](#3-cómo-actualizar-a-la-última-versión)
4. [Cómo desinstalar](#4-cómo-desinstalar)
5. [Modelos recomendados (GPU y Portátiles sin GPU)](#5-modelos-recomendados)
6. [Arquitectura y consumo](#6-arquitectura-y-consumo)
7. [Capacidades principales y uso diario](#7-capacidades-principales-y-uso-diario)
8. [Solución rápida de problemas comunes en Windows 11](#8-solución-rápida-de-problemas-comunes-en-windows-11)

---

### Solución rápida de problemas y diagnóstico automático (`--doctor`)

Puedes auditar tu hardware (portátil CPU vs escritorio GPU RTX 5070), Ollama, modelos, audio, voces, STT, seguridad y puerto local en cualquier momento:

```powershell
.\.venv\Scripts\python.exe run_jarvis.py --doctor
```

También puedes iniciar el **Servidor API local compatible con OpenAI** (estrictamente en `127.0.0.1`, con `/health`, `/v1/models`, `/v1/chat/completions` y SSE streaming):

```powershell
.\.venv\Scripts\python.exe run_jarvis.py --serve --port 8765
```

### Interfaz gráfica optimizada: **Tkinter completo (por defecto) + Rust nativo experimental (`--ui native`)**

- **Por defecto (`--ui auto`):** abre **Tkinter optimizado** con **100% de paridad visual y funcional** (todas las Skills, todos los íconos, tarjetas uniformes, modales y bandeja 24/7 con aro de colores y las 15 opciones), consumiendo solo **`129 MB WS / 77 MB Priv`** gracias a `OPENBLAS_NUM_THREADS=1` y *lazy-loading* de `faster_whisper`/`scipy` (**~964 MB menos de commit privado** que antes).
- **Experimental (`--ui native`):** `.\.venv\Scripts\python.exe run_jarvis.py --chat --ui native` (prototipo nativo en Rust `eframe`/`egui` sin Chromium, aún en proceso de igualar el 100% de la paridad visual de Tkinter).
- **Cero consolas parpadeando:** `win_hidden.py` + `SHGetFolderPathW` nativo + `os.startfile` ocultan por completo los subprocesos de fondo en Windows 11.

| Arquitectura | Procesos | RAM física (WS) | Commit privado | CPU activo (1 núcleo) | CPU minimizada |
|---|---:|---:|---:|---:|---:|
| Python + Tkinter (antes) | 2 | 203.6 MB | 1,111.8 MB | 19.3% | — |
| Python + Tauri v2 (WebView2) | 8 | 565.3 MB | 1,336.7 MB | 11.5% | — |
| **Python optimizado + Rust nativo (`--ui auto`)** | **2** | **238.2 MB** | **202.1 MB** | **12.5%** | **0.0%** |
| **Python optimizado + Tkinter (`--ui tkinter`)** | **2** | **129.4 MB** | **77.2 MB** | 17.7% | — |

### Arquitectura de nivel OpenJarvis / OpenUltron (motor IA/voz en Python + UI nativa en Rust, cero Node/Chromium/Docker)

- **Seguridad y privacidad reforzadas (`jarvis/core/redact.py`):**
  - Redacción automática de API keys, tokens `Bearer` y contraseñas en logs, `data/command_history.jsonl`, `data/traces.jsonl` y memoria.
  - Protección **SSRF** en `fetch_url` validando IPs privadas, loopback, metadata y **cada salto de redirección**.
  - Filtro anti-inyección antes de persistir hechos/playbooks y limpieza de variables sensibles en `run_powershell`.
  - Confirmación obligatoria en comandos PowerShell destructivos (`Remove-Item -Recurse`, `Format-Volume`, `reg delete`, etc.).
  - Privacidad en modo escritorio: ocultación automática de capturas y bloqueo de escritura en gestores de contraseñas y banca.
- **Motor multi-backend e híbrido (`jarvis/core/engine.py`):** Ollama local por defecto + soporte opcional OpenAI-compatible (llama.cpp, LM Studio, vLLM, SGLang, NVIDIA NIM, OpenRouter) con **respaldo automático a Ollama local** si falla la red o una cuota.
- **Telemetría, energía y ahorro (`jarvis/core/telemetry.py`):** latencia, tok/s, Wh (`nvidia-smi` en RTX 5070 o TDP estimado en CPU) y ahorro estimado frente a APIs cloud.
- **Programador 24/7 (`jarvis/core/scheduler.py`):** automatizaciones `daily:HH:MM` e `interval:Nm` en `data/schedules.json`.
- **Voice ID local opcional (`jarvis/voice/speaker_verify.py`):** huella espectral NumPy/SciPy (0 MB extra, desactivada por defecto).
- **Soberanía Total del Usuario y 0% Telemetría Externa (`🔒 Privacidad, Permisos y Conectores`):** ningún dato se envía jamás a PostHog ni servidores terceros. Matriz de permisos granular para activar/desactivar PowerShell, escritura de archivos, Modo Piloto, Edge, acceso web, WhatsApp, cámara web, conectores y protección de `.env`/`.key`/`.pem`.
- **Base de Conocimiento Local e Investigación Profunda (`jarvis/core/knowledge_base.py`):** motor RAG 100% Python puro con **SQLite FTS5 BM25** + embeddings locales opcionales en Ollama (`nomic-embed-text`, `all-minilm`, `mxbai-embed-large`) sin requerir compilar Rust; indexa `.pdf`, `.docx`, `.md`, `.txt` y código con citas y consultas analíticas `kb_sql_query`.
- **Cápsula HUD Piloto + Parada física `Esc×2` / Ratón (`jarvis/ui/pilot_hud.py`):** cápsula translúcida *click-through* con retícula animada, vuelo suave del cursor y parada inmediata al pulsar `Esc` dos veces o tomar el ratón.
- **Guardia anti-bucles (`jarvis/core/loop_guard.py`):** detección de llamadas idénticas, ciclos *ping-pong*, compresión de contexto en 4 etapas y cancelación de eco TTS (`EchoFilter`).
- **Enrutador inteligente, Benchmark local y Recetas (`smart_router.py`, `benchmark.py`, `recipes.py`):** enrutamiento opcional rápido/pesado/visión, benchmark de velocidad/energía (`tok/s`, `TTFT`, `tok/Wh`), minero local de rutinas y 7 recetas preconfiguradas editables.
- **Cuidado del PC, Visión por Cámara Privada y Conectores sin API Key (`pc_care.py`, `local_connectors.py`):** volumen/brillo/bloqueo instantáneos, salud del PC, limpieza de temporales, recordatorios hablados, visión por cámara web efímera 100% local, clima Open-Meteo, noticias RSS, calendario `.ics` y Resumen Matutino.
- **6 Voces RVC v2 de Actores Reales en Español Latino (40 kHz · 100% Local) + 8 Motores TTS (`jarvis/voice/rvc_engine.py`, `jarvis/voice/character_voices.py`, `jarvis/voice/tts.py`, `jarvis/voice/tts_installer.py`):**
  - **Conversión Neuronal RVC v2 100% Offline (PyTorch + ContentVec-768 ONNX + SwiftF0 ONNX + FAISS float16):** combina prosodia nativa en español latino (`Kokoro` / `Piper es_MX`) con los modelos vocales RVC v2 de los actores de doblaje reales y *pipeline* frase a frase con gate de ruido vectorizado (`103×` más rápido):
    - **Ultrón** (*Moisés Palacios* · 40 kHz · `index_rate=0.80`)
    - **Jarvis** (*Milton Wolch* · Iron Man Español Latino · 40 kHz)
    - **Viernes / Friday** (*Cony Madera* · MCU Español Latino · 40 kHz)
    - **Cortana / Joyeuse** (*Erica Edwards* · *Piper 19,669 épocas* integrado en `models/rvc/cortana/`)
    - **CIRC** (*Claudia Garzón* · Halo Infinite Español Latino · 40 kHz)
    - **E.D.I.T.H.** (*Claudia Beck* · VisionQuest Español Latino · 40 kHz)
  - **Importador RVC v2 en 1 clic (`🎙 Clonar / Importar mi voz... → Opción 3`):** importa cualquier paquete `.zip` o `.pth` + `.index` de RVC v2 en `models/rvc/custom/`.
  - **Clonación Zero-Shot ONNX en 1 segundo (`models/kokoro_tuner`)** + **Catálogo ampliado de 55+ paquetes offline** + **Edge Neural** + conectores *opt-in* para **ElevenLabs** y **OpenAI-TTS / Fish Audio / Kokoro-FastAPI**.
- **Mejoras de Endurecimiento 2027 (Paridad OpenJarvis & OpenUltron · 104 herramientas locales):**
  - **Mosaico nativo de ventanas Win32 (`desktop_tile_window`, `desktop_arrange_windows`):** compensación de bordes invisibles DWM (`DWMWA_EXTENDED_FRAME_BOUNDS`) y soporte multimonitor.
  - **Navegador persistente multipestaña + SSRF en tiempo real (`browser_list_tabs`, `browser_new_tab`, `browser_switch_tab`, `browser_close_tab`):** bloqueo de `file://` e IPs internas/loopback en Playwright y `fetch_url`.
  - **Audio Maestro Windows Core Audio (`_core_audio.py`) y Known Folders / OneDrive KFM (`known_folders.py`):** control exacto 0–100% de volumen/mute/unmute y resolución sin acentos.
  - **Observadores en segundo plano (`watch_until_done`, `list_watchers`, `cancel_watcher`):** avisan por voz serializada cuando termina un proceso, una descarga o cambia una ventana.
  - **MCP v2 + Descubrimiento completo (`mcp_list_resources`, `mcp_read_resource`, `mcp_list_prompts`, `mcp_reload_servers`):** reconexión automática ante sesiones cerradas y limpieza de herramientas antiguas.
  - **Seguridad proactiva (`proactive_context`), `release_all_vram()` (Ollama + RVC + TTS + STT) y clasificación clara de errores LLM (`classify_llm_error`).**
  - **Arquitectura de Voz en Tiempo Real 2027 (inspirada en `huggingface/speech-to-speech`, 0 dependencias extra, 0 MB VRAM):**
    - **Silero VAD v6 ONNX en streaming (`jarvis/voice/vad.py`):** reutiliza el modelo incluido en `faster-whisper` (~1 ms/ventana) para filtrar ventiladores/clics y cerrar órdenes cortas con fin de turno inteligente.
    - **Interrupción por voz Barge-in (`jarvis/voice/barge_in.py`):** te permite hablar encima mientras el asistente responde con protección contra falsas interrupciones (380 ms sostenidos + guardia adaptativa contra eco de altavoces) y captura de *pre-roll*.
    - **Nivelador RMS de sonoridad TTS (`jarvis/voice/leveler.py`):** unifica el volumen entre RVC v2, Kokoro, Piper y Edge a `-16 dBFS` con limitador soft-knee `-1 dBFS`.
    - **Perfilador de latencia por turno (`jarvis/voice/turn_latency.py`):** mide `stt`, `llm_ttft`, `llm_first_tts`, `tts_ttfa` y `e2e` en cada turno.
    - **API WebSocket OpenAI Realtime local (`ws://127.0.0.1:8765/v1/realtime`, `jarvis/core/realtime_ws.py`):** RFC 6455 en biblioteca estándar compatible con clientes de la Realtime API de OpenAI (`session.update`, `input_audio_buffer.*`, `response.create/cancel`, streaming de texto + audio PCM16 y metadatos de latencia).
  - **Voice ID Neural CAM++ ONNX + Calibración Guiada + Wake Word DTW + Whisper Hotwords (`speaker_verify.py`, `wake_templates.py`, `stt.py`):**
    - **Motor Neural CAM++ (`wespeaker_en_voxceleb_CAM++_LM.onnx`, 28 MB, 0.68% EER, 0 MB VRAM):** embeddings de 512 dimensiones sobre Kaldi Fbank 80-dim en `onnxruntime` CPU (~30 ms) con galería multi-centroide y auto-calibración de umbral.
    - **Asistente de Calibración Guiada:** lectura de 3 frases balanceadas en español + 4 repeticiones de tu wake word + prueba en vivo en tiempo real.
    - **Plantillas Acústicas Personales (Subsequence DTW sobre MFCC+ΔMFCC):** reconoce tu pronunciación exacta de cualquier wake word en ~3 ms incluso si Whisper la deletrea mal.
    - **STT Whisper mejorado:** pre-acondicionamiento de audio (DC + filtro paso alto 80 Hz + nivelado `-18 dBFS`), `hotwords` nativos de CTranslate2 y selector de modelo STT/Wake Word en la pestaña **Voz**.
  - **Vinculación criptográfica de teléfono + HUD Móvil Web (`/hud`):** clave de 256 bits por puerto (`data/phone_pair_<puerto>.key`) y revocación en 1 clic.
  - **Lectura Multi-Monitor (`monitor=1, 2, 0`):** capturas y OCR nativo de Windows 11 sobre tu segundo o tercer monitor (*«¿qué hay en mi segundo monitor?»*).
  - **Intérprete Python Científico Aislado (`run_python_sandbox`), Parcheo Verificado de Código (`apply_code_patch`) y Control Multimedia Universal WinRT GSMTC (`universal_media_control`):** consulta qué canción/video suena y controla YouTube Music, Spotify, Edge o VLC.
  - **Voz rápida con fin temprano + Conversación Continua en repreguntas + Modo Enfoque / TDAH (*Un paso a la vez*) + Guardia de privacidad visual local.**
- **18 Modelos Matemáticos para Fondo Y Logo/Ícono Dinámico (`jarvis/ui/neural_mandala.py`, `jarvis/ui/logo_theme.py`, `jarvis/ui/audio_reactive.py`):** cada modelo matemático que eliges (entre 17 diseños activos + *Apagado*) se convierte **automáticamente** tanto en tu visualizador de fondo audio-reactivo (24 bandas FFT) como en el logo e ícono de la cabecera, ventana, barra de tareas, bandeja 24/7 y acceso directo del Escritorio con tu paleta de colores: *Matriz Neural Jarvis/Ultron*, *Mandala Estrella Clásico 12 puntas*, *Caleidoscopio D10*, *Núcleo 3D OpenUltron*, *Reactor Arc*, *Hipercubo 4D (Teseracto)*, *Atractor de Lorenz 3D*, *Armonógrafo de Lissajous*, *Epiciclos de Fourier*, *Toroide 4D de Clifford*, *Espiral Áurea de Fibonacci*, *Cimática de Chladni*, *Merkaba 3D y Flor de la Vida*, *Fractal Triángulo de Sierpinski*, *Rosa Polar de Maurer*, *Orbitales Cuánticos* y *Banda de Möbius 3D*. Incluye interruptor **«Mantener solo el fondo al escribir o hablar»** junto a **`👁 Ocultar chat`**.
- **Paneo 100% completo con difuminado a 60 FPS y redimensionado sin estelas (`jarvis/ui/chat_window.py`):** el panel lateral y la consola inferior realizan paneo rígido del 100% de su recorrido con fundido alpha (sin contraer su contenido), junto con interruptores elásticos, modales con fundido y divisor `PanedWindow` sincronizado con Win32 `RedrawWindow`.
- **Centro de Ayuda y Q&A Ampliado (`❓ Ayuda`, `jarvis/ui/help_center.py`) y Utilidades de Ingeniería (`jarvis/tools/engineering_utils.py`):** más de 28 guías cotidianas en 11 categorías con buscador y saltos directos en 1 clic, calculadora científica AST segura (`calc_math`), conversor de unidades de ingeniería (`MPa/psi`, `mm/in`, `N·m`, `kW/hp`, `°C/°F/K`) y estado rápido de repositorios Git (`git_repo_status`).
- **Rutinas multi-frase y macros cero-LLM:** pasos `open_app`, `open_url`, `wait`, `hotkey`, `type`, `release_vram`, `powershell`.

---

## 1. Requisitos previos

- **Sistema Operativo:** Windows 11 (64 bits).
- **RAM:** 16 GB mínimo (32 GB recomendado).
- **GPU recomendada:** NVIDIA con ≥ 8 GB VRAM (probado en RTX 5070 12 GB; libera a **0 MB VRAM** tras 90 s sin uso). *También funciona en portátiles **solo con CPU** usando modelos ligeros como `gemma4:e2b` o `qwen3:1.7b`.*
- **Espacio libre en disco:** ~6 a 8 GB (según el modelo de Ollama elegido + ~1.3 GB para `.venv` y voces locales).
- **Navegador:** Microsoft Edge (incluido en Windows 11).

### Verificación rápida de programas base (abre PowerShell)

Si aún no tienes **Git**, **Python 3.11–3.13** u **Ollama**, puedes instalarlos en un minuto con `winget`:

```powershell
# Instalar Git (o también puedes usar GitHub Desktop)
winget install --id Git.Git -e

# Instalar Python 3.13
winget install --id Python.Python.3.13 -e

# Instalar Ollama (motor de modelos locales)
winget install --id Ollama.Ollama -e
```

> **Importante:** Cierra y vuelve a abrir PowerShell después de instalarlos para que Windows recargue el `PATH`. Comprueba con `python --version` que muestre `Python 3.11`, `3.12` o `3.13` (y no el Python interno de otro programa como Inkscape o Blender).

---

## 2. Cómo instalar Asistente de IA Local

Tienes **dos formas** de instalarlo. Ambas dejan listos los modelos locales y crean un único acceso directo limpio **Jarvis** en tu Escritorio (que abre **Jarvis Studio** y activa en paralelo la escucha por voz 24/7 en la bandeja del sistema).

### Opción A — Instalación rápida en 1 clic (Recomendada)

1. **Descarga el repositorio:**
   - **Con Git en PowerShell:**
     ```powershell
     git clone https://github.com/WarMachine027/jarvis-agent.git
     cd jarvis-agent
     ```
   - **O con GitHub Desktop (sin comandos):** abre *GitHub Desktop → File → Clone repository → URL*, pega `https://github.com/WarMachine027/jarvis-agent` y elige dónde guardarlo.
2. Abre la carpeta `jarvis-agent` y haz **doble clic en `install.bat`**.
   - Creará automáticamente `.venv`, instalará las librerías, descargará las voces locales (Kokoro, Piper, openWakeWord y Whisper), verificará Ollama + `gemma4:e4b` y creará tu perfil base.
3. Crea los íconos mandala en tu Escritorio ejecutando una vez en PowerShell dentro de la carpeta:
   ```powershell
   .\.venv\Scripts\python.exe scripts\setup_shortcuts.py
   ```

### Opción B — Instalación manual paso a paso (PowerShell, ideal para portátiles)

Usa este método si prefieres controlar cada paso, elegir un modelo más ligero para CPU (ej. `gemma4:e2b`), o si **Smart App Control / Device Guard** de Windows 11 bloquea `pip.exe` en tu portátil:

```powershell
# 1. Clonar el repositorio y entrar a la carpeta
git clone https://github.com/WarMachine027/jarvis-agent.git
cd jarvis-agent

# 2. Descargar el modelo local en Ollama
#    - En PC con GPU NVIDIA >= 8 GB:
ollama pull gemma4:e4b
#    - En portátil sin GPU dedicada (más rápido en CPU):
# ollama pull gemma4:e2b

# (Opcional recomendado en GPU NVIDIA para ahorrar VRAM)
setx OLLAMA_FLASH_ATTENTION 1
setx OLLAMA_KV_CACHE_TYPE q8_0

# 3. Crear entorno virtual con Python 3.11-3.13
python -m venv .venv

# 4. Instalar dependencias usando 'python.exe -m pip' (evita bloqueos de Device Guard sobre pip.exe)
.\.venv\Scripts\python.exe -m pip install --upgrade pip wheel setuptools
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install openwakeword --no-deps

# 5. Descargar modelos locales de voz (Kokoro-82M, Piper, openWakeWord, faster-whisper)
$env:HF_HUB_DISABLE_XET = "1"
.\.venv\Scripts\python.exe scripts\download_models.py

# 6. Crear tu perfil personal inicial (si no existe)
if (-not (Test-Path data\memory\user_profile.md)) {
    Copy-Item data\memory\user_profile.example.md data\memory\user_profile.md
}

# 7. Borrar cualquier acceso directo viejo y crear el nuevo acceso directo único "Jarvis" en el Escritorio
.\.venv\Scripts\python.exe scripts\setup_shortcuts.py

# 8. Iniciar Jarvis Studio + Voz 24/7 de inmediato
wscript.exe .\start_jarvis_chat.vbs
```

---

## 3. Cómo actualizar a la última versión

Al actualizar **NO se borran** tu memoria (`data\memory\`), tus Gems, tus sesiones iniciadas en Edge (`data\browser_profile\`), tus voces descargadas (`models\`) ni tu configuración personal (`config.yaml`).

### Opción 0 — Desde la propia app como cualquier programa moderno (1 clic, Recomendada)

1. Abre **Jarvis Studio** desde el acceso directo **`Jarvis`** de tu Escritorio.
2. Al iniciar, Jarvis revisa GitHub en segundo plano: si hay una nueva versión, el botón de la barra superior se ilumina en verde (**`⬆ Actualizar (N)`**).
3. Haz clic en **`⟳ Actualizar`** en la barra superior → **`⬇ Actualizar y reiniciar ahora`**.
4. Jarvis descargará los cambios, fusionará tu `config.yaml`, actualizará librerías, renovará el acceso directo único del Escritorio y se reiniciará solo.

### Opción A — Automática por script (`update_jarvis.bat`)

Si tienes `git` en el `PATH` de Windows y no modificaste archivos internos de código:
- Haz doble clic en **`update_jarvis.bat`**.
- El script cierra Jarvis temporalmente, respalda `config.yaml` en `config.yaml.bak`, descarga los cambios de GitHub, instala cualquier librería nueva, refresca los accesos directos y vuelve a iniciar Jarvis.

### Opción B — Manual segura por PowerShell (Recomendada si hiciste ajustes locales)

Usa estos comandos dentro de la carpeta `jarvis-agent`. A diferencia de guardar solo `config.yaml`, este flujo guarda **cualquier ajuste local** en `git stash` antes del `git pull` para que nunca falle por archivos modificados:

```powershell
# 1. Detener Jarvis si está corriendo en segundo plano
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 2. Crear copia de seguridad de tu config.yaml por precaución
Copy-Item config.yaml config.yaml.bak -Force

# 3. Guardar temporalmente tus ajustes locales, traer la última versión de GitHub y restaurar tus ajustes
git stash push -m "mis-ajustes-locales"
git pull --ff-only origin main
git stash pop

# 4. Actualizar librerías nuevas, borrar shortcut viejo dejando solo el nuevo e iniciar Jarvis de inmediato
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\setup_shortcuts.py
wscript.exe .\start_jarvis_chat.vbs
```

> **Tip — ¿Usas GitHub Desktop y no tienes `git` en la terminal?**
> 1. Cierra Jarvis desde el ícono de la bandeja (*Salir de Jarvis*).
> 2. En **GitHub Desktop**, selecciona `jarvis-agent` y haz clic en **Fetch origin → Pull origin** (si te pregunta por cambios locales, elige *Stash changes and continue*).
> 3. Abre PowerShell en la carpeta del proyecto y ejecuta solo el **paso 4** de arriba para sincronizar dependencias e íconos.

> **Tip — ¿Hubo un conflicto y quieres dejar el código 100% idéntico a GitHub conservando tu `config.yaml`?**
> ```powershell
> Copy-Item config.yaml config.yaml.bak -Force
> git fetch origin main
> git reset --hard origin/main
> Copy-Item config.yaml.bak config.yaml -Force
> .\.venv\Scripts\python.exe -m pip install -r requirements.txt
> ```

---

## 4. Cómo desinstalar

Puedes hacer una **desinstalación parcial** (por ejemplo, para reinstalar limpio sin perder los GB descargados en Ollama) o una **desinstalación total**.

### Opción A — Desinstalador interactivo en 1 clic (`uninstall_jarvis.bat`)

Haz doble clic en **`uninstall_jarvis.bat`**. Automáticamente detendrá Jarvis, quitará el autoarranque de Windows y borrará los accesos directos del Escritorio. Luego te hará **3 preguntas opcionales `[s/N]`**:

| Pregunta del desinstalador | Qué responde si vas a **reinstalar/actualizar** | Qué responde para **borrar todo y liberar disco** |
|---|---|---|
| 1. `¿Eliminar .venv y models\?` | `s` (recrea entorno limpio) | `s` (libera ~1.3 GB) |
| 2. `¿Eliminar perfil, memoria y sesiones (data\)?` | `N` (conserva tus recuerdos y logins) | `s` (borra historial y sesiones) |
| 3. `¿Eliminar modelos de Ollama (gemma4)?` | **`N`** *(te ahorra volver a descargar 5–7 GB)* | `s` (libera 5–11 GB de Ollama) |

### Opción B — Desinstalación manual completa por PowerShell

Si prefieres limpiar todo directamente desde PowerShell (funciona incluso si tu Escritorio está sincronizado con OneDrive):

```powershell
# 1. Detener cualquier proceso activo de Jarvis
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 2. Quitar inicio automático del Registro de Windows
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "JarvisLocalAssistant" -ErrorAction SilentlyContinue

# 3. Eliminar accesos directos del Escritorio ("Jarvis" y "Jarvis Chat")
$desktop = [Environment]::GetFolderPath("Desktop")
Remove-Item "$desktop\Jarvis.lnk", "$desktop\Jarvis Chat.lnk" -Force -ErrorAction SilentlyContinue

# 4. Eliminar caché auxiliar de voz (si tu usuario de Windows tiene tildes)
Remove-Item "C:\Users\Public\.jarvis_espeak" -Recurse -Force -ErrorAction SilentlyContinue

# 5. (Opcional) Borrar modelos descargados en Ollama SOLO si no piensas volver a usarlos
# ollama list
# ollama rm gemma4:e4b
# ollama rm gemma4:e2b

# 6. Salir de la carpeta y eliminar el proyecto por completo
Set-Location ..
Remove-Item -LiteralPath ".\jarvis-agent" -Recurse -Force
```

---

## 5. Modelos recomendados

Desde **Jarvis Studio → Modelo → ＋ Añadir / Cambiar modelo...** tienes el catálogo interactivo de **58 modelos** con control deslizante de VRAM, ordenamiento (*CPU / A-Z / Recomendados*) e instalación/desinstalación en 1 clic. Si seleccionas un modelo de solo conversación, la interfaz adapta sus menús automáticamente.

| Modelo (Ollama tag) | Proveedor | Peso aprox.* | Hardware recomendado | Para qué sirve / Usuario ideal |
|---|---|---|---|---|
| **`gemma4:e2b`** | Google | ~4.6 GB | Portátil / 16–32 GB RAM o GPU 6–8 GB | Voz rápida, *tool calling* y visión eficiente en portátiles y CPU. |
| **`gemma4:e4b`** ★ | Google | ~6.6 GB | GPU ≥ 8 GB VRAM (ideal RTX 4060/5070) | **Predeterminado en escritorio**: mejor equilibrio de herramientas, visión y razonamiento. |
| **`gemma4:12b`** | Google | ~7.6 GB | GPU ≥ 12 GB VRAM o 24–32 GB RAM | Razonamiento profundo, ingeniería/código y contexto amplio. |
| **`gemma4:26b`** | Google | ~18 GB | GPU ≥ 20–24 GB VRAM o 32–64 GB RAM | MoE A4B: calidad de servidor con velocidad cercana a un 4B. |
| **`gemma4:31b`** | Google | ~20 GB | GPU ≥ 24 GB VRAM / workstation | Máxima capacidad densa local de Google. |
| **`gemma3:1b`** | Google | ~0.8 GB | **Solo CPU / portátil 8 GB RAM** | Notas, resúmenes y chat básico con consumo mínimo (sin GPU). |
| **`gemma3:4b`** | Google | ~3.4 GB | GPU 4–6 GB o portátil 16 GB RAM | Visión multimodal ligera y buen español en menos espacio. |
| **`gemma3n:e2b`** | Google | ~5.6 GB | Portátil moderno 16 GB RAM | Arquitectura edge eficiente de Google para uso diario. |
| **`gemma3:12b`** | Google | ~8.2 GB | GPU ≥ 12 GB VRAM o 24–32 GB RAM | Redacción avanzada en español y lectura de documentos/imágenes. |
| **`qwen3:1.7b`** | Alibaba | ~1.4 GB | **Solo CPU / portátil 8 GB RAM** | Excelente *tool calling* ultrarrápido en CPU sin GPU dedicada. |
| **`qwen3:4b`** | Alibaba | ~2.6 GB | Portátil 8–16 GB RAM o GPU 4 GB | Buen código, lógica y herramientas en poco espacio. |
| **`qwen3:8b`** | Alibaba | ~5.2 GB | GPU ≥ 8 GB VRAM o 16–32 GB RAM | Muy fuerte en programación, lógica y herramientas. |
| **`llama3.2:1b`** | Meta | ~1.3 GB | **Solo CPU / portátil 8 GB RAM** | Respuesta ultrarrápida para pruebas en equipos antiguos. |
| **`llama3.2:3b`** | Meta | ~2.0 GB | Solo CPU (16 GB) o GPU ≥ 4 GB | Asistente liviano con herramientas básicas. |
| **`phi4-mini`** | Microsoft | ~2.5 GB | Solo CPU (16 GB) o GPU ≥ 4 GB | Lógica, matemáticas e ingeniería rápida en portátil. |

*\*Los tamaños pueden variar según la cuantización publicada por Ollama.*

### Consejos rápidos para portátiles (sin GPU dedicada)
- Usa **`gemma4:e2b`** (si necesitas visión + herramientas con modelo Google) o **`qwen3:1.7b`** / **`qwen3:4b`** (máxima velocidad en CPU).
- En `config.yaml`: usa `num_ctx: 8192`, `timeout_seconds: 240`, `keep_alive: 25m` (aprovecha tu RAM para no recargar el modelo desde disco en cada pregunta) y `stt.beam_size: 1`.
- Si activas `think: true` en CPU, mantén `num_predict: 384` para que razone de forma breve sin demorar la respuesta.

---

## 6. Arquitectura y consumo

| Componente | Tecnología | Ejecución | Consumo aprox. |
|---|---|---|---|
| **Cerebro LLM + Visión** | `gemma4:e4b` / `gemma4:e2b` en **Ollama** | GPU (0 MB VRAM tras 90 s) o CPU | ~4.6–6.6 GB disco · **0 MB VRAM en reposo** |
| **Wake Word 24/7** | **openWakeWord ONNX** (`hey_jarvis_v0.1`) + modo híbrido VAD para *"Jarvis"* | CPU | ~4 MB disco · < 1% CPU en silencio |
| **STT (Voz a Texto)** | **faster-whisper** (`small`, `int8`, CPU) | CPU (0 MB VRAM) | ~480 MB disco · ~600 MB RAM |
| **TTS (Catálogo de voces)** | **Kokoro-82M** (24 kHz) / **Piper** (38 voces offline) / **SAPI5** / **Edge TTS** (43 voces) | CPU (0 MB VRAM) | ~120 MB disco base · ~250 MB RAM |
| **Navegador** | **Microsoft Edge** habitual (`open_in_my_edge`) + **Playwright / CDP** (puerto 9222) | Local Windows 11 | 0 MB navegador extra |
| **Control Total PC** | `pywinauto`, `win32gui`, `pyautogui`, `mss`, **Windows 11 OCR nativo**, PowerShell | Local Windows 11 | Mínimo |
| **Audio de espera** | Pulso sci-fi algorítmico (100% NumPy procedural, velocidad `1.25×`) durante *pensando/ejecutando* | Local (0% GPU) | **0 KB disco** · ~130 KB RAM |
| **Bandeja 24/7 + Studio** | `pystray` + **Jarvis Studio** (bordes redondeados, pegar con `Ctrl+V`, *drag & drop* Win32, táctil, Skills & MCP) | Segundo plano | ~25 MB RAM |

---

## 7. Capacidades principales y uso diario

### Capacidades principales
- **Escucha 24/7 por voz:** Di **"Jarvis"** (o **"Hey Jarvis"**). Suena un tono ascendente al empezar a escucharte (ícono azul) y descendente al terminar.
- **Jarvis Studio multimodal:** Arrastra y suelta archivos/imágenes directo a la ventana (*Win32 Drag & Drop*), pega capturas o fotos con **`Ctrl+V`**, usa controles táctiles y gestiona modelos, voces, temas, Gems, Skills y servidores MCP.
- **Acceso total al sistema y OCR nativo:** Ejecuta PowerShell, lee cualquier texto en pantalla con el OCR nativo de Windows 11, crea/edita archivos, usa el portapapeles y controla ventanas/ratón/teclado con visión multimodal.
- **Apps, juegos, WhatsApp y Spotify:** Abre programas de escritorio, apps de Microsoft Store, juegos `.url`/`.lnk`, archivos recientes (SolidWorks, Office, VS Code), lee/responde chats en WhatsApp Desktop y reproduce tu biblioteca en Spotify.
- **Modo Juego (0 MB VRAM) y Seguridad:** Di *"Jarvis, modo juego"* para liberar toda la VRAM al instante. Confirmación verbal obligatoria antes de pagar compras o borrar archivos permanentemente (`delete_file`).

### Uso diario
1. **Desde el Escritorio:**
   - Doble clic en **Jarvis** (inicia el asistente de voz 24/7 en la bandeja del sistema, junto al reloj).
   - Doble clic en **Jarvis Chat** (abre el panel **Jarvis Studio** y también asegura que el servicio de voz 24/7 esté activo).
2. **Colores del ícono en la bandeja:** **Verde** (escuchando) · **Azul** (grabando) · **Púrpura** (pensando) · **Naranja** (ejecutando) · **Turquesa** (hablando) · **Amarillo** (esperando confirmación) · **Gris** (pausado).
3. **Modo texto en terminal:** `.\.venv\Scripts\python.exe run_jarvis.py --cli`
4. **Sesiones web (Gmail / tiendas):** ejecuta **`setup_browser_session.bat`** o **`start_edge_jarvis.bat`**.
5. **Probar todo el sistema:** `.\.venv\Scripts\python.exe tests\run_all_tests.py`

### Vinculación de múltiples instancias del asistente a tu teléfono (`/hud`)

Puedes controlar varias instancias independientes de tu asistente local desde tu teléfono (tanto en **varios PCs**, ej. Portátil + Escritorio RTX 5070, como **varias instancias/personajes simultáneos en el mismo PC**):

1. **Caso A — Varios PCs (misma red Wi-Fi o desde cualquier lugar con Tailscale):**
   - En cada PC abre **Studio → Sistema → 📱 Vincular mi teléfono (HUD Móvil con clave)... → 🔑 Generar clave y activar HUD Móvil**.
   - Cada equipo genera su propia clave local de 256 bits (`http://<IP_PC_1>:8765/hud?key=...` y `http://<IP_PC_2>:8765/hud?key=...`). Si instalas **Tailscale** en tus PCs y en tu teléfono, usa la IP `100.x.y.z` que aparece automáticamente en la ventana de vinculación para conectarte incluso fuera de casa con cifrado WireGuard punto a punto (cero servidores cloud).
2. **Caso B — Múltiples instancias o personajes al mismo tiempo en UN MISMO PC:**
   - Crea un archivo de configuración por instancia con su propio puerto (por ejemplo `8765` para Jarvis y `8766` para Cortana):
     ```powershell
     Copy-Item config.yaml config_cortana.yaml
     # En config_cortana.yaml pon identity.name: "Cortana" y api_server.port: 8766
     .\.venv\Scripts\python.exe run_jarvis.py --chat --config config_cortana.yaml
     ```
   - Cada `--config` usa su propio mutex independiente y su propia clave aislada por puerto (`data/phone_pair_8765.key`, `data/phone_pair_8766.key`).
3. **Cambiar entre instancias en 1 toque desde el móvil:**
   - Abre el enlace `/hud?key=...` en Chrome (Android) o Safari (iOS).
   - Toca el botón superior **`⇄ Instancias`** dentro del HUD Móvil, pega los enlaces de tus demás instancias/PCs con **`＋ Guardar instancia`** y cambia entre **Jarvis (RTX 5070)**, **Cortana (Portátil)** o **Ultrón** en 1 toque (también puedes pulsar *Compartir / Menú → Añadir a pantalla de inicio* para tenerlas como apps separadas en tu teléfono).

---

## 8. Solución rápida de problemas comunes en Windows 11

- **`pip.exe ha sido bloqueado por Device Guard / Smart App Control`:**
  Sustituye `.\.venv\Scripts\pip.exe install ...` por `.\.venv\Scripts\python.exe -m pip install ...`.
- **`python` abre la tienda o el Python interno de otro programa (ej. Inkscape):**
  Comprueba con `where.exe python`. Crea el entorno indicando tu Python 3.13 real (por ejemplo `py -3.13 -m venv .venv`).
- **`git no se reconoce` pero tienes GitHub Desktop instalado:**
  Puedes actualizar haciendo *Pull* desde la ventana de **GitHub Desktop**, o usar el `git.exe` incluido en `%LOCALAPPDATA%\GitHubDesktop\app-*\resources\app\git\cmd\git.exe`.
- **Error `phontab: No such file or directory` en voces Kokoro/Piper:**
  Ocurre en `espeak-ng` cuando tu carpeta de usuario en Windows tiene tildes (ej. `C:\Users\Tomás`). Asegúrate de mantener la función `_ensure_ascii_espeak_dir` en `jarvis/voice/tts.py`, que espeja `espeak-ng-data` en `C:\Users\Public\.jarvis_espeak`.
- **Error de red `xethub` al descargar modelos de HuggingFace:**
  Ejecuta `$env:HF_HUB_DISABLE_XET = "1"` en PowerShell antes de correr `.\.venv\Scripts\python.exe scripts\download_models.py`.
