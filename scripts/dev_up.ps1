<#
.SYNOPSIS
  Sobe Streamlit + API REST de observabilidade do MAP em dev (CSV backend).

.DESCRIPTION
  Wrapper que elimina a friccao de rodar o app em dev:
    - Detecta o worktree atual (raiz do git worktree onde o script vive).
    - Resolve o caminho do .venv via ``git rev-parse --git-common-dir``
      (worktrees compartilham o venv do main project).
    - Sobe Streamlit (porta 8501) E a API REST (porta 8765) com
      DCLINIQUE_BACKEND=csv default (dev offline, com auto-detect
      via data_layer).
    - Sem erros triviais: caminho do venv, caminho do worktree,
      e backend sao resolvidos automaticamente.

.PARAMETER Backend
  'csv' (default — dev offline, data/csv/) ou 'postgres' (PRD, requer NEON_DSN).

.PARAMETER OnlyStreamlit
  Sobe so o Streamlit (sem API).

.PARAMETER OnlyApi
  Sobe so a API (sem Streamlit).

.PARAMETER Port
  Porta da API (default 8765). Streamlit fica na 8501 (default).

.EXAMPLE
  pwsh scripts/dev_up.ps1
  # Sobe Streamlit + API com CSV backend.

.EXAMPLE
  pwsh scripts/dev_up.ps1 -OnlyStreamlit
  # Sobe so Streamlit (mais rapido para debug de UI).

.EXAMPLE
  pwsh scripts/dev_up.ps1 -Backend postgres
  # Usa Postgres (NEON_DSN deve estar em env ou .env.local).
#>

[CmdletBinding()]
param(
    [ValidateSet("csv", "postgres")]
    [string]$Backend = "csv",

    [switch]$OnlyStreamlit,
    [switch]$OnlyApi,

    [int]$Port = 8765
)

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# 1. Detectar worktree dir (raiz deste script).
# ---------------------------------------------------------------------------
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorktreeDir = Split-Path -Parent $ScriptDir  # pai de scripts/

# ---------------------------------------------------------------------------
# 2. Resolver .venv: estrategia em 3 camadas.
#
#    Camada 1 — worktree-local (caso raro de .venv/ dentro do worktree).
#    Camada 2 — main project via ``git rev-parse --git-common-dir``.
#               Worktrees compartilham o .git do main; o caminho para
#               o .venv do main e' o parent desse .git. Funciona em
#               qualquer profundidade de worktree.
#    Camada 3 — fallback: subir ate 5 niveis procurando .venv.
# ---------------------------------------------------------------------------
$PythonExe = $null
$VenvLocation = $null

# Camada 1
$worktreeVenv = Join-Path $WorktreeDir ".venv/Scripts/python.exe"
if (Test-Path $worktreeVenv) {
    $PythonExe = $worktreeVenv
    $VenvLocation = "worktree-local"
}

# Camada 2
if (-not $PythonExe) {
    $gitCommonDir = & git -C $WorktreeDir rev-parse --git-common-dir 2>$null
    if ($LASTEXITCODE -eq 0 -and $gitCommonDir) {
        $mainProjectRoot = (Resolve-Path $gitCommonDir).Path | Split-Path -Parent
        $mainVenv = Join-Path $mainProjectRoot ".venv/Scripts/python.exe"
        if (Test-Path $mainVenv) {
            $PythonExe = $mainVenv
            $VenvLocation = "main project (via git rev-parse)"
        }
    }
}

# Camada 3
if (-not $PythonExe) {
    for ($i = 1; $i -le 5; $i++) {
        $rel = "..\" * $i + ".venv/Scripts/python.exe"
        $candidate = Join-Path $WorktreeDir $rel
        try {
            $resolved = Resolve-Path $candidate -ErrorAction Stop
            if (Test-Path $resolved) {
                $PythonExe = $resolved.Path
                $VenvLocation = "fallback (subiu $i niveis)"
                break
            }
        } catch {}
    }
}

if (-not $PythonExe) {
    Write-Host "[ERRO] .venv nao encontrado em nenhuma das 3 camadas." -ForegroundColor Red
    Write-Host "  Tentou:" -ForegroundColor Yellow
    Write-Host "    1. Worktree-local: $WorktreeDir\.venv\Scripts\python.exe"
    Write-Host "    2. Main project (via git rev-parse --git-common-dir)"
    Write-Host "    3. Fallback subindo 1..5 niveis a partir de $WorktreeDir"
    Write-Host ""
    Write-Host "  Setup (rode uma vez no main project):" -ForegroundColor Yellow
    Write-Host "    cd 'C:\Users\dmene\Projetos\innovai\git\cli_dclinique'"
    Write-Host "    python -m venv .venv"
    Write-Host "    .venv/Scripts/Activate.ps1"
    Write-Host "    pip install -r requirements.txt"
    exit 1
}

