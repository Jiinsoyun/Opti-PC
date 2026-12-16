@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 optimizer.py
) else (
  python optimizer.py
)
if errorlevel 1 pause
