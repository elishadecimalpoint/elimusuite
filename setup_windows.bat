@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo ElimuSuite - first-time Windows setup
echo ==============================================
where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python was not found. Install Python 3.12 or 3.13 and add it to PATH.
  pause
  exit /b 1
)
python --version
if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
  if errorlevel 1 goto failed
)
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
if errorlevel 1 goto failed
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist ".env" if exist ".env.example" copy ".env.example" ".env" >nul
echo.
echo IMPORTANT: Edit .env and set the correct PostgreSQL password in DATABASE_URL.
echo Ensure PostgreSQL is installed and the database named elimusuite exists.
echo Then run this setup again.
findstr /C:"change_this_password" .env >nul
if not errorlevel 1 (
  echo ERROR: Update the placeholder PostgreSQL password in .env first.
  pause
  exit /b 1
)
python manage.py check
if errorlevel 1 goto failed
python manage.py migrate
if errorlevel 1 goto failed
echo.
echo Setup completed. For a fresh installation, seed the chart of accounts with:
echo   python manage.py seed_finance_accounts
echo Then create your administrator account:
echo   .venv\Scripts\python manage.py createsuperuser
echo Then run start_windows.bat to start ElimuSuite.
pause
exit /b 0
:failed
echo.
echo Setup stopped because a command failed. Copy the full error message before continuing.
pause
exit /b 1
