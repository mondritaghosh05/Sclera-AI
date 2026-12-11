<#
.SYNOPSIS
  Starts ScleraAI (FastAPI + built React SPA) on 127.0.0.1:8000 and opens a public Cloudflare Quick Tunnel.
#>
$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$PythonExe = Join-Path $RootDir "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Backend virtual environment not found at $PythonExe"
    exit 1
}

# Build frontend if dist/index.html is missing
$DistIndex = Join-Path $RootDir "frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    Write-Host "Building frontend production bundle..." -ForegroundColor Cyan
    npm --prefix frontend run build
}

# Locate cloudflared
$Cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
if (-not $Cloudflared) {
    $Candidates = @(
        "C:\Program Files (x86)\cloudflared\cloudflared.exe",
        "C:\Program Files\cloudflared\cloudflared.exe"
    )
    $Cloudflared = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Cloudflared) {
    Write-Host "cloudflared not found. Installing via winget..." -ForegroundColor Yellow
    winget install --id Cloudflare.cloudflared --accept-package-agreements --accept-source-agreements
    $Cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
}

Write-Host "Starting ScleraAI FastAPI backend on http://127.0.0.1:8000..." -ForegroundColor Cyan
$BackendProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -PassThru -NoNewWindow

try {
    # Wait for /api/health
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
            if ($h.status -eq "ok") { break }
        } catch {}
    }

    Write-Host "Starting Cloudflare Quick Tunnel -> http://localhost:8000 (Ctrl+C to stop)..." -ForegroundColor Green
    & $Cloudflared tunnel --url http://localhost:8000
} finally {
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Write-Host "Stopping FastAPI backend..." -ForegroundColor Yellow
        Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
