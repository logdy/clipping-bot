@echo off
chcp 65001 >nul
title Instalare AuraClipping Studio
cd /d "%~dp0"
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" goto :py312
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" goto :py311
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" goto :py310
where py >nul 2>nul
if not errorlevel 1 goto :pylauncher
where python >nul 2>nul
if not errorlevel 1 goto :pysys
echo Python nu este instalat pe acest PC. Il instalez automat cu winget...
winget install --id Python.Python.3.11 -e --accept-source-agreements --accept-package-agreements
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" goto :py311
goto :done
:py312
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" unelte\pregatire.py
goto :done
:py311
"%LOCALAPPDATA%\Programs\Python\Python311\python.exe" unelte\pregatire.py
goto :done
:py310
"%LOCALAPPDATA%\Programs\Python\Python310\python.exe" unelte\pregatire.py
goto :done
:pylauncher
py -3 unelte\pregatire.py
goto :done
:pysys
python unelte\pregatire.py
:done
echo.
echo Gata! Poti inchide fereastra si deschide 3_PORNESTE_SITE.bat
pause
