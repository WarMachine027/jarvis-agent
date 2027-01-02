@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Asistente de IA Local - Instalador Facil (Sin Comandos)

echo ============================================================================
echo   BIENVENIDO AL ASISTENTE DE IA LOCAL (Instalacion Facil con Doble Clic)
echo ============================================================================
echo.
echo   No necesitas Git, ni GitHub Desktop, ni saber usar comandos.
echo   Solo sigue lo que aparece en pantalla y espera a que termine cada paso.
echo   Si Windows pide permiso (ventana azul o amarilla), pulsa "Si" o "Permitir".
echo.
echo   (Puedes cerrar esta ventana en cualquier momento si cambias de opinion.)
echo.
pause

echo.
echo [Paso 1 de 6] Revisando que tengas Python (3.11 a 3.13)...
set "PY_CMD="
for %%V in (3.13 3.12 3.11) do (
    if not defined PY_CMD (
        py -%%V -c "import sys; print(sys.version)" >nul 2>nul
        if not errorlevel 1 set "PY_CMD=py -%%V"
    )
)
if not defined PY_CMD (
    python -c "import sys; raise SystemExit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo   Python no esta instalado. Intentando instalar Python 3.13 automaticamente...
    where winget >nul 2>nul
    if not errorlevel 1 (
        winget install --id Python.Python.3.13 -e --accept-package-agreements --accept-source-agreements --silent
        echo.
        echo   Intentando detectar el Python recien instalado...
        set "PATH=%LOCALAPPDATA%\Programs\Python\Python313;%LOCALAPPDATA%\Programs\Python\Python313\Scripts;%PATH%"
        py -3.13 -c "import sys" >nul 2>nul
        if not errorlevel 1 set "PY_CMD=py -3.13"
        if not defined PY_CMD (
            if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PY_CMD="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        )
    )
)

if not defined PY_CMD (
    echo.
    echo   [AVISO] No se pudo instalar Python solo.
    echo   Voy a abrir la pagina oficial de Python en tu navegador.
    echo   1^) Descarga Python 3.13 para Windows.
    echo   2^) Al abrir el instalador, MARCA la casilla "Add python.exe to PATH".
    echo   3^) Pulsa "Install Now".
    echo   4^) Cuando termine, vuelve a dar doble clic a INSTALAR_FACIL.bat
    echo.
    start "" "https://www.python.org/downloads/"
    pause
    exit /b 1
)
echo   OK: Python encontrado (%PY_CMD%).

echo.
echo [Paso 2 de 6] Revisando Ollama (el motor que hace funcionar la IA en tu PC)...
where ollama >nul 2>nul
if errorlevel 1 (
    if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
        set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
    )
)
where ollama >nul 2>nul
if errorlevel 1 (
    echo   Ollama no esta instalado. Instalando automaticamente...
    where winget >nul 2>nul
    if not errorlevel 1 (
        winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements --silent
        if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
            set "PATH=%LOCALAPPDATA%\Programs\Ollama;%PATH%"
        )
    )
)
where ollama >nul 2>nul
if errorlevel 1 (
    echo.
    echo   [AVISO] No se pudo instalar Ollama solo.
    echo   Voy a abrir la pagina oficial de Ollama en tu navegador.
    echo   Descargalo, instalalo con "Install" y vuelve a dar doble clic a INSTALAR_FACIL.bat
    echo.
    start "" "https://ollama.com/download"
    pause
    exit /b 1
)
echo   OK: Ollama listo.

echo.
echo [Paso 3 de 6] Preparando entorno privado (.venv) e instalando librerias...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo   [ERROR] No se pudo crear .venv. Intenta cerrar otros programas y reintentar.
        pause
        exit /b 1
    )
)
set "VENV_PY=.venv\Scripts\python.exe"
"%VENV_PY%" -m pip install --upgrade pip wheel setuptools
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo   [ERROR] Fallo la instalacion de requirements.txt. Revisa tu conexion e intentalo de nuevo.
    pause
    exit /b 1
)
"%VENV_PY%" -m pip install openwakeword --no-deps
echo   OK: Librerias listas.

