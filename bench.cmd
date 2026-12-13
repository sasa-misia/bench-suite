@echo off
rem bench-suite launcher for cmd / double-click: forwards to bench.ps1 (no admin required;
rem run from an elevated prompt to enable the checks that need administrator rights).
setlocal
set "PS=powershell"
where pwsh >nul 2>&1 && set "PS=pwsh"
if "%~1"=="" (
  %PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0bench.ps1" run --level standard --open
  pause
) else (
  %PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0bench.ps1" %*
)
exit /b %ERRORLEVEL%
