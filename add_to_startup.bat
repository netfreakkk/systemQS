@echo off
setlocal
title Add Quick Settings to Windows Startup
echo.
echo ====================================================
echo   Add Quick Settings to Windows Startup
echo ====================================================
echo.

set "SCRIPT_DIR=%~dp0"
set "TARGET_VBS=%SCRIPT_DIR%run.vbs"
set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_FOLDER%\QuickSettings.lnk"

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%SHORTCUT_PATH%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%TARGET_VBS%\"'; $s.WorkingDirectory = '%SCRIPT_DIR%'; $s.Save()"

if %errorlevel% equ 0 (
    echo [SUCCESS] Quick Settings will now launch automatically when Windows starts!
) else (
    echo [ERROR] Failed to create shortcut in Startup folder.
)

echo.
pause
