@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo ElimuSuite - SQLite to PostgreSQL migration
echo ==============================================
if not exist "db.sqlite3" (
  echo ERROR: db.sqlite3 was not found in this project folder.
  pause
  exit /b 1
)
if not exist ".env" (
  echo ERROR: .env is missing. Copy .env.example to .env and configure DATABASE_URL first.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo ERROR: Python environment is missing. Run setup_windows.bat first.
  pause
  exit /b 1
)
findstr /C:"change_this_password" .env >nul
if not errorlevel 1 (
  echo ERROR: Set the real PostgreSQL password in .env before migration.
  pause
  exit /b 1
)
if exist "elimusuite_sqlite_export.json" (
  echo ERROR: elimusuite_sqlite_export.json already exists.
  echo Rename or move the old export before running this migration again.
  pause
  exit /b 1
)
echo Backing up the original SQLite database...
copy "db.sqlite3" "db.sqlite3.pre_postgresql.bak"
if errorlevel 1 goto failed
call ".venv\Scripts\activate.bat"
if errorlevel 1 goto failed
echo Exporting records from SQLite. This step does not change db.sqlite3...
set ELIMUSUITE_EXPORT_SQLITE=1
python manage.py dumpdata --natural-foreign --natural-primary --exclude=contenttypes --exclude=auth.permission --exclude=sessions --indent=2 > elimusuite_sqlite_export.json
if errorlevel 1 goto failed_export
set ELIMUSUITE_EXPORT_SQLITE=
echo.
echo IMPORTANT: The PostgreSQL database in DATABASE_URL must be EMPTY.
echo Applying migrations to PostgreSQL...
python manage.py migrate
if errorlevel 1 goto failed
echo Loading exported records into PostgreSQL...
python manage.py loaddata elimusuite_sqlite_export.json
if errorlevel 1 goto failed
echo Ensuring chart-of-accounts defaults exist...
python manage.py seed_finance_accounts
if errorlevel 1 goto failed
echo Running Django system checks...
python manage.py check
if errorlevel 1 goto failed
echo.
echo Migration commands completed. Compare old and new record counts before using the system.
echo Keep db.sqlite3, its backup and elimusuite_sqlite_export.json until verification is complete.
pause
exit /b 0
:failed_export
echo SQLite export failed. The original database has not been changed.
set ELIMUSUITE_EXPORT_SQLITE=
pause
exit /b 1
:failed
echo Migration stopped. Keep the SQLite backup and JSON export. Do not delete the original database.
pause
exit /b 1
