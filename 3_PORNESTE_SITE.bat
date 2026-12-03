@echo off
chcp 65001 >nul
title AuraClipping Studio - Local
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto :run
echo Nu gasesc mediul Python .venv - pornesc instalarea automata...
call 1_INSTALEAZA.bat
:run
".venv\Scripts\python.exe" -m clipbot studio %*
echo.
pause
