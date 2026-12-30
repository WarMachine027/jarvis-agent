param(
    [string]$OutExe = ""
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutExe) {
    $OutExe = Join-Path $RepoRoot "dist\Asistente_IA_Local_Setup.exe"
}
$OutDir = Split-Path -Parent $OutExe
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) {
    throw "No se encontro csc.exe (.NET Framework 4.x) en $Csc"
}

$Src = Join-Path $PSScriptRoot "AsistenteIALocalSetup.cs"
$Ico = Join-Path $PSScriptRoot "app_icon.ico"
if (-not (Test-Path $Ico)) {
    $Ico = Join-Path $RepoRoot "jarvis\ui\jarvis_mandala_themed.ico"
}
$ArgsList = @(
    "/nologo",
    "/target:winexe",
    "/optimize+",
    "/platform:x64",
    "/utf8output",
    "/r:System.dll",
    "/r:System.Core.dll",
    "/r:System.Drawing.dll",
    "/r:System.Windows.Forms.dll",
    "/r:System.Management.dll",
    "/r:System.IO.Compression.FileSystem.dll",
    "/out:$OutExe"
)
if (Test-Path $Ico) {
    $ArgsList += "/win32icon:$Ico"
}
$ArgsList += $Src

Write-Host "Compilando instalador nativo Windows (.NET 4.x)..."
& $Csc @ArgsList
if ($LASTEXITCODE -ne 0) {
    throw "Fallo la compilacion de $Src (exit $LASTEXITCODE)"
}
$Info = Get-Item $OutExe
Write-Host ("OK: " + $Info.FullName + " (" + [math]::Round($Info.Length / 1KB, 1) + " KB)")
