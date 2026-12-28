# Asistente de IA Local · Studio (Tauri v2)

Interfaz nativa ligera en **Tauri v2 (Rust + TypeScript + HTML5 Canvas 2D)** para el panel de control de `Asistente de IA Local`, conectada estrictamente por loopback (`127.0.0.1`) con token efímero por sesión al backend Python (`jarvis/core/api_server.py` + `jarvis/core/studio_api.py`).

## Qué incluye
- **18 modos matemáticos audio-reactivos** (`src/mandala.ts`) portados 1:1 desde `jarvis/ui/neural_mandala.py` (60 FPS nativo, auto-pausa al minimizar/ocultar).
- **Layout 1:1** con header dinámico, área conversacional (`stacked` / `user_right` / `ai_right`), arrastrar y soltar archivos, pegado `Ctrl+V` de imágenes, consola inferior colapsable/redimensionable y barra de estado.
- **Las 5 pestañas completas:** `Modelo`, `Voz`, `Skills`, `Tema` y `Sistema`.
- **Modales oscuros:** Gestor de Modelos Ollama (filtros + slider de VRAM), Gestor de Voces en 1 clic (sincronización incremental y limpieza), Centro de Ayuda Q&A, Actualizador GitHub (`⟳ Actualizar`), Diagnóstico Doctor, Phone Link (`/hud`), Guía Skills/MCP.
- **Bandeja nativa + 4 atajos globales en Rust** (`ctrl+space`, `ctrl+alt+c`, `ctrl+alt+p`, `ctrl+alt+j`) sin hilos Win32 extra en Python.
- **Ventanas auxiliares ligeras transparentes:** Orbe flotante (`orb.html`) y cápsula HUD Piloto (`pilot.html`).
- **Fallback automático a Tkinter** si el binario Tauri no está presente (`python run_jarvis.py --chat --ui tkinter`).

## Requisitos para compilar (solo desarrollo)
1. **Rust / Cargo** (`winget install Rustlang.Rustup`)
2. **Node.js LTS** (`winget install OpenJS.NodeJS.LTS`)
3. **Visual Studio Build Tools C++** (`Microsoft.VisualStudio.Workload.VCTools`)

*(Los usuarios finales en portátil NO necesitan Rust/MSVC ni consola: el actualizador `⟳ Actualizar` descarga el binario ligero `bin/AsistenteIALocal-UI.exe` directamente desde el GitHub Release `tauri-ui-v1`.)*

## Compilar binario liviano
```powershell
cd ui_tauri
npm install
npm run tauri:build
```
El ejecutable optimizado (`opt-level="s"`, `lto=true`, `strip=true`) queda en:
`ui_tauri/src-tauri/target/release/asistente-ia-local-ui.exe`
