@echo off
title Quick Settings - Setup
echo.
echo  ========================================
echo   Quick Settings Panel - Windows Setup
echo  ========================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Python is not installed or not in PATH.
    echo  Download from https://python.org
    pause
    exit /b 1
)

echo  [1/2] Installing dependencies...
pip install -r "%~dp0requirements.txt" --quiet --disable-pip-version-check
if errorlevel 1 (
    echo  [WARN] Some packages may have failed. The app will still run
    echo         with reduced features (fallback sliders, no system monitor).
)

echo  [2/2] Done!
echo.
echo  ----------------------------------------
echo   Run the app:
echo     pythonw "%~dp0quick_settings.pyw"
echo.
echo   Or double-click  run.vbs  for silent
echo   background launch (no console window).
echo  ----------------------------------------
echo.
pause
