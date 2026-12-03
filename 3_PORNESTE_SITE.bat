@echo off
chcp 65001 >nul
title AuraClipping Studio (100%% Local)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Nu gasesc mediul Python (.venv). Pornesc instalarea automata prima data...
  call 1_INSTALEAZA.bat
)
".venv\Scripts\python.exe" -m clipbot studio
echo.
pause
