@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Desinstalador de Asistente de IA Local (Windows 11)
echo ========================================================
echo.

echo [1/4] Deteniendo procesos activos de Asistente de IA Local...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_jarvis\.py' -or $_.Name -eq 'AsistenteIALocal-UI.exe' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

echo [2/4] Quitando inicio automatico y entrada de Programas instalados...
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "JarvisLocalAssistant" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\AsistenteIALocal" /f >nul 2>&1

echo [3/4] Eliminando accesos directos del Escritorio y Menu Inicio...
powershell -NoProfile -Command "$d = [Environment]::GetFolderPath('Desktop'); $p = [Environment]::GetFolderPath('Programs'); foreach ($n in @('Asistente de IA Local.lnk','Jarvis.lnk','Jarvis Chat.lnk','Jarvis Studio.lnk','Jarvis Local Agent.lnk')) { Remove-Item -LiteralPath (Join-Path $d $n) -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath (Join-Path $p $n) -Force -ErrorAction SilentlyContinue }"
if exist "%USERPROFILE%\Desktop\Asistente de IA Local.lnk" del /F /Q "%USERPROFILE%\Desktop\Asistente de IA Local.lnk"
if exist "%USERPROFILE%\Desktop\Jarvis.lnk" del /F /Q "%USERPROFILE%\Desktop\Jarvis.lnk"
if exist "%USERPROFILE%\Desktop\Jarvis Chat.lnk" del /F /Q "%USERPROFILE%\Desktop\Jarvis Chat.lnk"

echo [4/4] Opciones adicionales de limpieza:
set /p DEL_ENV="¿Eliminar entorno virtual (.venv) y modelos de voz (models\)? [s/N]: "
if /I "%DEL_ENV%"=="s" (
    if exist ".venv" rd /S /Q ".venv"
    if exist "models" rd /S /Q "models"
    echo   - .venv y models eliminados.
)

set /p DEL_DATA="¿Eliminar perfil personal, memoria y logs (data\memory, logs, browser_profile)? [s/N]: "
if /I "%DEL_DATA%"=="s" (
    if exist "data\memory" rd /S /Q "data\memory"
    if exist "data\browser_profile" rd /S /Q "data\browser_profile"
    if exist "logs" rd /S /Q "logs"
    echo   - Datos locales eliminados.
)

set /p DEL_OLLAMA="¿Eliminar tambien modelos pesados de Ollama (gemma4:e4b, gemma4:e2b, qwen3:1.7b)? [s/N]: "
if /I "%DEL_OLLAMA%"=="s" (
    ollama rm gemma4:e4b >nul 2>&1
    ollama rm gemma4:e2b >nul 2>&1
    ollama rm qwen3:1.7b >nul 2>&1
    echo   - Modelos de Ollama indicados eliminados (usa 'ollama list' para ver si quedan otros).
)

echo.
echo Desinstalacion completada.
echo Si deseas borrar por completo el codigo fuente, elimina manualmente la carpeta:
echo   %cd%
echo.
pause
