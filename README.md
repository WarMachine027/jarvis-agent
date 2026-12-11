# Jarvis — Asistente Personal 24/7 (100% Local para Windows 11)

Agente de voz completamente offline para Windows 11 impulsado por **Google Gemma 4 E4B** (vía Ollama), **openWakeWord**, **faster-whisper**, **Kokoro-82M / Piper TTS** y control autónomo del sistema: aplicaciones de escritorio y Microsoft Store, juegos (`.url`/`.lnk`), Spotify local, WhatsApp Desktop, automatización de Microsoft Edge con sesiones persistentes, PowerShell, archivos recientes universales y visión multimodal de pantalla.

**Sin APIs externas, sin suscripciones ni servicios en la nube.**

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
```

---

## Arquitectura y consumo

| Componente | Tecnología | Ejecución | Consumo aprox. |
|---|---|---|---|
| **Cerebro LLM + Visión** | `gemma4:e4b` en **Ollama** (`num_ctx: 12288`, `think: true`) | GPU (auto-descarga a 0 MB tras 90 s) | ~6.6 GB disco · ~7.7 GB VRAM activo / **0 MB en reposo** |
| **Wake Word 24/7** | **openWakeWord ONNX** (`hey_jarvis_v0.1`) + modo híbrido VAD para *"Jarvis"* | CPU | ~4 MB disco · < 1% CPU total |
| **STT (Voz a Texto)** | **faster-whisper** (`small`, `int8`, CPU) | CPU (0 MB VRAM) | ~480 MB disco · ~600 MB RAM |
| **TTS (Voz humana)** | **Kokoro-82M v1.0 ONNX** (`em_alex` / `ef_dora`, 24 kHz) + respaldo **Piper TTS** | CPU (0 MB VRAM) | ~120 MB disco · ~250 MB RAM |
| **Navegador** | **Microsoft Edge** habitual (`open_in_my_edge`) + **Playwright / CDP** (puerto 9222) | Local Windows 11 | 0 MB navegador extra |
| **Control Total PC** | `pywinauto`, `win32gui`, `pyautogui`, `mss`, PowerShell, registro MRU, teclas Win32 | Local Windows 11 | Mínimo |
| **Bandeja 24/7** | `pystray` + inicio automático opcional en Registro (`HKCU\...\Run`) | Segundo plano | ~20 MB RAM |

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

## Pruebas de verificación

```powershell
.\.venv\Scripts\python.exe tests\run_all_tests.py
```
