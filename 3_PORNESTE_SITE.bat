@echo off
chcp 65001 >nul
title AuraClipping Studio - Local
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
".venv\Scripts\python.exe" -m clipbot studio %*
echo.
pause
