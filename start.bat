@echo off
setlocal
cd /d "%~dp0"

set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0quick_settings.pyw"
    exit /b 0
)

start "" pythonw "%~dp0quick_settings.pyw"
exit /b 0
