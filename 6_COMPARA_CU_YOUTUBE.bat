@echo off
chcp 65001 >nul
title AuraClipping - Compara modelele cu subtitrarea YouTube
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ruleaza intai 1_INSTALEAZA.bat
  pause
  exit /b 1
)
rem Modelul pe romana (IonGrozea) trebuie convertit o data; pentru asta trebuie transformers + torch.
if exist "modele\IonGrozea_whisper-large-v3-turbo-ro-ct2\model.bin" goto :run
".venv\Scripts\python.exe" -c "import transformers, torch" >nul 2>nul
if not errorlevel 1 goto :run
echo Instalez o singura data uneltele pentru modelul pe romana (~1 GB, cateva minute)...
".venv\Scripts\python.exe" -m pip install transformers torch --extra-index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
  echo.
  echo EROARE la instalare. Trimite-i lui Claude ce scrie mai sus.
  pause
  exit /b 1
)
:run
".venv\Scripts\python.exe" -m clipbot compara-youtube %*
echo.
pause
