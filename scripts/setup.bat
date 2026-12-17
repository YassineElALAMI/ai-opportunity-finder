@echo off
setlocal
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe goto create
.venv\Scripts\python.exe -c "import sys; assert sys.version_info[:2] == (3,11)" >nul 2>&1
if not errorlevel 1 goto install
:create
py -3.11 -m venv .venv || exit /b 1
:install
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
.venv\Scripts\python.exe -m playwright install chromium || exit /b 1
if exist package-lock.json (
  call npm ci || exit /b 1
) else (
  call npm install || exit /b 1
)
.venv\Scripts\python.exe -m scraper.main --validate-config --validate-data