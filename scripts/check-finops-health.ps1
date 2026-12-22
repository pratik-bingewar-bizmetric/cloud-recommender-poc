<#
.SYNOPSIS
    Read-only health check for PostgreSQL, FastAPI /health, FinOps worker, and React frontend.
.DESCRIPTION
    PowerShell 5.1+ compatible health probe. Produces sanitized diagnostics without exposing
    secrets, tokens, passwords, or raw DATABASE_URL strings.
.EXAMPLE
    .\scripts\check-finops-health.ps1
.EXAMPLE
    .\scripts\check-finops-health.ps1 -FrontendPort 5173
#>
[CmdletBinding()]
param(
    [int]$FrontendPort = 3000,
    [int]$BackendPort = 8000,
    [string]$PidFile = "",
    [switch]$Json
)

$ErrorActionPreference = "Stop"

function Resolve-TwoPartPath {
    param([string]$Base, [string]$Child)
    return (Join-Path -Path $Base -ChildPath $Child)
}

function Get-PostgresEndpoint {
    param([string]$RepoRoot)

    $dbHost = "127.0.0.1"
    $dbPort = 5432
    $rawUrl = $env:DATABASE_URL

    if ([string]::IsNullOrWhiteSpace($rawUrl)) {
        $candidateFiles = @(
            (Resolve-TwoPartPath $RepoRoot ".env"),
            (Resolve-TwoPartPath (Resolve-TwoPartPath $RepoRoot "backend") ".env")
        )
        foreach ($envFile in $candidateFiles) {
            if (Test-Path -LiteralPath $envFile) {
                $lines = Get-Content -LiteralPath $envFile -ErrorAction SilentlyContinue
                foreach ($line in $lines) {
                    if ($line -match '^\s*DATABASE_URL\s*=\s*(.+?)\s*$') {
                        $rawUrl = $Matches[1].Trim().Trim('"').Trim("'")
                        break
                    }
                }
            }
            if (-not [string]::IsNullOrWhiteSpace($rawUrl)) {
                break
            }
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($rawUrl)) {
        if ($rawUrl -match '^[a-zA-Z0-9+_-]+://(?:[^/@]+@)?([^:/?#]+)(?::(\d+))?(?:/|$)') {
            $parsedHost = $Matches[1]
            if (-not [string]::IsNullOrWhiteSpace($parsedHost)) {
                if ($parsedHost -eq "localhost") {
                    $dbHost = "127.0.0.1"
                } else {
                    $dbHost = $parsedHost
                }
            }
            if ($Matches.Count -ge 3 -and -not [string]::IsNullOrWhiteSpace($Matches[2])) {
                $parsedPort = 0
                if ([int]::TryParse($Matches[2], [ref]$parsedPort) -and $parsedPort -gt 0) {
                    $dbPort = $parsedPort
                }
            }
        }
    }

    return [PSCustomObject]@{
        Host = $dbHost
        Port = $dbPort
    }
}

function Test-TcpPort {
    param(
        [string]$TargetHost = "127.0.0.1",
        [int]$Port,
        [int]$TimeoutMs = 1500
    )
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $connected) {
            return $false
        }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        if ($null -ne $client) {
            $client.Dispose()
        }
    }
}

