@echo off
rem Double-click to add or repair the optional LoRA trainer. It asks before downloading anything.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Setup_Training_Studio.ps1" %*
set code=%errorlevel%
echo.
pause
exit /b %code%
