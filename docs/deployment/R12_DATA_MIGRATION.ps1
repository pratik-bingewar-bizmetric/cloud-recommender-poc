<#
.SYNOPSIS
    R12 Database Reset and Business Data Migration for Azure FinOps POC.

.DESCRIPTION
    Replaces existing Azure POC application tables with fresh schema (0033)
    and approved local business data. Credential columns are NULLed during export.

.PARAMETER DryRun
    When set, shows what would be done without executing destructive operations.

.PARAMETER SkipReset
    Skip the database reset step (use when tables are already clean).

.PARAMETER SkipMigration
    Skip the Alembic migration step (use when schema is already at 0033).

.PARAMETER SkipDataImport
    Skip the data import step.

.NOTES
    Target:  pgdb-digitalasset.postgres.database.azure.com / unifiedcloudfinops
    Source:  Local PostgreSQL cloud_recommender database
    Commit:  4fcb30d  Branch: fix/azure-postgres-runtime-compatibility
    Generated: 2026-12-22

    Required environment variables:
      AZURE_DB_HOST     - Azure PostgreSQL server hostname
      AZURE_DB_NAME     - Azure database name (unifiedcloudfinops)
      AZURE_DB_USER     - Azure database login (unifiedcloudfinops_rw)
      AZURE_DB_PASSWORD - Azure database password
      LOCAL_DB_HOST     - Local PostgreSQL hostname (default: localhost)
      LOCAL_DB_NAME     - Local database name (default: cloud_recommender)
      LOCAL_DB_USER     - Local database user (default: postgres)
      LOCAL_DB_PASSWORD - Local database password (default: postgres)

    Required tools: psql, pg_dump (PostgreSQL 15+ client tools)
#>

[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$SkipReset,
    [switch]$SkipMigration,
    [switch]$SkipDataImport
)

$ErrorActionPreference = 'Stop'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = (Resolve-Path (Join-Path $scriptDir '..\..')).Path
$backendDir = Join-Path $projectRoot 'backend'
$docsDir = Join-Path $projectRoot 'docs' 'deployment'
$exportDir = Join-Path $env:LOCALAPPDATA 'FinOps-Releases' 'R12-4fcb30d' 'data-export'

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
$azureHost     = if ($env:AZURE_DB_HOST)     { $env:AZURE_DB_HOST }     else { 'pgdb-digitalasset.postgres.database.azure.com' }
$azureDb       = if ($env:AZURE_DB_NAME)     { $env:AZURE_DB_NAME }     else { 'unifiedcloudfinops' }
$azureUser     = if ($env:AZURE_DB_USER)     { $env:AZURE_DB_USER }     else { 'unifiedcloudfinops_rw' }
$azurePassword = $env:AZURE_DB_PASSWORD

$localHost     = if ($env:LOCAL_DB_HOST)     { $env:LOCAL_DB_HOST }     else { 'localhost' }
$localDb       = if ($env:LOCAL_DB_NAME)     { $env:LOCAL_DB_NAME }     else { 'cloud_recommender' }
$localUser     = if ($env:LOCAL_DB_USER)     { $env:LOCAL_DB_USER }     else { 'postgres' }
$localPassword = if ($env:LOCAL_DB_PASSWORD) { $env:LOCAL_DB_PASSWORD } else { 'postgres' }

# Tables to export (business data only - excludes dev/session/auth tables)
$migrationTables = @(
    'aws_ai_billing_query_periods'
    'aws_ai_billing_snapshots'
    'aws_ai_recommendation_sets'
    'aws_cloudtrail_events'
    'aws_database_recovery_points'
    'aws_database_resources'
    'aws_glue_jobs'
    'aws_historical_resource_signals'
    'aws_observability_metric_points'
    'aws_s3_buckets'
    'azure_billing_snapshots'
    'azure_billing_sync_states'
    'azure_provider_billing_services'
    'azure_token_telemetry'
    'billing_ingestion_runs'
    'billing_price_records'
    'billing_usage_records'
    'customer_refresh_settings'
    'databricks_ai_invocation_records'
    'databricks_complexity_assessments'
    'databricks_compute_snapshots'
    'databricks_compute_utilization'
    'databricks_ingestion_checkpoints'
    'databricks_job_runs'
    'databricks_job_snapshots'
    'databricks_job_tasks'
    'databricks_optimization_recommendations'
    'databricks_optimization_runs'
    'databricks_source_records'
    'finops_daily_cost_rollups'
)

