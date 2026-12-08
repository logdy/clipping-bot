@echo off
chcp 65001 >nul
title AuraClipping - Comparatie oarba: fluxul vechi vs Gemini
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ruleaza intai 1_INSTALEAZA.bat
  pause
  exit /b 1
)
if "%~1"=="" (
  set /p LINK=Lipeste linkul videoului si apasa Enter: 
) else (
  set LINK=%~1
)
".venv\Scripts\python.exe" -m clipbot compara-fluxuri "%LINK%" --clipuri 3
echo.
pause
