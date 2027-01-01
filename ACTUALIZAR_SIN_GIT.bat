@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Asistente de IA Local - Actualizar Sin Git

echo ============================================================================
echo   ACTUALIZAR ASISTENTE DE IA LOCAL (Sin Git ni GitHub Desktop)
echo ============================================================================
echo.
echo   Este programa descarga la ultima version directo desde GitHub.
echo   NO borra tu configuracion, tus recuerdos, tus voces ni tus modelos.
echo.

echo [1/4] Cerrando el asistente si estaba abierto...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' -or $_.Name -eq 'AsistenteIALocal-UI.exe' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul

echo [2/4] Guardando copia de seguridad de tu config.yaml...
if exist "config.yaml" copy /Y "config.yaml" "config.yaml.bak" >nul

echo [3/4] Descargando e instalando la ultima version desde GitHub...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop'; " ^
  "$repoDir = (Get-Location).Path; " ^
  "$tmp = Join-Path $env:TEMP ('jarvis_upd_' + [guid]::NewGuid().ToString('N')); " ^
  "New-Item -ItemType Directory -Path $tmp -Force | Out-Null; " ^
  "$zip = Join-Path $tmp 'main.zip'; " ^
  "Write-Host '  Descargando paquete desde GitHub...'; " ^
  "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
  "Invoke-WebRequest -Uri 'https://github.com/WarMachine027/jarvis-agent/archive/refs/heads/main.zip' -OutFile $zip -UseBasicParsing; " ^
  "Write-Host '  Descomprimiendo archivos nuevos...'; " ^
  "Expand-Archive -Path $zip -DestinationPath $tmp -Force; " ^
  "$src = Join-Path $tmp 'jarvis-agent-main'; " ^
  "if (-not (Test-Path $src)) { throw 'No se encontro la carpeta extraida.' }; " ^
  "Write-Host '  Copiando archivos actualizados (conservando tus datos y modelos)...'; " ^
  "& robocopy.exe $src $repoDir /E /IS /IT /R:2 /W:1 /NFL /NDL /NJH /NJS /NC /NS /XD .venv .git models data logs /XF config.yaml config.yaml.bak | Out-Null; " ^
  "$rc = $LASTEXITCODE; " ^
  "try { $sha = (Invoke-RestMethod -Uri 'https://api.github.com/repos/WarMachine027/jarvis-agent/commits/main' -Headers @{'User-Agent'='JarvisUpdater'}).sha; if ($sha) { New-Item -ItemType Directory -Path (Join-Path $repoDir 'data') -Force | Out-Null; Set-Content -Path (Join-Path $repoDir 'data\.installed_commit') -Value $sha -NoNewline } } catch {}; " ^
  "Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue; " ^
  "if ($rc -ge 8) { throw ('robocopy fallo con codigo ' + $rc) }; " ^
  "Write-Host '  OK: Archivos actualizados correctamente.'"

if errorlevel 1 (
    echo.
    echo   [ERROR] No se pudo descargar la actualizacion.
    echo   Revisa tu conexion a internet e intentalo de nuevo.
    pause
    exit /b 1
)

echo [4/4] Actualizando librerias, icono y abriendo el asistente...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
    ".venv\Scripts\python.exe" scripts\setup_shortcuts.py
    start "" wscript.exe "%~dp0start_jarvis_chat.vbs"
) else (
    echo   [AVISO] No encontre .venv. Voy a abrir INSTALAR_FACIL.bat para completarlo...
    call "%~dp0INSTALAR_FACIL.bat"
    exit /b 0
)

echo.
echo ============================================================================
echo   LISTO! Actualizacion completada. Ya puedes usar Asistente de IA Local.
echo ============================================================================
timeout /t 3 /nobreak >nul
pause
