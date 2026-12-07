@echo off
setlocal
where powershell.exe >nul 2>&1
if errorlevel 1 (
  echo Windows PowerShell could not be found. This launcher needs Windows PowerShell.
  pause
  exit /b 9009
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-dpr-sentinel.ps1"
set "START_EXIT_CODE=%ERRORLEVEL%"
if not "%START_EXIT_CODE%"=="0" (
  echo.
  echo Startup did not complete. Review the message above.
  pause
)
exit /b %START_EXIT_CODE%
