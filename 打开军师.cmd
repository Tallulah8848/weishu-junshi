@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Please run the installer first. See README.
  pause
  exit /b 1
)
set "BAIWEI_PYTHON=%~dp0.venv\Scripts\python.exe"
start "" ".venv\Scripts\pythonw.exe" "%~dp0start.py" %*
