@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_windows_web.ps1" %*
set "code=%errorlevel%"
if not "%code%"=="0" pause
exit /b %code%
