@echo off
cd /d "%~dp0"
echo Abriendo Jarvis Chat y Panel de Control...
".venv\Scripts\python.exe" run_jarvis.py --chat %*
if errorlevel 1 pause
