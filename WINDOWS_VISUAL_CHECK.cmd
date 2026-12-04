@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\visual_check.ps1"
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
