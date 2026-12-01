# Build dist/n0t_aMuseD.exe (standalone, no Python required).
# Run from the repo root:  .\packaging\build-windows.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "No .venv found; run install.bat first." -ForegroundColor Red
    exit 1
}

& $Python -m pip install --quiet "pyinstaller>=6.10"
& $Python -m PyInstaller packaging\n0t_aMuseD.spec --noconfirm --distpath dist --workpath build

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Copy-Item LICENSE, THIRD_PARTY_LICENSES.md dist\ -Force
Write-Host ""
Write-Host "Built: $Root\dist\n0t_aMuseD.exe" -ForegroundColor Green
Write-Host "Double-click it (or run it) to start the setup wizard."
