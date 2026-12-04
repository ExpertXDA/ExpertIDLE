@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\tools.ps1" -Mode diagnostics
if errorlevel 1 pause