Write-Host "[dev_up] venv: $VenvLocation" -ForegroundColor DarkGray
Write-Host "[dev_up] venv path: $PythonExe" -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# 3. Validar pacotes essenciais (fastapi/uvicorn/streamlit/pandas).
# ---------------------------------------------------------------------------
try {
    & $PythonExe -c "import fastapi, uvicorn, streamlit, pandas" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERRO] Dependencias faltando no venv." -ForegroundColor Red
        Write-Host "  Rode: & '$PythonExe' -m pip install -r '$WorktreeDir/requirements.txt'"
        exit 2
    }
} catch {
    Write-Host "[ERRO] Falha ao validar deps: $_" -ForegroundColor Red
    exit 2
}

# ---------------------------------------------------------------------------
# 4. Setar DCLINIQUE_BACKEND + cwd do worktree.
# ---------------------------------------------------------------------------
$env:DCLINIQUE_BACKEND = $Backend
Set-Location $WorktreeDir
Write-Host "[dev_up] worktree: $WorktreeDir" -ForegroundColor DarkGray
Write-Host "[dev_up] backend:  $Backend (auto-detect tambem funciona se omitido)" -ForegroundColor DarkGray

# ---------------------------------------------------------------------------
# 5. Subir Streamlit + API em jobs paralelos.
# ---------------------------------------------------------------------------
$jobs = @()

if (-not $OnlyApi) {
    Write-Host "[dev_up] subindo Streamlit em http://localhost:8501 ..." -ForegroundColor Cyan
    $jobs += Start-Job -ScriptBlock {
        param($py, $cwd)
        Set-Location $cwd
        & $py -m streamlit run app.py 2>&1
    } -ArgumentList $PythonExe, $WorktreeDir
}

if (-not $OnlyStreamlit) {
    Write-Host "[dev_up] subindo API REST em http://127.0.0.1:$Port ..." -ForegroundColor Cyan
    $jobs += Start-Job -ScriptBlock {
        param($py, $cwd, $port)
        Set-Location $cwd
        & $py scripts/run_api.py --port $port 2>&1
    } -ArgumentList $PythonExe, $WorktreeDir, $Port
}

# ---------------------------------------------------------------------------
# 6. Cleanup on Ctrl+C.
# ---------------------------------------------------------------------------
$cleanup = {
    Write-Host ""
    Write-Host "[dev_up] Encerrando jobs..." -ForegroundColor Yellow
    Get-Job | Stop-Job -PassThru | Remove-Job -Force
    exit 0
}
Register-EngineEvent -SourceIdentifier Console_Cancel -Action $cleanup | Out-Null

# ---------------------------------------------------------------------------
# 7. Stream output dos jobs ate' um deles (ou Ctrl+C) terminar.
# ---------------------------------------------------------------------------
Write-Host ""
Write-Host "[dev_up] rodando. Ctrl+C para parar." -ForegroundColor Green
Write-Host "  Streamlit: http://localhost:8501" -ForegroundColor Green
Write-Host "  API:       http://127.0.0.1:$Port/health" -ForegroundColor Green
Write-Host ""

try {
    while ($jobs.Count -gt 0) {
        foreach ($j in @($jobs)) {
            $output = Receive-Job -Job $j -Keep 2>&1
            if ($output) { $output | ForEach-Object { Write-Host $_ } }
            $state = Get-Job -Id $j.Id
            if ($state.State -in @("Completed", "Failed", "Stopped")) {
                Write-Host "[dev_up] job $($j.Id) terminou ($($state.State))." -ForegroundColor Yellow
                Remove-Job -Job $j -Force
                $jobs = $jobs | Where-Object { $_.Id -ne $j.Id }
            }
        }
        Start-Sleep -Milliseconds 200
    }
} finally {
    Get-Job | Stop-Job -PassThru | Remove-Job -Force -ErrorAction SilentlyContinue
}

Write-Host "[dev_up] todos os jobs encerraram." -ForegroundColor Yellow