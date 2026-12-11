@echo off
chcp 65001 >nul
title AuraClipping - previzualizarea site-ului platit
cd /d "%~dp0"
rem Site-ul platit pe calculatorul tau: plata simulata (nu se incaseaza nimic), codul de intrare
rem apare pe ecran, clipurile le face placa video. Studio si datele lui raman neatinse:
rem site-ul are mediul lui (.venv-web) si datele lui (data_previzualizare).
if not exist ".git" goto :fara_update
where git >nul 2>nul
if errorlevel 1 goto :fara_update
echo Verific daca exista o versiune noua pe GitHub...
git pull --ff-only --quiet
if errorlevel 1 echo Nu am putut actualiza acum, pornesc versiunea existenta.
:fara_update
if exist ".venv\Scripts\python.exe" goto :web
echo Nu gasesc mediul Python al Studio-ului (.venv) - pornesc instalarea automata...
call 1_INSTALEAZA.bat
if not exist ".venv\Scripts\python.exe" goto :eroare
:web
if exist ".venv-web\Scripts\python.exe" goto :pachete
echo Pregatesc o singura data mediul site-ului (.venv-web), separat de Studio...
".venv\Scripts\python.exe" -m venv .venv-web
if errorlevel 1 goto :eroare
:pachete
".venv-web\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r web\requirements.txt
if errorlevel 1 goto :eroare
echo.
echo Nu porni Studio in acelasi timp: amandoua folosesc placa video.
".venv-web\Scripts\python.exe" -m web.demo --python-nod ".venv\Scripts\python.exe" %*
echo.
pause
exit /b 0
:eroare
echo.
echo EROARE: nu am putut porni previzualizarea. Trimite-i lui Claude ce scrie mai sus.
pause
exit /b 1
