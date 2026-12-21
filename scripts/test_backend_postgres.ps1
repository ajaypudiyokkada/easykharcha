# Backend tests against Postgres (what production runs), using the Postgres in docker-compose.yml.
#   powershell -File scripts\test_backend_postgres.ps1                 (the whole suite)
#   powershell -File scripts\test_backend_postgres.ps1 countimport     (one or more apps)
# Needs Docker. SQLite hides errors Postgres raises (row locks on outer joins, number sizes).

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $venvPython)) {
    Write-Error "No venv at $venvPython - see README for the setup commands."
    exit 1
}

Push-Location $root
try {
    docker compose up -d --wait postgres
    if ($LASTEXITCODE -ne 0) { exit 1 }
    & $venvPython -m pip install --quiet psycopg2-binary==2.9.10
    if ($LASTEXITCODE -ne 0) { exit 1 }

    $env:DATABASE_URL = 'postgres://easykharcha:easykharcha@localhost:5432/easykharcha'
    Set-Location (Join-Path $root 'backend')
    & $venvPython manage.py test --noinput @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
