# Jarvis — Asistente Personal 24/7 (100% Local para Windows 11)

Agente de voz y panel **Studio** completamente local para Windows 11 impulsado por **Google Gemma 4** (u otro modelo abierto en Ollama), **openWakeWord**, **faster-whisper**, **Kokoro-82M / Piper / SAPI / Edge TTS**, **OCR nativo de Windows 11**, adjuntos multimodales (imágenes, videos, PDF, Word, Excel, código) y control autónomo del sistema: apps de escritorio y Microsoft Store, juegos (`.url`/`.lnk`), Spotify local, WhatsApp Desktop, Microsoft Edge con sesiones persistentes, PowerShell, archivos recientes, Skills (`SKILL.md`) y servidores MCP.

**Sin APIs externas ni suscripciones obligatorias.**

---

## Requisitos previos

- **Sistema Operativo:** Windows 11 (64 bits)
- **Python:** Python 3.11 – 3.13 ([descargar](https://www.python.org/downloads/) marcando *"Add Python to PATH"*)
- **GPU recomendada:** NVIDIA con ≥ 8 GB VRAM (probado en RTX 5070 12 GB; se descarga automáticamente a **0 MB VRAM** tras 90 s sin uso para no afectar tus juegos)
- **RAM:** 16 GB mínimo (32 GB recomendado)
- **Espacio libre en disco:** ~8 GB (6.6 GB para `gemma4:e4b` en Ollama + ~1.3 GB para `.venv` y modelos de voz)
- **Navegador:** Microsoft Edge instalado (viene incluido en Windows 11)
- **Motor IA local:** [Ollama](https://ollama.com/) (`winget install Ollama.Ollama`)

---

## Instalación rápida (1 clic)

1. Clona este repositorio:
   ```powershell
   git clone https://github.com/WarMachine027/jarvis-agent.git
   cd jarvis-agent
   ```
2. Haz doble clic en **`install.bat`** (o ejecútalo desde PowerShell). Esto creará el entorno virtual `.venv`, instalará todas las dependencias, descargará los modelos locales de voz (Kokoro, Piper, openWakeWord, Whisper), descargará `gemma4:e4b` en Ollama y preparará tu plantilla de perfil.

---

## Instalación manual paso a paso

```powershell
# 1. Clonar repositorio
git clone https://github.com/WarMachine027/jarvis-agent.git
cd jarvis-agent

# 2. Instalar Ollama y descargar el modelo local Google Gemma 4 E4B
winget install --id Ollama.Ollama -e
ollama pull gemma4:e4b

# (Opcional recomendado para menor consumo de VRAM)
setx OLLAMA_FLASH_ATTENTION 1
setx OLLAMA_KV_CACHE_TYPE q8_0

# 3. Crear entorno virtual e instalar dependencias de Python
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip wheel setuptools
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\pip.exe install openwakeword --no-deps

# 4. Descargar modelos locales de voz (Kokoro-82M, Piper TTS, openWakeWord, faster-whisper)
.\.venv\Scripts\python.exe scripts\download_models.py

# 5. Crear tu perfil personal (opcional)
copy data\memory\user_profile.example.md data\memory\user_profile.md

# 6. Crear accesos directos en el Escritorio con logo mandala y AppUserModelID
.\.venv\Scripts\python.exe scripts\setup_shortcuts.py
```

---

## Modelos recomendados (Google primero · incluye portátiles sin GPU)

Desde **Jarvis Studio → Modelo → ＋ Añadir / Cambiar modelo...** tienes el catálogo interactivo con filtros (*Todos*, *Google*, *Portátil / Sin GPU*, *Visión*, *Potentes*) e instalación en 1 clic.

| Modelo (Ollama tag) | Proveedor | Peso aprox.* | Hardware recomendado | Para qué sirve / Usuario ideal |
|---|---|---|---|---|
| **`gemma4:e2b`** | Google | ~7.2 GB | Portátil / 16 GB RAM o GPU 6–8 GB | Voz rápida, *tool calling* y visión eficiente en equipos compactos. |
| **`gemma4:e4b`** ★ | Google | ~6.1–9.6 GB | GPU ≥ 8 GB VRAM (ideal RTX 4060/5070) | **Predeterminado**: mejor equilibrio de herramientas, visión y razonamiento. |
| **`gemma4:12b`** | Google | ~7.6 GB | GPU ≥ 12 GB VRAM o 24–32 GB RAM | Razonamiento profundo, ingeniería/código y contexto 256K. |
| **`gemma4:26b`** | Google | ~18 GB | GPU ≥ 20–24 GB VRAM o 32–64 GB RAM | MoE A4B: calidad de servidor con velocidad cercana a un 4B. |
| **`gemma4:31b`** | Google | ~20 GB | GPU ≥ 24 GB VRAM / workstation | Máxima capacidad densa local de Google. |
| **`gemma3:1b`** | Google | ~0.8 GB | **Solo CPU / portátil 8 GB RAM** | Notas, resúmenes y chat básico con consumo mínimo (sin GPU). |
| **`gemma3:4b`** | Google | ~3.4 GB | GPU 4–6 GB o portátil 16 GB RAM | Visión multimodal ligera y buen español en menos espacio. |
| **`gemma3n:e2b`** | Google | ~5.6 GB | Portátil moderno 16 GB RAM | Arquitectura edge eficiente de Google para uso diario. |
| **`gemma3:12b`** | Google | ~8.2 GB | GPU ≥ 12 GB VRAM o 24–32 GB RAM | Redacción avanzada en español y lectura de documentos/imágenes. |
| **`qwen3:1.7b`** | Alibaba | ~1.4 GB | **Solo CPU / portátil 8 GB RAM** | Excelente *tool calling* en CPU sin GPU dedicada. |
| **`qwen3:4b`** | Alibaba | ~2.6 GB | Portátil 8–16 GB RAM o GPU 4 GB | Buen código, lógica y herramientas en poco espacio. |
| **`qwen3:8b`** | Alibaba | ~5.2 GB | GPU ≥ 8 GB VRAM o 16–32 GB RAM | Muy fuerte en programación, lógica y herramientas. |
| **`llama3.2:1b`** | Meta | ~1.3 GB | **Solo CPU / portátil 8 GB RAM** | Respuesta ultrarrápida para pruebas en equipos antiguos. |
| **`llama3.2:3b`** | Meta | ~2.0 GB | Solo CPU (16 GB) o GPU ≥ 4 GB | Asistente liviano con herramientas básicas. |
| **`phi4-mini`** | Microsoft | ~2.5 GB | Solo CPU (16 GB) o GPU ≥ 4 GB | Lógica, matemáticas e ingeniería rápida en portátil. |

*\*Los tamaños pueden variar según la cuantización publicada por Ollama.*

### Consejos para portátiles o PCs con menos recursos
- Usa **`qwen3:1.7b`**, **`gemma3:1b`** o **`llama3.2:3b`** si no tienes GPU dedicada; usa **`gemma4:e2b`** si tienes 16 GB RAM o GPU de 6–8 GB.
- En la pestaña **Modelo**: reduce `num_ctx` a `4096` o `8192` y mantén `think: false` y `warmup_on_start: false`.
- En la pestaña **Voz**: elige **Piper TTS** (muy ligero en CPU) o **Windows SAPI5**.
- En `config.yaml`: cambia `stt.model_size` de `small` a `base` o `tiny` para ahorrar RAM y CPU.

---

## Arquitectura y consumo

| Componente | Tecnología | Ejecución | Consumo aprox. |
|---|---|---|---|
| **Cerebro LLM + Visión** | `gemma4:e4b` en **Ollama** (`num_ctx: 12288`, `think: true`) | GPU (auto-descarga a 0 MB tras 90 s) | ~6.6 GB disco · ~7.7 GB VRAM activo / **0 MB en reposo** |
| **Wake Word 24/7** | **openWakeWord ONNX** (`hey_jarvis_v0.1`) + modo híbrido VAD para *"Jarvis"* | CPU | ~4 MB disco · < 1% CPU total |
| **STT (Voz a Texto)** | **faster-whisper** (`small`, `int8`, CPU) | CPU (0 MB VRAM) | ~480 MB disco · ~600 MB RAM |
| **TTS (Voz humana)** | **Kokoro-82M v1.0 ONNX** (`em_alex` / `ef_dora`, 24 kHz) + respaldo **Piper TTS** | CPU (0 MB VRAM) | ~120 MB disco · ~250 MB RAM |
| **Navegador** | **Microsoft Edge** habitual (`open_in_my_edge`) + **Playwright / CDP** (puerto 9222) | Local Windows 11 | 0 MB navegador extra |
| **Control Total PC** | `pywinauto`, `win32gui`, `pyautogui`, `mss`, **Windows 11 OCR nativo** (`es-MX`), PowerShell | Local Windows 11 | Mínimo |
| **Audio de espera** | Pulso sci-fi algorítmico (100% NumPy procedural, velocidad `1.25×`) durante *pensando/ejecutando* | Local (0% GPU) | **0 KB disco** · ~130 KB RAM |
| **Bandeja 24/7 + Studio** | `pystray` (ícono mandala con aro de estado) + ventana **Jarvis Studio** (chat, consola inferior, tema, adjuntos, Skills & MCP) | Segundo plano | ~25 MB RAM |

---

## Capacidades principales

- **Escucha 24/7 por voz:** Di **"Jarvis"** (o **"Hey Jarvis"**). Suena un tono ascendente cuando empieza a escucharte (ícono azul) y un tono descendente cuando termina de escucharte.
- **Acceso total al sistema:** Ejecutar comandos PowerShell, crear/editar/mover archivos, leer/escribir el portapapeles, controlar ventanas y usar ratón/teclado con visión multimodal (cuadrícula de coordenadas reales).
- **Apps, juegos y archivos recientes:** Abre programas de escritorio, apps de Microsoft Store (`shell:AppsFolder`), accesos directos de juegos `.url`/`.lnk` (Steam/Epic), y archivos recientes de SolidWorks, Word, Excel, PowerPoint, VS Code y Windows Recent.
- **WhatsApp Desktop y Spotify:** Lee chats con visión, responde o reenvía mensajes adaptados en WhatsApp, y reproduce tus playlists propias de *"Tu biblioteca"* o canciones en Spotify.
- **Navegador rápido y persistente:** Abre pestañas al instante en tu Edge habitual (`open_in_my_edge`) o automatiza búsquedas, carritos de compra y webmail vía Playwright/CDP.
- **Sistema de Gems locales y aprendizaje continuo:** Crea/activa perfiles especializados (`.md` en `data/memory/gems/`) y guarda procedimientos aprendidos (`save_app_playbook`).
- **Modo Juego (0 MB VRAM):** Di *"Jarvis, modo juego"* o haz clic derecho en el ícono **J** → *Liberar VRAM ahora*.
- **Seguridad:** Confirmación verbal obligatoria antes de pagar una compra o borrar archivos permanentemente (`delete_file`).

---

## Uso diario

1. **Iniciar Jarvis 24/7 en bandeja del sistema:**
   - Doble clic en **`start_jarvis.vbs`** (o **`start_jarvis.bat`** si quieres ver la consola).
   - Colores del ícono **J**: **Verde** (escuchando) · **Azul** (grabando) · **Púrpura** (pensando) · **Naranja** (ejecutando) · **Turquesa** (hablando) · **Amarillo** (esperando confirmación) · **Gris** (pausado).
2. **Modo texto en terminal:**
   ```powershell
   .\.venv\Scripts\python.exe run_jarvis.py --cli
   ```
3. **Configurar sesiones de Edge (webmail/tiendas):**
   - Ejecuta **`setup_browser_session.bat`** o **`start_edge_jarvis.bat`** (conecta por CDP en 30 ms).
4. **Ajustar micrófono o voz:**
   - Lista tus micrófonos: `.\.venv\Scripts\python.exe run_jarvis.py --list-mics`
   - Edita `config.yaml` (`input_device`, `silence_duration_sec`, `kokoro_voice: "em_alex"` o `"ef_dora"`).

---

## Cómo actualizar a nuevas versiones

Ideal si usas un PC principal como banco de pruebas y otro (ej. portátil) para probar nuevas versiones sin perder tu configuración ni memoria:

### Opción 1: Automática (1 clic)
Haz doble clic en **`update_jarvis.bat`**. El script:
1. Detiene los procesos activos en segundo plano.
2. Respalda tu `config.yaml` en `config.yaml.bak` (conserva tus ajustes personales).
3. Ejecuta `git pull --ff-only origin main`.
4. Actualiza dependencias en `.venv` y refresca los accesos directos con el ícono mandala.
5. Reinicia el servicio de voz 24/7.

### Opción 2: Manual (PowerShell)
```powershell
# 1. Respaldar configuración personal
copy config.yaml config.yaml.bak

# 2. Actualizar código desde GitHub (tus datos en data\memory\ y modelos no se borran)
git stash push -- config.yaml
git pull origin main
git stash pop

# 3. Sincronizar dependencias y accesos directos
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe scripts\setup_shortcuts.py
```

---

## Cómo desinstalar completamente

### Opción 1: Desinstalador interactivo (1 clic)
Haz doble clic en **`uninstall_jarvis.bat`**. Detiene el servicio, quita el inicio automático de Windows, elimina los accesos directos del Escritorio y te pregunta si deseas borrar también:
- `.venv\` y `models\` (entorno Python y voces descargadas)
- `data\memory\`, `data\browser_profile\` y `logs\`
- Modelos pesados de Ollama (`gemma4:e4b`, `gemma4:e2b`)

### Opción 2: Manual (PowerShell)
```powershell
# 1. Detener Jarvis si está corriendo
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 2. Quitar inicio automático del Registro de Windows
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "JarvisLocalAssistant" /f

# 3. Eliminar accesos directos del Escritorio
Remove-Item "$env:USERPROFILE\Desktop\Jarvis.lnk","$env:USERPROFILE\Desktop\Jarvis Chat.lnk" -ErrorAction SilentlyContinue

# 4. (Opcional) Borrar modelos descargados en Ollama para liberar espacio
ollama list
ollama rm gemma4:e4b

# 5. Borrar la carpeta del proyecto (sal primero de ella)
cd ..
Remove-Item -Recurse -Force jarvis-agent
```

---

## Pruebas de verificación

```powershell
.\.venv\Scripts\python.exe tests\run_all_tests.py
```
