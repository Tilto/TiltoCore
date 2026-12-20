@echo off
if not exist "%~dp0venv\Scripts\pythonw.exe" (
  echo Lance d'abord Installer.bat
  pause
  exit /b 1
)
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0tiltocore.pyw"
