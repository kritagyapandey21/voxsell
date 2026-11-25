# Windows equivalent of the Makefile:  .\dev.ps1 demo
#   .\dev.ps1 check          full pre-interview check against Docker
#   .\dev.ps1 check -Local   same, but against DATABASE_URL/REDIS_URL in .env (Neon/Supabase + Upstash)
#   .\dev.ps1 sim                         run every persona through the text simulator
#   .\dev.ps1 sim -Persona skeptical_cfo  run one persona
#   .\dev.ps1 eval                        retrieval eval: hit@1/hit@3 on 15 labelled questions + weight grid
param(
    [ValidateSet("setup", "up", "down", "migrate", "seed", "demo", "check", "sim", "eval", "logs", "test", "psql", "reset")]
    [string]$Task = "demo",
    [switch]$Local,
    [string]$Persona = ""
)

function Invoke-Setup { if (-not (Test-Path .env)) { Copy-Item .env.example .env } }
function Invoke-Up { Invoke-Setup; docker compose up -d --build; if ($LASTEXITCODE -ne 0) { exit 1 } }
function Invoke-Migrate { docker compose exec api alembic upgrade head }
function Invoke-Seed { docker compose exec api python -m scripts.seed }

function Invoke-Check {
    if ($Local) {
        Invoke-Setup
        Push-Location backend
        & .\.venv\Scripts\python.exe -m scripts.check
        $code = $LASTEXITCODE
        Pop-Location
        exit $code
    }
    Invoke-Up
    docker compose exec -T api python -m scripts.check
    if ($LASTEXITCODE -ne 0) { exit 1 }
    # Also prove the API answers through the published port, as the browser will reach it.
    Invoke-RestMethod http://localhost:8000/health | ConvertTo-Json -Compress
}

switch ($Task) {
    "setup"   { Invoke-Setup }
    "up"      { Invoke-Up }
    "down"    { docker compose down }
    "migrate" { Invoke-Migrate }
    "seed"    { Invoke-Seed }
    "demo"    { Invoke-Up; Invoke-Migrate; Invoke-Seed; Write-Host "VoxSell API is up: http://localhost:8000/docs" }
    "check"   { Invoke-Check }
    "sim"     {
        $simArgs = if ($Persona) { @("--persona", $Persona) } else { @("--all") }
        docker compose exec api python simulate_call.py @simArgs
    }
    "eval"    { docker compose exec api python -m scripts.eval_retrieval }
    "logs"    { docker compose logs -f api }
    "test"    { docker compose exec api pytest -q }
    "psql"    { docker compose exec db psql -U voxsell voxsell }
    "reset"   { docker compose down -v }
}
