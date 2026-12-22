@echo off
rem Opens Art Studio without the Hub: for recovery and testing.
rem Drop a project folder on this file to open that project.
setlocal
set "ART_LAB_START=app"
call "%~dp0Start_Art_Lab.bat" %*
exit /b %errorlevel%
