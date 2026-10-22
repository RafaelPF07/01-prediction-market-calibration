# Idempotent project setup for Windows PowerShell. Safe to run repeatedly.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is not installed. Install it with:" -ForegroundColor Yellow
    Write-Host '  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    Write-Host "Then open a new terminal and run .\setup.ps1 again."
    exit 1
}

Write-Host "Installing dependencies..." -ForegroundColor Cyan
uv sync
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example" -ForegroundColor Green
}

if (-not (Test-Path ".git")) {
    if (Get-Command git -ErrorAction SilentlyContinue) {
        git init | Out-Null
        git add -A
        git commit -m "chore: initial scaffold" | Out-Null
        Write-Host "Initialised git repository with an initial commit" -ForegroundColor Green
    } else {
        Write-Host "git not found; skipping repository setup" -ForegroundColor Yellow
    }
}

Write-Host "Running tests..." -ForegroundColor Cyan
uv run pytest -q
exit $LASTEXITCODE
