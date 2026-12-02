@echo off
setlocal
cd /d "%~dp0"
where pg_dump >nul 2>nul
if errorlevel 1 (
  echo ERROR: pg_dump was not found. Add PostgreSQL bin folder to PATH.
  pause
  exit /b 1
)
if "%PGHOST%"=="" set PGHOST=127.0.0.1
if "%PGPORT%"=="" set PGPORT=5432
if "%PGUSER%"=="" set PGUSER=elimusuite_user
if "%PGDATABASE%"=="" set PGDATABASE=elimusuite
if not exist "backups" mkdir backups
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set STAMP=%%i
pg_dump -Fc -h "%PGHOST%" -p "%PGPORT%" -U "%PGUSER%" -d "%PGDATABASE%" -f "backups\elimusuite_%STAMP%.dump"
if errorlevel 1 (
  echo PostgreSQL backup failed.
  pause
  exit /b 1
)
echo PostgreSQL backup saved in backups\
pause
