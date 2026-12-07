@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Build-MSI.ps1"
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Build failed. See Build-MSI.log.
echo.
pause
exit /b %rc%
