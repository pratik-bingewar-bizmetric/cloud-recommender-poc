@echo off
setlocal EnableExtensions EnableDelayedExpansion

title Cloud Recommender - Local Launcher V6.0

REM ============================================================
REM CLOUD RECOMMENDER POC - LOCAL LAUNCHER
REM Backend : FastAPI + Uvicorn  - Port 8000
REM Frontend: React + Vite       - Port 3000
REM Database: PostgreSQL 16      - Port 5432
REM
REM Usage:
REM   startup.bat [start]   - Launch full development stack (default)
REM   startup.bat status    - Check runtime health
REM   startup.bat stop      - Stop backend (8000) and frontend (3000)
REM   startup.bat restart   - Stop and restart
REM   startup.bat check     - Validate prerequisites only
REM   startup.bat migrate   - Explicit database migration (human-authorized)
REM ============================================================

REM 1. PROJECT PATHS
set "PROJECT_ROOT=%~dp0"
if "%PROJECT_ROOT:~-1%"=="\" set "PROJECT_ROOT=%PROJECT_ROOT:~0,-1%"

set "BACKEND_DIR=%PROJECT_ROOT%\backend"
set "FRONTEND_DIR=%PROJECT_ROOT%\frontend-vite"
set "LOG_DIR=%PROJECT_ROOT%\logs"
set "BACKEND_PYTHON=%BACKEND_DIR%\.venv\Scripts\python.exe"
set "PG_SERVICE=postgresql-x64-16"

set "SUBCOMMAND=%~1"
if "%SUBCOMMAND%"=="" set "SUBCOMMAND=start"

if /i "%SUBCOMMAND%"=="stop" goto DO_STOP
if /i "%SUBCOMMAND%"=="restart" goto DO_RESTART
if /i "%SUBCOMMAND%"=="status" goto DO_STATUS
if /i "%SUBCOMMAND%"=="check" goto DO_CHECK
if /i "%SUBCOMMAND%"=="migrate" goto DO_MIGRATE
if /i "%SUBCOMMAND%"=="start" goto DO_START

echo Unknown command: %SUBCOMMAND%
echo Usage: startup.bat [start ^| status ^| stop ^| restart ^| check ^| migrate]
exit /b 1


REM ============================================================
REM SUBCOMMAND: STOP
REM ============================================================
:DO_STOP
echo.
echo ============================================================
echo   STOPPING CLOUD RECOMMENDER SERVICES
echo ============================================================
echo Stopping backend on port 8000...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$conns=Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if($conns){ foreach($id in $conns){ $proc=Get-Process -Id $id -ErrorAction SilentlyContinue; if($proc -and ($proc.ProcessName -match 'python|uvicorn' -or $proc.Path -match 'cloud-recommender')){ Stop-Process -Id $id -Force -ErrorAction SilentlyContinue; Write-Host ('  Stopped backend process ' + $id + ' (' + $proc.ProcessName + ')') } else { Write-Host ('  Skipped non-application process ' + $id) } } } else { Write-Host '  Port 8000 is already free.' }"

echo Stopping frontend on port 3000...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$conns=Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if($conns){ foreach($id in $conns){ $proc=Get-Process -Id $id -ErrorAction SilentlyContinue; if($proc -and ($proc.ProcessName -match 'node' -or $proc.Path -match 'node')){ Stop-Process -Id $id -Force -ErrorAction SilentlyContinue; Write-Host ('  Stopped frontend process ' + $id + ' (' + $proc.ProcessName + ')') } else { Write-Host ('  Skipped non-application process ' + $id) } } } else { Write-Host '  Port 3000 is already free.' }"

echo Services stopped.
exit /b 0


REM ============================================================
REM SUBCOMMAND: RESTART
REM ============================================================
:DO_RESTART
echo Restarting Cloud Recommender services...
call :DO_STOP
timeout /t 2 /nobreak >nul
goto DO_START


REM ============================================================
REM SUBCOMMAND: STATUS
REM ============================================================
:DO_STATUS
echo.
echo ============================================================
echo   CLOUD RECOMMENDER RUNTIME STATUS
echo ============================================================
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$pgOk=$false; try{$c=New-Object System.Net.Sockets.TcpClient; $c.Connect('127.0.0.1',5432); $pgOk=$true; $c.Dispose()}catch{};" ^
  "if($pgOk){Write-Host '  PostgreSQL (5432)  : ONLINE' -ForegroundColor Green}else{Write-Host '  PostgreSQL (5432)  : OFFLINE' -ForegroundColor Red};" ^
  "$beOk=$false; try{$r=Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($r.status -eq 'ok'){$beOk=$true}}catch{};" ^
  "if($beOk){Write-Host '  Backend    (8000)  : ONLINE' -ForegroundColor Green}else{Write-Host '  Backend    (8000)  : OFFLINE' -ForegroundColor Yellow};" ^
  "$feOk=$false; try{$r=Invoke-WebRequest 'http://localhost:3000' -UseBasicParsing -TimeoutSec 2; if($r.StatusCode -ge 200){$feOk=$true}}catch{};" ^
  "if($feOk){Write-Host '  Frontend   (3000)  : ONLINE' -ForegroundColor Green}else{Write-Host '  Frontend   (3000)  : OFFLINE' -ForegroundColor Yellow}"
