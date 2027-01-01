@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encontro .venv. Ejecuta INSTALAR_FACIL.bat primero.
    pause
    exit /b 1
)
echo Iniciando Asistente de IA Local 24/7 (100%% local)...
".venv\Scripts\python.exe" run_jarvis.py %*
if errorlevel 1 pause
