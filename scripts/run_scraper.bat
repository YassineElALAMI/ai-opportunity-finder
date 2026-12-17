@echo off
cd /d "%~dp0.."
.venv\Scripts\python.exe -m scraper.main %*
exit /b %errorlevel%