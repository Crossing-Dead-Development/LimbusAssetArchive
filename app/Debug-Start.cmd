@echo off
setlocal
cd /d "%~dp0"
echo Starting Limbus Asset Archive with diagnostics...
if not exist "python\python.exe" (
  echo Missing embedded Python. Put this file in the app folder.
  pause
  exit /b 1
)
"python\python.exe" -u "native.py"
echo.
echo Exit code: %ERRORLEVEL%
echo Startup log: %LOCALAPPDATA%\CrossingDead\LimbusAssetArchive\startup.log
pause
