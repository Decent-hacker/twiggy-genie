$ErrorActionPreference = "Stop"
Push-Location (Split-Path $PSScriptRoot)
try {
    uv sync --directory backend --locked --python 3.12
    if ($LASTEXITCODE) { throw "Backend installation failed" }
    ./scripts/start-db.ps1
    backend/.venv/Scripts/python.exe scripts/download_dataset.py
    if ($LASTEXITCODE) { throw "Dataset download failed" }
    backend/.venv/Scripts/python.exe scripts/seed_database.py
    if ($LASTEXITCODE) { throw "Catalogue import failed" }
    npm.cmd --prefix frontend ci
    if ($LASTEXITCODE) { throw "Frontend installation failed" }
} finally {
    Pop-Location
}
