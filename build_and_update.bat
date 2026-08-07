@echo off
title YepYepFlat - Build ^& Update

echo ============================================
echo  YepYepFlat - Build Windows Executable
echo ============================================
echo.

:: ---- Config ----
set APP_NAME=YepYepFlat
set MAIN_SCRIPT=app.py
set CONFIG_FILE=config.json
set DIST_DIR=dist

:: ---- Python 3.13 (required for proper Tcl/Tk bundling) ----
set PYTHON_CMD=python
where py -3.13 >nul 2>nul
if %ERRORLEVEL% equ 0 (
    for /f "delims=" %%i in ('py -3.13 -c "import sys; print(sys.executable)"') do set PYTHON_CMD=%%i
)

:: ---- Check for PyInstaller and tkinterdnd2 ----
echo [1/3] Checking dependencies...
"%PYTHON_CMD%" -m PyInstaller --version >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo PyInstaller not found. Installing...
    "%PYTHON_CMD%" -m pip install pyinstaller
    if %ERRORLEVEL% neq 0 (
        echo ERROR: Failed to install PyInstaller. Try: "%PYTHON_CMD%" -m pip install pyinstaller
        pause
        exit /b 1
    )
)
echo     PyInstaller found.
"%PYTHON_CMD%" -c "import tkinterdnd2" >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo tkinterdnd2 not found. Installing...
    "%PYTHON_CMD%" -m pip install tkinterdnd2
    if %ERRORLEVEL% neq 0 (
        echo ERROR: Failed to install tkinterdnd2. Try: "%PYTHON_CMD%" -m pip install tkinterdnd2
        pause
        exit /b 1
    )
)
echo     tkinterdnd2 found.
echo.

:: ---- Build the executable ----
echo [2/3] Building executable...
"%PYTHON_CMD%" -m PyInstaller --onefile --windowed --name %APP_NAME% --distpath %DIST_DIR% --icon yepyepicon.ico --collect-data tkinterdnd2 %MAIN_SCRIPT%
if %ERRORLEVEL% neq 0 (
    echo ERROR: PyInstaller build failed.
    pause
    exit /b 1
)
echo     Build succeeded.
echo.

:: ---- Copy config file to dist folder ----
echo [3/3] Copying config file to dist folder...
copy /Y %CONFIG_FILE% %DIST_DIR%\%CONFIG_FILE% >nul
if %ERRORLEVEL% neq 0 (
    echo WARNING: Could not copy %CONFIG_FILE% to %DIST_DIR% folder.
) else (
    echo     Config file copied.
)
echo.

:: ---- Summary ----
echo ============================================
echo  Build Complete!
echo ============================================
echo.
echo  Executable: %DIST_DIR%\%APP_NAME%.exe
echo  Config:     %DIST_DIR%\%CONFIG_FILE%
echo.
echo  The executable will look for %CONFIG_FILE% in its own folder.
echo.
echo  To update the app in the future, just run this script again.
echo.

pause