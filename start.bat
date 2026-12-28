@echo off
rem Windows: double-click to start. Everything it installs goes into the .runtime folder next to this file.
chcp 65001 >nul
rem Started from PowerShell 7, this would point the built-in PowerShell at the wrong modules.
set "PSModulePath="
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\windows.ps1" %*
set CODE=%errorlevel%
if not "%CODE%"=="0" if not defined BEATCUT_YES pause
exit /b %CODE%