exit /b 0


REM ============================================================
REM SUBCOMMAND: CHECK
REM ============================================================
:DO_CHECK
echo.
echo ============================================================
echo   ENVIRONMENT VALIDATION
echo ============================================================

call :RESOLVE_TOOLCHAIN
if errorlevel 1 goto FAILED

echo [OK] Backend directory   : %BACKEND_DIR%
echo [OK] Frontend directory  : %FRONTEND_DIR%
echo [OK] Python interpreter  : %BACKEND_PYTHON%

powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=New-Object System.Net.Sockets.TcpClient; try{$c.Connect('127.0.0.1',5432); Write-Host ' [OK] PostgreSQL         : Responding on 5432'}catch{Write-Host ' [WARN] PostgreSQL       : Port 5432 not responding'}finally{$c.Dispose()}"

where node >nul 2>&1
if errorlevel 1 (echo  [FAIL] Node.js          : Not found) else (echo  [OK] Node.js            : Installed)

where npm >nul 2>&1
if errorlevel 1 (echo  [FAIL] npm              : Not found) else (echo  [OK] npm                : Installed)

echo.
echo Prerequisite check complete.
exit /b 0


REM ============================================================
REM SUBCOMMAND: MIGRATE
REM ============================================================
:DO_MIGRATE
echo.
echo ============================================================
echo   DATABASE MIGRATION (EXPLICIT AUTHORIZATION)
echo ============================================================

call :RESOLVE_TOOLCHAIN
if errorlevel 1 goto FAILED

powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=New-Object System.Net.Sockets.TcpClient; try{$c.Connect('127.0.0.1',5432); exit 0}catch{exit 1}finally{$c.Dispose()}"
if errorlevel 1 (
    echo ERROR: PostgreSQL port 5432 is not responding.
    exit /b 1
)

pushd "%BACKEND_DIR%"
set "PYTHONPATH=%BACKEND_DIR%\src"

echo Current revision:
"%BACKEND_PYTHON%" -m alembic current

echo.
echo Target head:
"%BACKEND_PYTHON%" -m alembic heads

echo.
echo Applying migration...
"%BACKEND_PYTHON%" -m alembic upgrade head
if errorlevel 1 (
    popd
    echo ERROR: Migration failed.
    exit /b 1
)

popd
echo Migration applied successfully.
exit /b 0


REM ============================================================
REM SUBCOMMAND: START (DEFAULT)
REM ============================================================
:DO_START
echo.
echo ============================================================
echo   CLOUD RECOMMENDER - LOCAL LAUNCHER V6.0
echo ============================================================
echo Root     : %PROJECT_ROOT%
echo Backend  : Port 8000 (FastAPI + Uvicorn)
echo Frontend : Port 3000 (React + Vite)
echo Database : Port 5432 (PostgreSQL 16)
echo.

REM --- Step 1: Toolchain ---
echo [1/9] Validating project structure and toolchain...
call :RESOLVE_TOOLCHAIN
if errorlevel 1 goto FAILED
echo   OK.

REM --- Step 2: Log directory ---
echo.
echo [2/9] Preparing log directory...
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
echo   Logs: %LOG_DIR%

REM --- Step 3: PostgreSQL ---
echo.
echo [3/9] Checking PostgreSQL on port 5432...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=New-Object System.Net.Sockets.TcpClient; try{$c.Connect('127.0.0.1',5432); exit 0}catch{exit 1}finally{$c.Dispose()}"

if errorlevel 1 (
    echo   Not responding. Attempting to start service %PG_SERVICE%...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=Get-Service -Name '%PG_SERVICE%' -ErrorAction SilentlyContinue; if($s){ if($s.Status -ne 'Running'){ Start-Service -Name '%PG_SERVICE%'; Start-Sleep -Seconds 3 } }"

    powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=New-Object System.Net.Sockets.TcpClient; try{$c.Connect('127.0.0.1',5432); exit 0}catch{exit 1}finally{$c.Dispose()}"
    if errorlevel 1 (
        echo   ERROR: PostgreSQL is not running on port 5432.
        goto FAILED
    )
)
echo   PostgreSQL is responding.

