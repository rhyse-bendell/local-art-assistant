@echo off
setlocal
title Faerie Art Lab
rem Starts the Hub. Start_Art_Studio.bat sets this to app, to skip the Hub.
if not defined ART_LAB_START set "ART_LAB_START=hub"
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" goto check
echo Faerie Art Lab isn't set up on this computer yet.
echo Setup shows what it will install and asks once. Then the app opens by itself.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup_Art_Lab.ps1"
if errorlevel 3 exit /b 1
if errorlevel 2 goto partly
if errorlevel 1 goto failed
goto check

:partly
echo.
echo Read the message above, then press a key to open the app without that part.
pause

:check
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, numpy, PIL, httpx, cv2; cv2.xphoto.oilPainting"
if errorlevel 1 goto broken
rem The app checks, connects to or starts the AI engine itself, and works without it.
rem Its messages go to runtime\logs.
start "" ".venv\Scripts\pythonw.exe" -m %ART_LAB_START% %*
exit /b 0

:broken
echo.
echo Part of the installation is missing or damaged.
echo Double-click scripts\Setup_Art_Lab.bat to repair it.
pause
exit /b 1

:failed
echo.
echo Setup didn't finish. The messages above say why.
pause
exit /b 1
