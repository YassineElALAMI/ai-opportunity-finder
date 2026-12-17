@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo Python environment missing. Run scripts\setup.bat first.
  exit /b 1
)
echo Refreshing opportunities from enabled sources...
call scripts\run_scraper.bat
if errorlevel 1 echo Collection failed. Starting the dashboard with the last saved data.
call npm run dev
exit /b %errorlevel%
