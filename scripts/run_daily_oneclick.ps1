[CmdletBinding()]
param(
    [string]$Start = "2021-01-01",
    [string]$End = "",
    [ValidateSet("return_first", "balanced")]
    [string]$Objective = "return_first",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Get-ProjectRoot {
    if ($PSScriptRoot -and $PSScriptRoot.Trim().Length -gt 0) {
        $scriptDir = $PSScriptRoot
    }
    else {
        $scriptDir = Split-Path -Parent $PSCommandPath
    }
    return Split-Path -Parent $scriptDir
}

function Resolve-TushareToken {
    if ($env:TUSHARE_TOKEN -and $env:TUSHARE_TOKEN.Trim().Length -gt 0) {
        return $env:TUSHARE_TOKEN.Trim()
    }

    $root = Get-ProjectRoot
    $tokenFile = Join-Path $root ".secrets\tushare_token.txt"
    if (Test-Path $tokenFile) {
        $token = (Get-Content $tokenFile -Raw -Encoding UTF8).Trim()
        if ($token.Length -gt 0) {
            return $token
        }
    }

    throw "Tushare token not found. Set TUSHARE_TOKEN or create .secrets\tushare_token.txt."
}

function Resolve-EndDate([string]$InputEnd) {
    if ($InputEnd -and $InputEnd.Trim().Length -gt 0) {
        return $InputEnd.Trim()
    }
    return (Get-Date -Format "yyyy-MM-dd")
}

$projectRoot = Get-ProjectRoot
$token = Resolve-TushareToken
$endDate = Resolve-EndDate -InputEnd $End

# 动态股票池按月快照缓存 + Tushare 请求超时（避免长时间无响应卡住）
if (-not $env:TUSHARE_DYNAMIC_CACHE_DIR -or $env:TUSHARE_DYNAMIC_CACHE_DIR.Trim().Length -eq 0) {
    $env:TUSHARE_DYNAMIC_CACHE_DIR = "reports/quant_mvp/_dynamic_universe_cache"
}
if (-not $env:TUSHARE_SOCKET_TIMEOUT_SECONDS -or $env:TUSHARE_SOCKET_TIMEOUT_SECONDS.Trim().Length -eq 0) {
    $env:TUSHARE_SOCKET_TIMEOUT_SECONDS = "25"
}

$args = @(
    "scripts/run_quant_daily_pipeline_tushare.py",
    "--token", $token,
    "--start", $Start,
    "--end", $endDate,
    "--objective", $Objective,
    "--run-daily-guard",
    "--run-intraday-ashare",
    "--intraday-frequency", "15m",
    "--intraday-count", "240",
    "--intraday-top-k", "10",
    "--intraday-bootstrap-ashare",
    "--correction-max-profiles", "3",
    "--retries", "2",
    "--retry-sleep", "2"
)

Write-Host "=== Quant Daily One-Click ==="
Write-Host "Project Root : $projectRoot"
Write-Host "Start Date   : $Start"
Write-Host "End Date     : $endDate"
Write-Host "Objective    : $Objective"

if ($DryRun) {
    Write-Host ""
    Write-Host "[DryRun] Command:"
    Write-Host "python $($args -join ' ')"
    exit 0
}

Push-Location $projectRoot
try {
    python @args
    if ($LASTEXITCODE -ne 0) {
        throw "Pipeline failed with exit code $LASTEXITCODE"
    }

    Write-Host ""
    Write-Host "=== Completed. Check ==="
    Write-Host "1) reports/quant_mvp/daily_pipeline_latest/pipeline_summary.json"
    Write-Host "2) reports/quant_mvp/daily_guard_latest.json"
    Write-Host "3) reports/quant_mvp/stock_advice_latest.json"
    Write-Host "4) reports/quant_mvp/intraday_advice_latest.json"
}
finally {
    Pop-Location
}
