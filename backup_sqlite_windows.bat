@echo off
setlocal
cd /d "%~dp0"
if not exist "db.sqlite3" (
  echo No local SQLite database found at %CD%\db.sqlite3
  echo If you use PostgreSQL, create a database backup using pg_dump or your hosting provider.
  pause
  exit /b 1
)
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set STAMP=%%i
if not exist backups mkdir backups
copy /y "db.sqlite3" "backups\db_%STAMP%.sqlite3" >nul
if errorlevel 1 (
  echo Backup failed.
  pause
  exit /b 1
)
echo Backup saved to backups\db_%STAMP%.sqlite3
pause
