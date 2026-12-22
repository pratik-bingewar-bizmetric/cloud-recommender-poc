<#
.SYNOPSIS
    Starts or reuses the DBX-FINOPS local stack (FastAPI, FinOps worker, React Vite) in PowerShell 5.1+.
.DESCRIPTION
    1. Verifies PostgreSQL availability (port 5432 or DATABASE_URL host:port).
    2. Checks Alembic migration compatibility from backend/.
    3. Starts or reuses FastAPI on 127.0.0.1:<BackendPort> (default 8000).
    4. Starts or reuses independent FinOps worker (cloud_recommender.workers.finops_worker).
    5. Starts or reuses React Vite (frontend-vite) on <FrontendPort> (default 3000 for cutover, 5173 for side-by-side).
    6. Records only owned PIDs in .finops-pids.json and avoids duplicate processes.
    7. Verifies service readiness and opens the browser unless -NoBrowser is set.
.EXAMPLE
    .\scripts\start-finops.ps1
.EXAMPLE
    .\scripts\start-finops.ps1 -FrontendPort 5173 -NoBrowser
#>
[CmdletBinding()]
param(
    [int]$FrontendPort = 3000,
    [int]$BackendPort = 8000,
    [switch]$NoBrowser,
    [switch]$SkipMigrationCheck,
    [string]$PidFile = ""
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
        # Parse only host and port; never log or expose credentials/DSN.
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

function Test-BackendHealth {
    param([int]$Port)
    try {
        $uri = "http://127.0.0.1:$Port/health"
        $resp = Invoke-RestMethod -Uri $uri -TimeoutSec 2 -ErrorAction Stop
        if ($null -ne $resp -and $resp.status -eq "ok") {
            return $true
        }
        return $false
    } catch {
        return $false
    }
}

function Test-FrontendReady {
    param([int]$Port)
    try {
        $uri = "http://127.0.0.1:$Port/"
        $resp = Invoke-WebRequest -Uri $uri -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    } catch {
        return $false
    }
}

function Test-ProcessAlive {
    param([int]$ProcessId)
    if ($ProcessId -le 0) {
        return $false
    }
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    return ($null -ne $proc -and -not $proc.HasExited)
}

function Find-ExistingWorkerPid {
    try {
        $procs = Get-CimInstance -ClassName Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue
        foreach ($p in $procs) {
            if ($null -ne $p.CommandLine -and $p.CommandLine -like "*cloud_recommender.workers.finops_worker*") {
                return [int]$p.ProcessId
            }
        }
    } catch {
        # Fallback if WMI/CIM is restricted
    }
    return 0
}

function Read-PidRegistry {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return @{}
    }
    try {
        $raw = Get-Content -LiteralPath $Path -Raw -ErrorAction Stop
        if ([string]::IsNullOrWhiteSpace($raw)) {
            return @{}
        }
        $obj = $raw | ConvertFrom-Json -ErrorAction Stop
        $map = @{}
        if ($null -ne $obj -and $null -ne $obj.services) {
            foreach ($prop in $obj.services.PSObject.Properties) {
                $map[$prop.Name] = $prop.Value
            }
        }
        return $map
    } catch {
        return @{}
    }
}

function Write-PidRegistry {
    param(
        [string]$Path,
        [hashtable]$Services,
        [int]$BackendPort,
        [int]$FrontendPort
    )
    $payload = [ordered]@{
        schema_version = 1
        updated_at     = (Get-Date).ToUniversalTime().ToString("o")
        backend_port   = $BackendPort
        frontend_port  = $FrontendPort
        services       = $Services
    }
    $json = $payload | ConvertTo-Json -Depth 5
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $json, $utf8NoBom)
}