$RepoRoot = (Resolve-Path -LiteralPath (Resolve-TwoPartPath $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($PidFile)) {
    $PidFile = Resolve-TwoPartPath $RepoRoot ".finops-pids.json"
}

# 1. PostgreSQL check
$pg = Get-PostgresEndpoint -RepoRoot $RepoRoot
$pgOk = Test-TcpPort -TargetHost $pg.Host -Port $pg.Port
$pgDetail = ("{0}:{1}" -f $pg.Host, $pg.Port)

# 2. FastAPI /health check
$backendOk = $false
$backendDetail = ("http://127.0.0.1:{0}/health unreachable" -f $BackendPort)
try {
    $healthUri = "http://127.0.0.1:$BackendPort/health"
    $healthResp = Invoke-RestMethod -Uri $healthUri -TimeoutSec 2 -ErrorAction Stop
    if ($null -ne $healthResp -and $healthResp.status -eq "ok") {
        $backendOk = $true
        $envLabel = "unknown"
        if ($null -ne $healthResp.environment -and -not [string]::IsNullOrWhiteSpace([string]$healthResp.environment)) {
            $envLabel = [string]$healthResp.environment
        }
        $verLabel = "unknown"
        if ($null -ne $healthResp.version -and -not [string]::IsNullOrWhiteSpace([string]$healthResp.version)) {
            $verLabel = [string]$healthResp.version
        }
        $backendDetail = ("status=ok env={0} version={1}" -f $envLabel, $verLabel)
    }
} catch {
    $backendOk = $false
}

# 3. Worker process check (read-only, sanitized)
$workerOk = $false
$workerPid = 0
$workerSource = "none"

if (Test-Path -LiteralPath $PidFile) {
    try {
        $reg = Get-Content -LiteralPath $PidFile -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
        if ($null -ne $reg -and $null -ne $reg.services -and $null -ne $reg.services.worker -and $null -ne $reg.services.worker.pid) {
            $candPid = [int]$reg.services.worker.pid
            $proc = Get-Process -Id $candPid -ErrorAction SilentlyContinue
            if ($null -ne $proc -and -not $proc.HasExited) {
                $workerOk = $true
                $workerPid = $candPid
                $workerSource = "pidfile"
            }
        }
    } catch {
        # Ignore malformed pidfile in read-only check
    }
}

if (-not $workerOk) {
    try {
        $pyProcs = Get-CimInstance -ClassName Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue
        foreach ($p in $pyProcs) {
            if ($null -ne $p.CommandLine -and $p.CommandLine -like "*cloud_recommender.workers.finops_worker*") {
                $workerOk = $true
                $workerPid = [int]$p.ProcessId
                $workerSource = "process"
                break
            }
        }
    } catch {
        # Fallback if CIM unavailable
    }
}
$workerDetail = $(if ($workerOk) { "running (PID $workerPid, source=$workerSource)" } else { "not running" })

# 4. React frontend readiness check
$frontendOk = $false
$frontendDetail = ("http://127.0.0.1:{0}/ unreachable" -f $FrontendPort)
try {
    $feUri = "http://127.0.0.1:$FrontendPort/"
    $feResp = Invoke-WebRequest -Uri $feUri -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
    if ($feResp.StatusCode -ge 200 -and $feResp.StatusCode -lt 400) {
        $frontendOk = $true
        $frontendDetail = ("http://127.0.0.1:{0}/ HTTP {1}" -f $FrontendPort, $feResp.StatusCode)
    }
} catch {
    if ($FrontendPort -eq 3000 -and (Test-TcpPort -TargetHost "127.0.0.1" -Port 5173)) {
        $frontendDetail = "port 3000 unreachable (side-by-side Vite detected on port 5173)"
    }
}

$overallOk = ($pgOk -and $backendOk -and $workerOk -and $frontendOk)

$report = [ordered]@{
    timestamp = (Get-Date).ToUniversalTime().ToString("o")
    overall   = $(if ($overallOk) { "healthy" } else { "degraded" })
    checks    = [ordered]@{
        postgresql = [ordered]@{ ok = $pgOk; detail = $pgDetail }
        fastapi    = [ordered]@{ ok = $backendOk; detail = $backendDetail }
        worker     = [ordered]@{ ok = $workerOk; detail = $workerDetail }
        frontend   = [ordered]@{ ok = $frontendOk; detail = $frontendDetail }
    }
}

if ($Json) {
    $report | ConvertTo-Json -Depth 5
} else {
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  DBX-FINOPS Health Check (Read-Only, Sanitized)" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan

    $rows = @(
        [PSCustomObject]@{ Name = "PostgreSQL"; Ok = $pgOk; Detail = $pgDetail },
        [PSCustomObject]@{ Name = "FastAPI"; Ok = $backendOk; Detail = $backendDetail },
        [PSCustomObject]@{ Name = "FinOps Worker"; Ok = $workerOk; Detail = $workerDetail },
        [PSCustomObject]@{ Name = "React Frontend"; Ok = $frontendOk; Detail = $frontendDetail }
    )

    foreach ($row in $rows) {
        $badge = $(if ($row.Ok) { "[OK]" } else { "[DOWN]" })
        $color = $(if ($row.Ok) { "Green" } else { "Red" })
        Write-Host ("  {0,-7} {1,-16} : {2}" -f $badge, $row.Name, $row.Detail) -ForegroundColor $color
    }
    Write-Host "============================================================" -ForegroundColor Cyan
}

if ($overallOk) {
    exit 0
}
exit 1
