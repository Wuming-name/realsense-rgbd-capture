@echo off
cd /d "%~dp0"
if not exist ".cache" mkdir ".cache"
set "TEMP=%CD%\.cache"
set "TMP=%TEMP%"
".venv311\Scripts\python.exe" capture.py
if errorlevel 1 pause
