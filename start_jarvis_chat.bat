@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encontro .venv. Ejecuta INSTALAR_FACIL.bat primero.
    pause
    exit /b 1
)
echo Abriendo Asistente de IA Local - Studio y Panel de Control...
".venv\Scripts\python.exe" run_jarvis.py --chat %*
if errorlevel 1 pause
