@echo off
cd /d "%~dp0"
echo Abriendo perfil persistente de Microsoft Edge para Jarvis...
".venv\Scripts\python.exe" run_jarvis.py --setup-browser
pause
