@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip check
if errorlevel 1 goto failed
if not exist .env echo CLOUD_RU_API_KEY=>.env
echo Ready. Launch start.cmd. Set CLOUD_RU_API_KEY in .env for generation.
pause
exit /b 0
:failed
echo Setup failed. Check Python 3.12 x64 and the network connection.
pause
exit /b 1

