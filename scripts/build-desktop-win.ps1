# QuantDeck desktop build script for Windows
# Usage: .\scripts\build-desktop-win.ps1 [win]
param([string]$Target = "win")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Py = Join-Path $Root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $Py)) {
    Write-Error "ERROR: backend\.venv not found. Run: cd backend; pip install -e '.[dev]'"
    exit 1
}

Write-Host "==> frontend"
Push-Location (Join-Path $Root "frontend")
npm ci
npm run build
Pop-Location

Write-Host "==> backend (PyInstaller)"
$showPyinstaller = & $Py -m pip show pyinstaller 2>&1
if ($LASTEXITCODE -ne 0) {
    & $Py -m pip install "pyinstaller>=6.10"
}
Push-Location $Root
& $Py -m PyInstaller "desktop\pyinstaller\quantdeck.spec" `
    --distpath "build\pyinstaller" --workpath "build\pyinstaller-work" --noconfirm
Pop-Location

Write-Host "==> electron ($Target)"
Push-Location (Join-Path $Root "desktop")
npm install
npm run "dist:$Target"
Pop-Location

Write-Host "Done -> desktop\release\"