$RepoRoot = (Resolve-Path -LiteralPath (Resolve-TwoPartPath $PSScriptRoot "..")).Path
$BackendDir = Resolve-TwoPartPath $RepoRoot "backend"
$BackendSrcDir = Resolve-TwoPartPath $BackendDir "src"
$VenvPython = Resolve-TwoPartPath (Resolve-TwoPartPath (Resolve-TwoPartPath $BackendDir ".venv") "Scripts") "python.exe"
$FrontendViteDir = Resolve-TwoPartPath $RepoRoot "frontend-vite"
$LogDir = Resolve-TwoPartPath $RepoRoot "scratch"

if ([string]::IsNullOrWhiteSpace($PidFile)) {
    $PidFile = Resolve-TwoPartPath $RepoRoot ".finops-pids.json"
}

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Error "Backend Python virtual environment not found at: $VenvPython"
    exit 1
}
if (-not (Test-Path -LiteralPath $FrontendViteDir)) {
    Write-Error "React Vite directory not found at: $FrontendViteDir"
    exit 1
}
if (-not (Test-Path -LiteralPath $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  DBX-FINOPS React + FastAPI Stack Launcher" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Verify PostgreSQL availability
$pg = Get-PostgresEndpoint -RepoRoot $RepoRoot
Write-Host ("[1/5] Checking PostgreSQL on {0}:{1}..." -f $pg.Host, $pg.Port)
if (-not (Test-TcpPort -TargetHost $pg.Host -Port $pg.Port)) {
    Write-Error ("PostgreSQL is not reachable at {0}:{1}. Start PostgreSQL before launching FinOps." -f $pg.Host, $pg.Port)
    exit 1
}
Write-Host ("  [OK] PostgreSQL is reachable at {0}:{1}" -f $pg.Host, $pg.Port) -ForegroundColor Green

# 2. Check Alembic migration compatibility
if (-not $SkipMigrationCheck) {
    Write-Host "[2/5] Checking Alembic migration compatibility..."
    Push-Location -LiteralPath $BackendDir
    try {
        $alembicOut = & $VenvPython -m alembic current 2>&1
        $alembicExit = $LASTEXITCODE
        if ($alembicExit -ne 0) {
            Write-Error "Alembic current check failed (exit code $alembicExit). Verify database connectivity and migrations."
            exit 1
        }
        $currentLine = ($alembicOut | Where-Object { $_ -notmatch '^INFO\s+' } | Select-Object -First 1)
        if ([string]::IsNullOrWhiteSpace($currentLine)) {
            Write-Warning "Alembic returned no current revision. Run 'alembic upgrade head' from backend/ if schema is uninitialized."
        } elseif ($currentLine -match '\(head\)') {
            Write-Host ("  [OK] Alembic revision: {0}" -f $currentLine.Trim()) -ForegroundColor Green
        } else {
            Write-Warning ("Alembic revision is not at head: {0}. Consider running 'alembic upgrade head' from backend/." -f $currentLine.Trim())
        }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[2/5] Skipping Alembic migration check (-SkipMigrationCheck)." -ForegroundColor Yellow
}

# Load existing owned PIDs and prune dead entries
$existingServices = Read-PidRegistry -Path $PidFile
$ownedServices = @{}
foreach ($svcName in $existingServices.Keys) {
    $entry = $existingServices[$svcName]
    if ($null -ne $entry -and $null -ne $entry.pid) {
        if (Test-ProcessAlive -ProcessId ([int]$entry.pid)) {
            $ownedServices[$svcName] = $entry
        }
    }
}

# 3. Start or reuse FastAPI (127.0.0.1:<BackendPort>)
Write-Host ("[3/5] Checking FastAPI backend on 127.0.0.1:{0}..." -f $BackendPort)
$backendReused = $false
if (Test-BackendHealth -Port $BackendPort) {
    $backendReused = $true
    Write-Host ("  [OK] Reusing healthy FastAPI backend on 127.0.0.1:{0}" -f $BackendPort) -ForegroundColor Green
} elseif (Test-TcpPort -TargetHost "127.0.0.1" -Port $BackendPort) {
    Write-Error ("Port {0} is already bound, but /health is not responding with status=ok." -f $BackendPort)
    exit 1
} else {
    $prevPythonPath = $env:PYTHONPATH
    $env:PYTHONPATH = $BackendSrcDir
    try {
        $backendOutLog = Resolve-TwoPartPath $LogDir "finops-backend.stdout.log"
        $backendErrLog = Resolve-TwoPartPath $LogDir "finops-backend.stderr.log"
        $uvicornArgs = @(
            "-m", "uvicorn",
            "cloud_recommender.main:app",
            "--app-dir", "src",
            "--host", "127.0.0.1",
            "--port", "$BackendPort"
        )
        $backendProc = Start-Process -FilePath $VenvPython `
            -ArgumentList $uvicornArgs `
            -WorkingDirectory $BackendDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $backendOutLog `
            -RedirectStandardError $backendErrLog `
            -PassThru
        $ownedServices["backend"] = [ordered]@{
            pid          = $backendProc.Id
            process_name = $backendProc.ProcessName
            port         = $BackendPort
            started_at   = (Get-Date).ToUniversalTime().ToString("o")
        }
        Write-Host ("  [STARTED] FastAPI backend (PID {0}) on 127.0.0.1:{1}" -f $backendProc.Id, $BackendPort) -ForegroundColor Cyan
    } finally {
        $env:PYTHONPATH = $prevPythonPath
    }
}

# 4. Start or reuse FinOps worker (cloud_recommender.workers.finops_worker)
Write-Host "[4/5] Checking FinOps worker (cloud_recommender.workers.finops_worker)..."
$workerPid = 0
if ($ownedServices.ContainsKey("worker") -and (Test-ProcessAlive -ProcessId ([int]$ownedServices["worker"].pid))) {
    $workerPid = [int]$ownedServices["worker"].pid
} else {
    $workerPid = Find-ExistingWorkerPid
}

if ($workerPid -gt 0) {
    Write-Host ("  [OK] Reusing running FinOps worker (PID {0})" -f $workerPid) -ForegroundColor Green
} else {
    $prevPythonPath = $env:PYTHONPATH
    $env:PYTHONPATH = $BackendSrcDir
    try {
        $workerOutLog = Resolve-TwoPartPath $LogDir "finops-worker.stdout.log"
        $workerErrLog = Resolve-TwoPartPath $LogDir "finops-worker.stderr.log"
        $workerProc = Start-Process -FilePath $VenvPython `
            -ArgumentList @("-m", "cloud_recommender.workers.finops_worker") `
            -WorkingDirectory $BackendDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $workerOutLog `
            -RedirectStandardError $workerErrLog `
            -PassThru
        $ownedServices["worker"] = [ordered]@{
            pid          = $workerProc.Id
            process_name = $workerProc.ProcessName
            module       = "cloud_recommender.workers.finops_worker"
            started_at   = (Get-Date).ToUniversalTime().ToString("o")
        }
        Write-Host ("  [STARTED] FinOps worker (PID {0})" -f $workerProc.Id) -ForegroundColor Cyan
    } finally {
        $env:PYTHONPATH = $prevPythonPath
    }
}

# 5. Start or reuse React Vite (frontend-vite)
Write-Host ("[5/5] Checking React Vite frontend on 127.0.0.1:{0}..." -f $FrontendPort)
if (Test-TcpPort -TargetHost "127.0.0.1" -Port $FrontendPort) {
    if (Test-FrontendReady -Port $FrontendPort) {
        Write-Host ("  [OK] Reusing running frontend on 127.0.0.1:{0}" -f $FrontendPort) -ForegroundColor Green
    } else {
        Write-Error ("Port {0} is already in use by another process that is not serving HTTP 2xx/3xx." -f $FrontendPort)
        exit 1
    }
} else {
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    if ($null -eq $nodeCmd) {
        Write-Error "Node.js ('node') was not found on PATH."
        exit 1
    }
    $viteBin = Resolve-TwoPartPath (Resolve-TwoPartPath (Resolve-TwoPartPath (Resolve-TwoPartPath $FrontendViteDir "node_modules") "vite") "bin") "vite.js"
    if (-not (Test-Path -LiteralPath $viteBin)) {
        Write-Error "Vite binary not found at $viteBin. Run 'npm --prefix frontend-vite install' first."
        exit 1
    }

    $prevInternalBackend = $env:INTERNAL_BACKEND_URL
    $env:INTERNAL_BACKEND_URL = "http://127.0.0.1:$BackendPort"
    try {
        $frontendOutLog = Resolve-TwoPartPath $LogDir "finops-frontend.stdout.log"
        $frontendErrLog = Resolve-TwoPartPath $LogDir "finops-frontend.stderr.log"
        $viteArgs = @($viteBin, "--port", "$FrontendPort", "--strictPort")
        $frontendProc = Start-Process -FilePath $nodeCmd.Source `
            -ArgumentList $viteArgs `
            -WorkingDirectory $FrontendViteDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $frontendOutLog `
            -RedirectStandardError $frontendErrLog `
            -PassThru
        $ownedServices["frontend"] = [ordered]@{
            pid          = $frontendProc.Id
            process_name = $frontendProc.ProcessName
            port         = $FrontendPort
            started_at   = (Get-Date).ToUniversalTime().ToString("o")
        }
        Write-Host ("  [STARTED] React Vite (PID {0}) on 127.0.0.1:{1}" -f $frontendProc.Id, $FrontendPort) -ForegroundColor Cyan
    } finally {
        $env:INTERNAL_BACKEND_URL = $prevInternalBackend
    }
}

# Persist owned PIDs before readiness wait so stop-finops.ps1 can always clean up
Write-PidRegistry -Path $PidFile -Services $ownedServices -BackendPort $BackendPort -FrontendPort $FrontendPort

# Verify readiness
Write-Host ""
Write-Host "Verifying service readiness..."
$backendReady = $backendReused
if (-not $backendReady) {
    for ($i = 0; $i -lt 30; $i++) {
        if (Test-BackendHealth -Port $BackendPort) {
            $backendReady = $true
            break
        }
        Start-Sleep -Milliseconds 1000
    }
}
if (-not $backendReady) {
    Write-Error ("FastAPI backend failed readiness check on http://127.0.0.1:{0}/health. Check scratch/finops-backend.stderr.log." -f $BackendPort)
    exit 1
}

$frontendReady = $false
for ($i = 0; $i -lt 30; $i++) {
    if (Test-FrontendReady -Port $FrontendPort) {
        $frontendReady = $true
        break
    }
    Start-Sleep -Milliseconds 1000
}
if (-not $frontendReady) {
    Write-Error ("React Vite frontend failed readiness check on http://127.0.0.1:{0}/. Check scratch/finops-frontend.stderr.log." -f $FrontendPort)
    exit 1
}

$workerAlive = $false
if ($ownedServices.ContainsKey("worker")) {
    $workerAlive = Test-ProcessAlive -ProcessId ([int]$ownedServices["worker"].pid)
} elseif ($workerPid -gt 0) {
    $workerAlive = Test-ProcessAlive -ProcessId $workerPid
}
if (-not $workerAlive) {
    Write-Warning "FinOps worker is not running (it may have exited on startup). Check scratch/finops-worker.stderr.log."
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  DBX-FINOPS Stack Ready" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host ("  Frontend : http://localhost:{0}" -f $FrontendPort)
Write-Host ("  Backend  : http://127.0.0.1:{0}/health" -f $BackendPort)
Write-Host ("  Worker   : {0}" -f $(if ($workerAlive) { "RUNNING" } else { "NOT RUNNING (check logs)" }))
Write-Host ("  PID File : {0}" -f $PidFile)
Write-Host "============================================================" -ForegroundColor Green

if (-not $NoBrowser) {
    Start-Process ("http://localhost:{0}" -f $FrontendPort) | Out-Null
}
exit 0