REM --- Step 4: Database existence ---
echo.
echo [4/9] Checking cloud_recommender database...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$r = & '%PSQL%' -h 127.0.0.1 -p 5432 -U postgres -d postgres -tAc 'SELECT 1 FROM pg_database WHERE datname=''cloud_recommender'';'; if($LASTEXITCODE -ne 0){exit 2}; if(($r -join '').Trim() -eq '1'){exit 0}else{exit 1}"

if errorlevel 2 (
    echo   ERROR: PostgreSQL connection or authentication failed.
    goto FAILED
)

if errorlevel 1 (
    echo   Database 'cloud_recommender' does not exist. Creating...
    "%PSQL%" -h 127.0.0.1 -p 5432 -U postgres -d postgres -c "CREATE DATABASE cloud_recommender OWNER postgres;"
    if errorlevel 1 (
        echo   ERROR: Database creation failed.
        goto FAILED
    )
    echo   Database created.
) else (
    echo   Database 'cloud_recommender' exists.
)

REM --- Step 5: Schema revision (informational) ---
echo.
echo [5/9] Checking schema revision...
pushd "%BACKEND_DIR%"
set "PYTHONPATH=%BACKEND_DIR%\src"
"%BACKEND_PYTHON%" -m alembic current 2>nul
echo   Note: Run 'startup.bat migrate' for pending schema changes.
popd

REM --- Step 6: Stop stale processes on target ports ---
echo.
echo [6/9] Checking ports 8000 and 3000 for stale processes...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$conns=Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if($conns){ foreach($id in $conns){ $proc=Get-Process -Id $id -ErrorAction SilentlyContinue; if($proc -and ($proc.ProcessName -match 'python|uvicorn')){ Write-Host ('  Found stale backend PID ' + $id + ' ? stopping...'); Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } } }"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$conns=Get-NetTCPConnection -LocalPort 3000 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if($conns){ foreach($id in $conns){ $proc=Get-Process -Id $id -ErrorAction SilentlyContinue; if($proc -and ($proc.ProcessName -match 'node')){ Write-Host ('  Found stale frontend PID ' + $id + ' ? stopping...'); Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } } }"

timeout /t 1 /nobreak >nul
echo   Ports clear.

REM --- Step 7: Start backend ---
echo.
echo [7/9] Starting FastAPI backend on port 8000...

REM Write a launcher script to avoid nested-quote issues with paths containing spaces
set "BACKEND_LAUNCHER=%TEMP%\cr_backend_launch.cmd"
set "BACKEND_LOG=%LOG_DIR%\backend.log"

> "%BACKEND_LAUNCHER%" echo @echo off
>> "%BACKEND_LAUNCHER%" echo title Cloud Recommender - Backend (port 8000)
>> "%BACKEND_LAUNCHER%" echo cd /d "%BACKEND_DIR%"
>> "%BACKEND_LAUNCHER%" echo set "PYTHONPATH=%BACKEND_DIR%\src"
>> "%BACKEND_LAUNCHER%" echo echo Backend starting at %%date%% %%time%%
>> "%BACKEND_LAUNCHER%" echo echo.
>> "%BACKEND_LAUNCHER%" echo "%BACKEND_PYTHON%" -u -m uvicorn cloud_recommender.main:app --host 127.0.0.1 --port 8000 --log-level info
>> "%BACKEND_LAUNCHER%" echo echo.
>> "%BACKEND_LAUNCHER%" echo echo Backend process exited with code %%errorlevel%%. Check output above.
>> "%BACKEND_LAUNCHER%" echo pause

start "Cloud Recommender - Backend" "%BACKEND_LAUNCHER%"

echo   Waiting for health check (up to 60s)...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; for($i=0;$i -lt 40;$i++){try{$r=Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($r.status -eq 'ok'){$ok=$true;break}}catch{}; Start-Sleep -Milliseconds 1500}; if(-not $ok){Write-Host ''; Write-Host 'ERROR: Backend health check failed.' -ForegroundColor Red; Write-Host 'Check the backend terminal window for the actual error.' -ForegroundColor Yellow; exit 1}"

if errorlevel 1 goto FAILED

echo   Backend healthy: http://127.0.0.1:8000/health [OK]

REM Also check /health/ready
powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-RestMethod 'http://127.0.0.1:8000/health/ready' -TimeoutSec 3; Write-Host ('  Readiness : ' + $r.status + ' (database: ' + $r.database + ')')}catch{Write-Host '  Readiness : not available'}"

