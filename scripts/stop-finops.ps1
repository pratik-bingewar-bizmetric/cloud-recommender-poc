<#
.SYNOPSIS
    Stops only the DBX-FINOPS processes owned and recorded in .finops-pids.json.
.DESCRIPTION
    PowerShell 5.1+ compatible stop script. Reads .finops-pids.json and terminates
    only verified owned processes (never kills unrelated system or externally started processes).
.EXAMPLE
    .\scripts\stop-finops.ps1
#>
[CmdletBinding()]
param(
    [string]$PidFile = ""
)

$ErrorActionPreference = "Stop"

function Resolve-TwoPartPath {
    param([string]$Base, [string]$Child)
    return (Join-Path -Path $Base -ChildPath $Child)
}

$RepoRoot = (Resolve-Path -LiteralPath (Resolve-TwoPartPath $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($PidFile)) {
    $PidFile = Resolve-TwoPartPath $RepoRoot ".finops-pids.json"
}

if (-not (Test-Path -LiteralPath $PidFile)) {
    Write-Host "No .finops-pids.json found. No owned FinOps processes to stop." -ForegroundColor Yellow
    exit 0
}

try {
    $raw = Get-Content -LiteralPath $PidFile -Raw -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($raw)) {
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        Write-Host "PID registry was empty and has been removed." -ForegroundColor Yellow
        exit 0
    }
    $registry = $raw | ConvertFrom-Json -ErrorAction Stop
} catch {
    Write-Error "Failed to parse PID registry at $PidFile. Refusing to stop unverified processes."
    exit 1
}

if ($null -eq $registry -or $null -eq $registry.services) {
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "No owned services recorded in PID registry." -ForegroundColor Yellow
    exit 0
}

$stopOrder = @("frontend", "worker", "backend")
$allProps = @{}
foreach ($prop in $registry.services.PSObject.Properties) {
    $allProps[$prop.Name] = $prop.Value
}

foreach ($svcName in $stopOrder) {
    if (-not $allProps.ContainsKey($svcName)) {
        continue
    }
    $entry = $allProps[$svcName]
    if ($null -eq $entry -or $null -eq $entry.pid) {
        continue
    }

    $targetPid = [int]$entry.pid
    if ($targetPid -le 0) {
        continue
    }

    $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
    if ($null -eq $proc) {
        Write-Host ("  [SKIP] {0} (PID {1}) is not running." -f $svcName, $targetPid) -ForegroundColor DarkGray
        continue
    }

    $expectedName = ""
    if ($null -ne $entry.process_name) {
        $expectedName = [string]$entry.process_name
    }

    if (-not [string]::IsNullOrWhiteSpace($expectedName) -and ($proc.ProcessName -ne $expectedName)) {
        Write-Warning ("  [SKIP] PID {0} for {1} is now '{2}' (expected '{3}'). Refusing to stop unrelated process." -f $targetPid, $svcName, $proc.ProcessName, $expectedName)
        continue
    }

    try {
        Stop-Process -Id $targetPid -ErrorAction Stop
        $waited = 0
        while ($waited -lt 5000) {
            if ($null -eq (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
                break
            }
            Start-Sleep -Milliseconds 250
            $waited += 250
        }
        if ($null -ne (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
            Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
        }
        Write-Host ("  [STOPPED] {0} (PID {1}, {2})" -f $svcName, $targetPid, $proc.ProcessName) -ForegroundColor Green
    } catch {
        Write-Warning ("  [WARN] Could not stop {0} (PID {1}): {2}" -f $svcName, $targetPid, $_.Exception.Message)
    }
}

Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "Owned FinOps services stopped and PID registry cleared." -ForegroundColor Green
exit 0
