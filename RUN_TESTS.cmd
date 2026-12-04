@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\tools.ps1" -Mode tests
if errorlevel 1 pause
