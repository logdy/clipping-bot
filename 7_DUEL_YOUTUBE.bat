@echo off
chcp 65001 >nul
title AuraClipping - Duel: botul sau combinat cu YouTube
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ruleaza intai 1_INSTALEAZA.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m clipbot duel-youtube %*
echo.
pause
