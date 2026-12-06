@echo off
chcp 65001 >nul
title AuraClipping - Masoara transcrierea pe setul verificat
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ruleaza intai 1_INSTALEAZA.bat
  pause
  exit /b 1
)
rem Fara argumente: masoara modelul actual (large-v3-turbo) si modelul reantrenat pe romana.
if "%~1"=="" (
  ".venv\Scripts\python.exe" -m clipbot evalueaza-transcriere --model large-v3-turbo --model IonGrozea/whisper-large-v3-turbo-ro
) else (
  ".venv\Scripts\python.exe" -m clipbot evalueaza-transcriere %*
)
echo.
pause
