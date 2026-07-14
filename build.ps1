# Build a one-file FinalHitTracker.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "Creating venv..."
    py -3.12 -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip install pyinstaller
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm FinalHitTracker.spec

Write-Host ""
Write-Host "Done. Run: .\dist\FinalHitTracker.exe"
