@echo off
cd /d "%~dp0"
echo Iniciando Jarvis 24/7 (100%% local)...
".venv\Scripts\python.exe" run_jarvis.py %*
if errorlevel 1 pause
