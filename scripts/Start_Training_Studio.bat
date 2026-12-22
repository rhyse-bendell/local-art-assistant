@echo off
rem Opens Training Studio without the Hub, with the project you used last: for recovery and testing.
rem Drop a project folder on this file to open that project.
setlocal
set "ART_LAB_START=training_studio"
call "%~dp0Start_Art_Lab.bat" %*
exit /b %errorlevel%
