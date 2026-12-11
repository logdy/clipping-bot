@echo off
chcp 65001 >nul
rem Acelasi fisier face doua lucruri, dupa numele lui:
rem   REVINO_LA_VERSIUNEA_ANTERIOARA.bat - codul de dinainte de site-ul platit (11 dec 2026)
rem   INAPOI_LA_VERSIUNEA_NOUA.bat       - ultima versiune de pe GitHub (main)
rem Se schimba doar codul. Datele (data, proiecte, clipuri, .venv) raman neatinse.
if not "%~2"=="" goto :lucreaza
rem Ruleaza dintr-o copie din TEMP: schimbarea versiunii sterge chiar acest fisier.
copy /y "%~f0" "%TEMP%\aura_versiuni.bat" >nul
"%TEMP%\aura_versiuni.bat" "%~dp0." "%~n0"

:lucreaza
title Versiunea AuraClipping
cd /d "%~1"
set VECHE=1283bb351b37627e1c0d4041f750e2d4967e83dc
where git >nul 2>nul
if errorlevel 1 goto :fara_git
if not exist ".git" goto :fara_git
if /i "%~2"=="INAPOI_LA_VERSIUNEA_NOUA" goto :noua

echo.
echo Te intorc la versiunea de dinainte de site-ul platit (11 dec 2026).
echo Se schimba doar codul; proiectele si clipurile tale raman.
echo Inchide intai Studio si nodul (ferestrele negre), daca sunt pornite.
echo.
pause
git cat-file -e %VECHE% 2>nul
if errorlevel 1 git fetch -q origin main
git -c advice.detachedHead=false checkout -q %VECHE%
if errorlevel 1 goto :eroare
copy /y "%~f0" "INAPOI_LA_VERSIUNEA_NOUA.bat" >nul
echo.
echo Gata: ai versiunea veche. Porneste Studio ca de obicei (3_PORNESTE_SITE.bat).
echo La pornire va scrie "Nu am putut actualiza acum" - e normal: cat timp esti pe
echo versiunea veche, nu se mai actualizeaza singur.
echo Ca sa revii la versiunea noua: dublu clic pe INAPOI_LA_VERSIUNEA_NOUA.bat
echo.
pause
exit /b 0

:noua
echo.
echo Te intorc la ultima versiune de pe GitHub.
echo Inchide intai Studio si nodul (ferestrele negre), daca sunt pornite.
echo.
pause
git checkout -q main
if errorlevel 1 goto :eroare
git pull --ff-only --quiet
if errorlevel 1 echo Nu am putut descarca acum ultima versiune; o aduce 3_PORNESTE_SITE.bat data viitoare.
del "INAPOI_LA_VERSIUNEA_NOUA.bat" 2>nul
echo.
echo Gata: ai din nou ultima versiune.
echo.
pause
exit /b 0

:fara_git
echo Lipseste Git sau folderul nu e legat de GitHub. Ruleaza intai ACTUALIZEAZA_DE_PE_GITHUB.bat.
pause
exit /b 1

:eroare
echo.
echo Nu am putut schimba versiunea. De obicei e un fisier din program modificat de mana
echo sau un program care inca il foloseste. Inchide Studio si nodul si incearca din nou;
echo daca tot nu merge, trimite-mi textul de mai sus.
pause
exit /b 1
