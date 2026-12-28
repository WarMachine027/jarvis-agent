# Interfaz 100% Nativa en Rust (`eframe` / `egui`)

Interfaz gráfica nativa de **Asistente de IA Local** sin Chromium, sin WebView2, sin Node.js y sin DLLs externas adicionales.

- **Motor gráfico:** `eframe` 0.31 + `egui` 0.31 (`glow` / OpenGL)
- **Comunicación:** HTTP + SSE estrictamente en `127.0.0.1` (`ureq` sin TLS)
- **Bandeja del sistema y atajos globales nativos:** `tray-icon` + `global-hotkey`
- **Binario único:** `bin/AsistenteIALocal-UI.exe` (~3.9 MB, solo DLLs estándar de Windows)
- **Mantiene intacto el motor IA/voz en Python** (Ollama, Whisper, Kokoro, Piper, RVC v2, FAISS, MCP y Skills) y el fallback Tkinter (`python run_jarvis.py --chat --ui tkinter`).

## Cómo compilar en Windows (sin MSVC)

Con Rust (`stable-x86_64-pc-windows-gnu`) y MinGW-w64 (`gcc`, `windres`) en el `PATH`:

```powershell
cd ui_rust
cargo build --release
Copy-Item target\release\asistente-ia-local-ui.exe ..\bin\AsistenteIALocal-UI.exe -Force
```

## Para usuarios finales

No hace falta instalar Rust ni compilar nada: el botón **⟳ Actualizar** del asistente descarga automáticamente `AsistenteIALocal-UI.exe` desde el Release `native-ui-v1` de GitHub y limpia `WebView2Loader.dll` / `ui_tauri/` antiguos.
