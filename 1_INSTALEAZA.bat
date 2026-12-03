@echo off
chcp 65001 >nul
cd /d "%~dp0"

for %%V in (312 311 310) do (
  if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" unelte\pregatire.py
    goto :done
  )
)

where py >nul 2>nul && (
  py -3 unelte\pregatire.py
  goto :done
)

where python >nul 2>nul && (
  python unelte\pregatire.py
  goto :done
)

echo Python nu este instalat pe acest laptop/PC. Il instalez automat cu winget...
winget install --id Python.Python.3.11 -e --accept-source-agreements --accept-package-agreements
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
  "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" unelte\pregatire.py
) else (
  echo Reporneste aceasta fereastra dupa instalarea Python.
)

:done
echo.
echo Poti inchide fereastra si deschide 3_PORNESTE_SITE.bat!
pause
