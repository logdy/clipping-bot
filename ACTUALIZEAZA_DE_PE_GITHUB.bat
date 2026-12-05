@echo off
chcp 65001 >nul
title Actualizare AuraClipping Studio
cd /d "%~dp0"
where git >nul 2>nul
if errorlevel 1 goto :fara_git
if exist ".git" goto :pull
echo Folderul nu e legat de GitHub (a fost descarcat ca ZIP). Il leg acum, o singura data...
echo Datele tale (data, .venv) raman neatinse.
git init -q
git remote add origin https://github.com/logdy/clipping-bot.git
git fetch -q origin main
if errorlevel 1 goto :eroare
git checkout -q -f -B main origin/main
if errorlevel 1 goto :eroare
git branch -q -u origin/main
goto :gata
:pull
echo Descarc ultima versiune de pe GitHub...
git pull --ff-only
if errorlevel 1 goto :eroare
:gata
echo.
echo Gata! Acum poti deschide 3_PORNESTE_SITE.bat
pause
exit /b 0
:fara_git
echo Lipseste Git. Instaleaza-l cu: winget install Git.Git  apoi ruleaza din nou acest fisier.
pause
exit /b 1
:eroare
echo.
echo EROARE: actualizarea NU a reusit. Verifica internetul si trimite-i lui Claude ce scrie mai sus.
pause
exit /b 1
