@echo off
chcp 65001 >nul
title Actualizare AuraClipping Studio
cd /d "%~dp0"
echo Descarc ultima versiune de pe GitHub...
git pull
echo.
echo Gata! Acum poti deschide 3_PORNESTE_SITE.bat
pause
