@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ruleaza intai 1_INSTALEAZA.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" unelte\asistent.py %*
echo.
pause
