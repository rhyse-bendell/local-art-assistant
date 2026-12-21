@echo off
rem Runs the automated tests. No graphics card or internet needed.
rem Add --ai to run the real AI tests instead (needs the AI engine and model).
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Run scripts\Setup_Art_Lab.bat first.
  exit /b 1
)
if /i "%~1"=="--ai" (
  ".venv\Scripts\python.exe" -m pytest -m ai -rs -s
) else (
  ".venv\Scripts\python.exe" -m pytest %*
)
exit /b %errorlevel%
