# start-local.ps1 — Launch AdPulse Backend (port 8000) & Angular Portal (port 4200) locally
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting AdPulse FastAPI backend on http://127.0.0.1:8000 (LOCAL_DEV_MODE=true)..." -ForegroundColor Cyan
$backendJob = Start-Process -FilePath "$Root\backend\.venv\Scripts\python.exe" `
  -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
  -WorkingDirectory "$Root\backend" `
  -Environment @{ LOCAL_DEV_MODE = "true"; PYTHONPATH = "$Root\backend" } `
  -PassThru -NoNewWindow

Write-Host "Starting AdPulse Angular portal on http://localhost:4200..." -ForegroundColor Cyan
Push-Location "$Root\frontend"
try {
  npm start
} finally {
  Pop-Location
  if ($backendJob -and !$backendJob.HasExited) {
    Stop-Process -Id $backendJob.Id -Force
  }
}
