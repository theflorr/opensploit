@echo off
setlocal
cd /d "%~dp0"


where python >nul 2>nul
if errorlevel 1 (
    echo [!] python not found on PATH
    pause
    exit /b 1
)

python "%~dp0tools\update_engine.py" %*
set CODE=%ERRORLEVEL%

if not "%CODE%"=="0" (
    echo.
    echo [!] updater exited with %CODE%
)

pause
exit /b %CODE%
