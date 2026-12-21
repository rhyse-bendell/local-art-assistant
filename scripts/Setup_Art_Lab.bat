@echo off
rem Double-click to install, repair, or add the optional AI styles.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup_Art_Lab.ps1" %*
set code=%errorlevel%
echo.
pause
exit /b %code%
