$ErrorActionPreference = "Stop"
Push-Location (Split-Path $PSScriptRoot)
try {
    uv run --directory backend --locked ruff check app tests ../scripts
    if ($LASTEXITCODE) { throw "Python lint failed" }
    uv run --directory backend --locked mypy app
    if ($LASTEXITCODE) { throw "Backend type check failed" }
    uv run --directory backend --locked pytest -q
    if ($LASTEXITCODE) { throw "Backend or MCP integration tests failed" }
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE) { throw "Frontend type check or build failed" }
} finally {
    Pop-Location
}