# cloud_connections handled separately (credential columns NULLed)
$credentialSafeQuery = @"
COPY (
    SELECT id, owner_tid, owner_oid, provider, auth_method, name, scope_id,
           integration_config, status, created_at, updated_at, credential_version,
           disabled_at,
           NULL::bytea AS secret_ciphertext,
           NULL::text AS secret_kid,
           NULL::text AS credential_client_id,
           NULL::text AS credential_tenant_id
    FROM cloud_connections
    ORDER BY name
) TO STDOUT WITH (FORMAT csv, HEADER true, FORCE_QUOTE *)
"@

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
function Write-Step {
    param([string]$Step, [string]$Message)
    Write-Host "`n[$Step] $Message" -ForegroundColor Cyan
}

function Write-Result {
    param([string]$Status, [string]$Message)
    $color = if ($Status -eq 'PASS') { 'Green' } elseif ($Status -eq 'SKIP') { 'Yellow' } else { 'Red' }
    Write-Host "  [$Status] $Message" -ForegroundColor $color
}

function Invoke-Psql {
    param(
        [string]$Host_,
        [string]$Database,
        [string]$User,
        [string]$Password,
        [string]$File,
        [string]$Command,
        [string]$SslMode = 'prefer'
    )
    $env:PGPASSWORD = $Password
    $args_ = @('-h', $Host_, '-d', $Database, '-U', $User, '-v', 'ON_ERROR_STOP=1')
    if ($SslMode -eq 'require') {
        $args_ += @('--set', 'sslmode=require')
    }
    if ($File) {
        $args_ += @('-f', $File)
    }
    if ($Command) {
        $args_ += @('-c', $Command)
    }
    $result = & psql @args_ 2>&1
    $env:PGPASSWORD = $null
    if ($LASTEXITCODE -ne 0) {
        throw "psql failed (exit $LASTEXITCODE): $result"
    }
    return $result
}

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
Write-Host '=' * 70
Write-Host 'R12 DATABASE RESET AND BUSINESS DATA MIGRATION' -ForegroundColor White
Write-Host '=' * 70
if ($DryRun) {
    Write-Host 'MODE: DRY RUN (no destructive operations)' -ForegroundColor Yellow
} else {
    Write-Host 'MODE: LIVE EXECUTION' -ForegroundColor Red
}
Write-Host "Azure target: $azureUser@$azureHost/$azureDb"
Write-Host "Local source: $localUser@$localHost/$localDb"
Write-Host ''

# Check required tools
Write-Step '0' 'Pre-flight checks'
try { $null = Get-Command psql -ErrorAction Stop }
catch { throw 'psql not found in PATH. Install PostgreSQL client tools.' }
try { $null = Get-Command pg_dump -ErrorAction Stop }
catch { throw 'pg_dump not found in PATH. Install PostgreSQL client tools.' }

if (-not $azurePassword -and -not $DryRun) {
    throw 'AZURE_DB_PASSWORD environment variable is required for live execution.'
}

# Create export directory
if (-not (Test-Path $exportDir)) {
    New-Item -ItemType Directory -Path $exportDir -Force | Out-Null
}
Write-Result 'PASS' "Export directory: $exportDir"

