$ErrorActionPreference = "Stop"
Push-Location (Split-Path $PSScriptRoot)
try {
    if (-not (Test-Path -LiteralPath .env)) {
        backend/.venv/Scripts/python.exe -c "from secrets import token_hex; f=open('.env','x'); print('TWIGGY_ADMIN_PASSWORD='+token_hex(32), 'TWIGGY_PASSWORD='+token_hex(32), sep=chr(10),file=f); f.close()"
        if ($LASTEXITCODE) { throw "Could not initialize the local database secrets" }
    }
    docker compose up -d --wait db
    if ($LASTEXITCODE) { throw "Check Docker Desktop and .env" }
    uv run --directory backend --locked alembic upgrade head
    if ($LASTEXITCODE) { throw "Database migration failed" }
} finally {
    Pop-Location
}
