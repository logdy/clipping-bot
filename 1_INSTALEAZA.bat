@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if exist "%PY%" (
  "%PY%" unelte\pregatire.py
) else (
  py -3.10 unelte\pregatire.py
)
echo.
echo Poti inchide fereastra.
pause
