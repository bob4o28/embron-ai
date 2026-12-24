@echo off
rem Double-click this on the Windows PC. It copies Embron to the laptop and installs it there.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-on-laptop.ps1" %*
echo.
pause
