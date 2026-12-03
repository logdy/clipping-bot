@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Descarc ultima versiune de pe GitHub (logdy/clipping-bot)...
git pull
echo.
echo Gata! Poti porni 3_PORNESTE_SITE.bat
pause
