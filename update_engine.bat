@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PY="
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY (
    where py >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo [!] python not found on PATH
    if "%~1"=="" pause
    exit /b 1
)

%PY% "%~dp0tools\update_engine.py" %*
set CODE=%ERRORLEVEL%

if not "%CODE%"=="0" (
    echo.
    echo [!] updater exited with %CODE%
)

if "%~1"=="" pause
exit /b %CODE%
