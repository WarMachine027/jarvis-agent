@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Actualizando Asistente de IA Local a la ultima version (GitHub)
echo ========================================================
echo.

echo [1/5] Deteniendo procesos en segundo plano de Asistente de IA Local...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' -or $_.Name -eq 'AsistenteIALocal-UI.exe' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul

echo [2/5] Respaldando config.yaml personal...
if exist "config.yaml" (
    copy /Y "config.yaml" "config.yaml.bak" >nul
)

where git >nul 2>nul
if errorlevel 1 (
    for /d %%D in ("%LOCALAPPDATA%\GitHubDesktop\app-*") do (
        if exist "%%D\resources\app\git\cmd\git.exe" set "PATH=%%D\resources\app\git\cmd;%PATH%"
    )
)

where git >nul 2>nul
if errorlevel 1 (
    echo [AVISO] No tienes Git ni GitHub Desktop instalado. Usando modo descarga directa ZIP...
    call "%~dp0ACTUALIZAR_SIN_GIT.bat"
    exit /b %errorlevel%
)
if not exist ".git" (
    echo [AVISO] Esta carpeta se descargo como ZIP ^(sin Git^). Usando modo descarga directa ZIP...
    call "%~dp0ACTUALIZAR_SIN_GIT.bat"
    exit /b %errorlevel%
)

echo [3/5] Descargando cambios desde GitHub (git pull)...
set "STASH_BEFORE="
set "STASH_AFTER="
for /f "delims=" %%H in ('git rev-parse -q --verify refs/stash 2^>nul') do set "STASH_BEFORE=%%H"
git stash push -m "jarvis-auto-backup" >nul 2>&1
for /f "delims=" %%H in ('git rev-parse -q --verify refs/stash 2^>nul') do set "STASH_AFTER=%%H"
git pull --ff-only origin main
if errorlevel 1 (
    echo [ERROR] Fallo git pull. Revisa tu conexion o conflictos locales.
    if defined STASH_AFTER if not "%STASH_AFTER%"=="%STASH_BEFORE%" git stash pop >nul 2>&1
    if exist "config.yaml.bak" copy /Y "config.yaml.bak" "config.yaml" >nul
    pause
    exit /b 1
)
if defined STASH_AFTER if not "%STASH_AFTER%"=="%STASH_BEFORE%" git stash pop >nul 2>&1

echo [4/5] Actualizando dependencias en .venv...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
    ".venv\Scripts\python.exe" scripts\setup_shortcuts.py
) else (
    echo [AVISO] No se encontro .venv. Ejecuta install.bat primero.
)

echo [5/5] Iniciando Asistente de IA Local (Studio y Voz 24/7)...
start "" wscript.exe "%~dp0start_jarvis_chat.vbs"

echo.
echo Actualizacion completada. Tu respaldo quedo en config.yaml.bak.
echo (Tus datos en data\memory\ y tus modelos no fueron tocados.)
pause
