@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m gtb_port gui
) else (
  python -m gtb_port gui
)
if errorlevel 1 pause
