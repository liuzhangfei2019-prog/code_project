@echo off
setlocal

REM One-click entry for daily quant pipeline
set "ROOT=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\run_daily_oneclick.ps1"

if errorlevel 1 (
  echo.
  echo Run failed. Check the error messages above.
  pause
  exit /b 1
)

echo.
echo Run finished. Press any key to close.
pause >nul
exit /b 0
