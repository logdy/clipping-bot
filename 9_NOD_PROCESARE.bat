@echo off
chcp 65001 >nul
title AuraClipping - Nod de procesare pentru site
cd /d "%~dp0"
if not exist ".git" goto :fara_update
where git >nul 2>nul
if errorlevel 1 goto :fara_update
echo Verific daca exista o versiune noua pe GitHub...
git pull --ff-only --quiet
if errorlevel 1 echo Nu am putut actualiza acum, pornesc versiunea existenta.
:fara_update
if exist ".venv\Scripts\python.exe" goto :run
echo Nu gasesc mediul Python .venv - pornesc instalarea automata...
call 1_INSTALEAZA.bat
:run
rem Ia lucrarile clientilor de pe site si le face pe placa video a acestui calculator.
rem Prima data intreaba adresa site-ului si tokenul nodului (le tine minte in data_nod\nod.json).
rem Nu porni in acelasi timp Studio si nodul: amandoua folosesc placa video.
".venv\Scripts\python.exe" -m web.nod %*
echo.
pause
