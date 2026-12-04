@echo off
setlocal
cd /d "%~dp0"
if exist "%LOCALAPPDATA%\Programs\ExpertIDLE\ExpertIDLE.exe" (
 start "" "%LOCALAPPDATA%\Programs\ExpertIDLE\ExpertIDLE.exe"
 exit /b
)
start "" "%~dp0ExpertIDLE-Setup.exe"
exit /b