echo.
echo [Paso 4 de 6] Descargando las voces locales (puede tardar unos minutos segun tu internet)...
set "HF_HUB_DISABLE_XET=1"
"%VENV_PY%" scripts\download_models.py
echo   OK: Voces locales descargadas.

echo.
echo [Paso 5 de 6] Eligiendo el cerebro de IA adecuado para tu computador...
set "AUTO_MODEL=qwen3:1.7b"
set "GPU_DETECTED=0"
where nvidia-smi >nul 2>nul
if not errorlevel 1 (
    set "GPU_DETECTED=1"
    set "AUTO_MODEL=gemma4:e4b"
)
if "!GPU_DETECTED!"=="1" (
    echo   Detecte una tarjeta grafica NVIDIA en tu PC. Recomendado: gemma4:e4b ^(mas inteligente^).
) else (
    echo   Parece un portatil sin tarjeta NVIDIA. Recomendado: qwen3:1.7b ^(rapido y ligero^).
)
echo.
echo   Elige una opcion y pulsa ENTER:
echo     [1] Portatil / PC normal  ^(qwen3:1.7b - rapido y liviano, ~1.4 GB^)
echo     [2] PC potente con NVIDIA ^(gemma4:e4b - maxima calidad, ~6.6 GB^)
echo     [3] Portatil con Google   ^(gemma4:e2b - equilibrado, ~4.6 GB^)
echo.
set "MODEL_CHOICE="
set /p "MODEL_CHOICE=  Tu opcion (ENTER = recomendado !AUTO_MODEL!): "
set "CHOSEN_MODEL=!AUTO_MODEL!"
if "!MODEL_CHOICE!"=="1" set "CHOSEN_MODEL=qwen3:1.7b"
if "!MODEL_CHOICE!"=="2" set "CHOSEN_MODEL=gemma4:e4b"
if "!MODEL_CHOICE!"=="3" set "CHOSEN_MODEL=gemma4:e2b"

echo.
echo   Iniciando Ollama y descargando modelo !CHOSEN_MODEL! (si ya lo tienes, sera instantaneo)...
powershell -NoProfile -Command "try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null } catch { Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden; Start-Sleep -Seconds 3 }"
ollama pull !CHOSEN_MODEL!

echo.
echo [Paso 6 de 6] Creando tu perfil y el acceso directo en el Escritorio...
echo.
set "NODE_CHOICE="
set /p "NODE_CHOICE=  (Opcional) Deseas instalar Node.js LTS para conectar MCPs como Canva/Figma? [s/N]: "
if /i "!NODE_CHOICE!"=="s" (
    where node >nul 2>nul
    if errorlevel 1 (
        where winget >nul 2>nul
        if not errorlevel 1 (
            echo   Instalando Node.js LTS via winget...
            winget install --id OpenJS.NodeJS.LTS -e --accept-package-agreements --accept-source-agreements --silent
        ) else (
            echo   [AVISO] No se encontro winget. Descarga Node.js desde https://nodejs.org/
        )
    ) else (
        echo   OK: Node.js ya esta instalado.
    )
)
if not exist "data\memory\user_profile.md" (
    if not exist "data\memory" mkdir "data\memory"
    copy "data\memory\user_profile.example.md" "data\memory\user_profile.md" >nul
)
if not exist "config.yaml" (
    "%VENV_PY%" -c "from jarvis.config import JarvisConfig, save_config; c=JarvisConfig(); c.llm.model='!CHOSEN_MODEL!'; c.llm.num_ctx=(4096 if '!CHOSEN_MODEL!'=='qwen3:1.7b' else 8192); c.llm.think=False; save_config(c, 'config.yaml')"
)
"%VENV_PY%" scripts\setup_shortcuts.py

echo.
echo ============================================================================
echo   LISTO! INSTALACION COMPLETADA CON EXITO
echo.
echo   Ya tienes el icono "Asistente de IA Local" en tu Escritorio.
echo   Desde ahora solo dale DOBLE CLIC a ese icono para usarlo.
echo   Voy a abrir el asistente por primera vez ahora mismo...
echo ============================================================================
start "" wscript.exe "%~dp0start_jarvis_chat.vbs"
timeout /t 3 /nobreak >nul
pause
