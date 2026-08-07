@echo off
title YepYepFlat - Quick Run
cd /d "%~dp0"

:: Prefer Python 3.13 (required for proper Tcl/Tk support)
set PYTHON_CMD=python
where py -3.13 >nul 2>nul
if %ERRORLEVEL% equ 0 (
    for /f "delims=" %%i in ('py -3.13 -c "import sys; print(sys.executable)"') do set PYTHON_CMD=%%i
)

%PYTHON_CMD% app.py
if %ERRORLEVEL% neq 0 (
    echo.
    echo Application exited with an error.
    pause
)