REM --- Step 8: Start frontend ---
echo.
echo [8/9] Starting React+Vite frontend on port 3000...

if not exist "%FRONTEND_DIR%\node_modules" (
    echo   Installing npm dependencies...
    pushd "%FRONTEND_DIR%"
    call npm install
    if errorlevel 1 (
        popd
        echo   ERROR: npm install failed.
        goto FAILED
    )
    popd
)

REM Write frontend launcher to avoid quoting issues
set "FRONTEND_LAUNCHER=%TEMP%\cr_frontend_launch.cmd"

> "%FRONTEND_LAUNCHER%" echo @echo off
>> "%FRONTEND_LAUNCHER%" echo title Cloud Recommender - Frontend (port 3000)
>> "%FRONTEND_LAUNCHER%" echo cd /d "%FRONTEND_DIR%"
>> "%FRONTEND_LAUNCHER%" echo npx vite --port 3000
>> "%FRONTEND_LAUNCHER%" echo echo.
>> "%FRONTEND_LAUNCHER%" echo echo Frontend process exited. Check output above.
>> "%FRONTEND_LAUNCHER%" echo pause

start "Cloud Recommender - Frontend" "%FRONTEND_LAUNCHER%"

echo   Waiting for frontend availability (up to 45s)...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; for($i=0;$i -lt 30;$i++){try{$r=Invoke-WebRequest 'http://localhost:3000' -UseBasicParsing -TimeoutSec 2; if($r.StatusCode -ge 200 -and $r.StatusCode -lt 500){$ok=$true;break}}catch{}; Start-Sleep -Milliseconds 1500}; if(-not $ok){Write-Host 'WARNING: Frontend did not respond on http://localhost:3000 within timeout.' -ForegroundColor Yellow; Write-Host 'Check the frontend terminal window.' -ForegroundColor Yellow; exit 1}"

if errorlevel 1 (
    echo   Frontend may still be starting. Check the frontend terminal window.
) else (
    echo   Frontend responding: http://localhost:3000 [OK]
)

REM --- Step 9: Summary and browser ---
echo.
echo ============================================================
echo       CLOUD RECOMMENDER V6.0 - STARTUP COMPLETE
echo ============================================================
echo.
echo   Frontend     : http://localhost:3000
echo   Backend API  : http://127.0.0.1:8000/docs
echo   Health Check : http://127.0.0.1:8000/health
echo.
echo   Keep both terminal windows open during your session.
echo   Run 'startup.bat stop' to shut down cleanly.
echo.

echo [9/9] Opening browser...
start "" "http://localhost:3000"

echo.
echo Startup complete. Press any key to close this launcher.
pause >nul
exit /b 0


REM ============================================================
REM HELPER: RESOLVE TOOLCHAIN
REM ============================================================
:RESOLVE_TOOLCHAIN
if not exist "%BACKEND_DIR%\pyproject.toml" (
    echo   ERROR: Backend not found at %BACKEND_DIR%\pyproject.toml
    exit /b 1
)

if not exist "%BACKEND_DIR%\src\cloud_recommender\main.py" (
    echo   ERROR: main.py not found at %BACKEND_DIR%\src\cloud_recommender\main.py
    exit /b 1
)

if not exist "%FRONTEND_DIR%\package.json" (
    echo   ERROR: Frontend not found at %FRONTEND_DIR%\package.json
    exit /b 1
)

if not exist "%BACKEND_PYTHON%" (
    echo   ERROR: Python venv not found at %BACKEND_PYTHON%
    echo   Run: cd backend ^&^& uv sync
    exit /b 1
)

REM PSQL discovery
set "PSQL="
where psql >nul 2>&1 && for /f "delims=" %%I in ('where psql') do if not defined PSQL set "PSQL=%%I"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\16\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\16\bin\psql.exe"
if not defined PSQL if exist "C:\Program Files\PostgreSQL\15\bin\psql.exe" set "PSQL=C:\Program Files\PostgreSQL\15\bin\psql.exe"

if not defined PSQL (
    echo   ERROR: psql.exe not found in PATH or standard directories.
    exit /b 1
)

where node >nul 2>&1
if errorlevel 1 (
    echo   ERROR: Node.js not found in PATH.
    exit /b 1
)

where npm >nul 2>&1
if errorlevel 1 (
    echo   ERROR: npm not found in PATH.
    exit /b 1
)

exit /b 0


REM ============================================================
REM ERROR HANDLER
REM ============================================================
:FAILED
echo.
echo ============================================================
echo STARTUP FAILED - Review messages above.
echo ============================================================
echo No database records or project files were modified.
echo.
pause
exit /b 1
