@echo off
cd /d "%~dp0"
echo ============================================================================
echo  ASISTENTE DE IA LOCAL - Instalador Automatico 100%% Local para Windows 11
echo ============================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] No se encontro Python 3.11-3.13 en el PATH.
    echo Descargalo desde https://www.python.org/downloads/ y vuelve a ejecutar install.bat
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creando entorno virtual .venv...
    python -m venv .venv
) else (
    echo [1/5] Entorno virtual .venv ya existe.
)

echo [2/5] Actualizando pip e instalando dependencias de Python...
".venv\Scripts\python.exe" -m pip install --upgrade pip wheel setuptools
".venv\Scripts\python.exe" -m pip install -r requirements.txt
".venv\Scripts\python.exe" -m pip install openwakeword --no-deps

echo [3/5] Descargando modelos locales de voz (Kokoro, Piper, openWakeWord, Whisper)...
".venv\Scripts\python.exe" scripts\download_models.py

echo [4/5] Verificando Ollama y descargando modelo Google Gemma 4 E4B...
where ollama >nul 2>nul
if errorlevel 1 (
    echo [AVISO] Ollama no esta en PATH. Instalando via winget...
    winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements --silent
)
ollama pull gemma4:e4b

echo [5/5] Copiando plantilla de perfil si no existe...
if not exist "data\memory\user_profile.md" (
    copy "data\memory\user_profile.example.md" "data\memory\user_profile.md" >nul
)

echo.
echo ============================================================================
echo  INSTALACION COMPLETADA
echo  - Inicia Asistente de IA Local en bandeja del sistema con: start_jarvis.vbs
echo  - O abre Studio + Voz 24/7 con: start_jarvis_chat.vbs
echo ============================================================================
pause
