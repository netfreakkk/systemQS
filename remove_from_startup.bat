@echo off
setlocal
title Remove Quick Settings from Windows Startup
echo.
echo ====================================================
echo   Remove Quick Settings from Windows Startup
echo ====================================================
echo.

set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"

del /f /q "%STARTUP_FOLDER%\QuickSettings.lnk" 2>nul
del /f /q "%STARTUP_FOLDER%\QuickSettings.vbs" 2>nul

echo [SUCCESS] Removed Quick Settings from Windows Startup.
echo.
pause