# ---------------------------------------------------------------------------
# STEP 1: Database Reset
# ---------------------------------------------------------------------------
if ($SkipReset) {
    Write-Step '1' 'Database reset (SKIPPED)'
    Write-Result 'SKIP' 'Reset skipped by parameter'
} else {
    Write-Step '1' 'Database reset'
    $resetSql = Join-Path $docsDir 'R12_DATABASE_RESET.sql'
    if (-not (Test-Path $resetSql)) {
        throw "Reset SQL not found: $resetSql"
    }

    if ($DryRun) {
        Write-Result 'SKIP' "Would execute $resetSql against Azure (dry run)"
    } else {
        # Modify reset SQL to use COMMIT instead of ROLLBACK
        $resetContent = Get-Content $resetSql -Raw
        $liveResetSql = Join-Path $exportDir 'R12_DATABASE_RESET_LIVE.sql'
        $resetContent -replace 'ROLLBACK;$', 'COMMIT;' | Set-Content $liveResetSql -Encoding utf8

        Write-Host '  Executing reset against Azure...'
        Invoke-Psql -Host_ $azureHost -Database $azureDb -User $azureUser `
                    -Password $azurePassword -File $liveResetSql -SslMode 'require'
        Write-Result 'PASS' 'Database reset complete'
    }
}

# ---------------------------------------------------------------------------
# STEP 2: Alembic Migration (0001 -> 0033)
# ---------------------------------------------------------------------------
if ($SkipMigration) {
    Write-Step '2' 'Alembic migration (SKIPPED)'
    Write-Result 'SKIP' 'Migration skipped by parameter'
} else {
    Write-Step '2' 'Alembic migration to head (0033)'

    if ($DryRun) {
        Write-Result 'SKIP' 'Would run alembic upgrade head against Azure (dry run)'
    } else {
        $azureUrl = "postgresql+asyncpg://${azureUser}:${azurePassword}@${azureHost}:5432/${azureDb}?ssl=require"
        $env:DATABASE_URL = $azureUrl
        $env:APP_ENV = 'production'

        Push-Location $backendDir
        try {
            & .\.venv\Scripts\python.exe -m alembic upgrade head 2>&1
            if ($LASTEXITCODE -ne 0) { throw 'Alembic migration failed' }
            Write-Result 'PASS' 'Schema migrated to 0033'
        } finally {
            Pop-Location
            $env:DATABASE_URL = $null
            $env:APP_ENV = $null
        }
    }
}

# ---------------------------------------------------------------------------
# STEP 3: Export Business Data from Local Database
# ---------------------------------------------------------------------------
Write-Step '3' 'Export business data from local database'

$totalExported = 0

foreach ($table in $migrationTables) {
    $exportFile = Join-Path $exportDir "$table.sql"
    $env:PGPASSWORD = $localPassword

    & pg_dump -h $localHost -d $localDb -U $localUser `
              --data-only --inserts --column-inserts `
              --table "public.$table" `
              --no-owner --no-privileges `
              --file $exportFile 2>&1

    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump failed for $table"
    }

    # Count rows in export
    $rowCount = (Select-String -Path $exportFile -Pattern '^INSERT INTO' | Measure-Object).Count
    $totalExported += $rowCount
    Write-Host "  $table : $rowCount rows"
}
$env:PGPASSWORD = $null

# Export cloud_connections with NULLed credentials (special handling)
Write-Step '3b' 'Export cloud_connections (credential-safe)'
$ccExportFile = Join-Path $exportDir 'cloud_connections.csv'
$env:PGPASSWORD = $localPassword
& psql -h $localHost -d $localDb -U $localUser -c $credentialSafeQuery > $ccExportFile 2>&1
if ($LASTEXITCODE -ne 0) {
    throw 'cloud_connections credential-safe export failed'
}
$env:PGPASSWORD = $null

# Convert CSV to INSERT statements
$ccSqlFile = Join-Path $exportDir 'cloud_connections.sql'
$ccInserts = @('-- cloud_connections (credential-safe export)')
$csvData = Import-Csv $ccExportFile
foreach ($row in $csvData) {
    $values = @()
    foreach ($prop in $row.PSObject.Properties) {
        $val = $prop.Value
        if ($val -eq '' -or $val -eq $null) {
            $values += 'NULL'
        } elseif ($prop.Name -eq 'secret_ciphertext') {
            $values += 'NULL'
        } else {
            $escaped = $val -replace "'", "''"
            $values += "'$escaped'"
        }
    }
    $cols = ($row.PSObject.Properties.Name | ForEach-Object { """$_""" }) -join ', '
    $vals = $values -join ', '
    $ccInserts += "INSERT INTO public.cloud_connections ($cols) VALUES ($vals);"
}
$ccInserts | Set-Content $ccSqlFile -Encoding utf8
$ccRowCount = $csvData.Count
$totalExported += $ccRowCount
Write-Host "  cloud_connections: $ccRowCount rows (credentials NULLed)"

Write-Result 'PASS' "Total rows exported: $totalExported"

# ---------------------------------------------------------------------------
# STEP 4: Import Business Data into Azure
# ---------------------------------------------------------------------------
if ($SkipDataImport) {
    Write-Step '4' 'Data import (SKIPPED)'
    Write-Result 'SKIP' 'Import skipped by parameter'
} else {
    Write-Step '4' 'Import business data into Azure'

    if ($DryRun) {
        Write-Result 'SKIP' "Would import $totalExported rows into Azure (dry run)"
    } else {
        # Disable RLS temporarily for data import (requires sufficient privileges)
        Write-Host '  Importing data tables...'

        # Import regular tables first
        foreach ($table in $migrationTables) {
            $importFile = Join-Path $exportDir "$table.sql"
            Invoke-Psql -Host_ $azureHost -Database $azureDb -User $azureUser `
                        -Password $azurePassword -File $importFile -SslMode 'require'
            Write-Host "  Imported: $table"
        }

        # Import cloud_connections
        $ccImportFile = Join-Path $exportDir 'cloud_connections.sql'
        Invoke-Psql -Host_ $azureHost -Database $azureDb -User $azureUser `
                    -Password $azurePassword -File $ccImportFile -SslMode 'require'
        Write-Host '  Imported: cloud_connections (credential-safe)'

        Write-Result 'PASS' 'Data import complete'
    }
}

# ---------------------------------------------------------------------------
# STEP 5: Validation
# ---------------------------------------------------------------------------
Write-Step '5' 'Post-migration validation'

if ($DryRun) {
    Write-Result 'SKIP' 'Would run validation queries against Azure (dry run)'
} else {
    $validationSql = Join-Path $docsDir 'R12_DATABASE_VALIDATION.sql'
    if (Test-Path $validationSql) {
        $validationResult = Invoke-Psql -Host_ $azureHost -Database $azureDb -User $azureUser `
                                        -Password $azurePassword -File $validationSql -SslMode 'require'
        Write-Host $validationResult
        Write-Result 'PASS' 'Validation complete - review output above'
    } else {
        Write-Result 'FAIL' "Validation SQL not found: $validationSql"
    }
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host '=' * 70
Write-Host 'R12 MIGRATION SUMMARY' -ForegroundColor White
Write-Host '=' * 70
Write-Host "Tables exported:       $($migrationTables.Count + 1) (including cloud_connections)"
Write-Host "Total rows exported:   $totalExported"
Write-Host "Export directory:       $exportDir"
Write-Host ''
Write-Host 'POST-MIGRATION ACTIONS REQUIRED:' -ForegroundColor Yellow
Write-Host '  1. Re-establish cloud connection credentials through the application UI'
Write-Host '  2. GRANT finops_app_runtime TO unifiedcloudfinops_rw (if using runtime_role mode)'
Write-Host '  3. Set ORGANIZATION_CONNECTION_TENANTS_JSON in Azure App Service configuration'
Write-Host '  4. Set SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON in Azure App Service configuration'
Write-Host '  5. Restart the Azure App Service'
Write-Host ''
