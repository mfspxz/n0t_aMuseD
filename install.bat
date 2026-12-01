@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo === Installing muse-drive from local repository ===

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

cd /d "%SCRIPT_DIR%"

where uv >nul 2>&1
if %ERRORLEVEL% equ 0 (
    echo Syncing dependencies into .venv with uv...
    echo + uv sync
    uv sync
    if !ERRORLEVEL! neq 0 (
        echo Error: uv sync failed.
        exit /b 1
    )
) else (
    echo 'uv' was not found; falling back to Python venv + pip.
    where python >nul 2>&1
    if !ERRORLEVEL! neq 0 (
        echo Error: Python 3.10+ is required. Install it from https://www.python.org/downloads/
        exit /b 1
    )
    if not exist ".venv\Scripts\python.exe" (
        echo + python -m venv .venv
        python -m venv .venv
        if !ERRORLEVEL! neq 0 exit /b 1
    )
    echo + .venv\Scripts\python -m pip install -e .
    .venv\Scripts\python -m pip install --upgrade pip >nul
    .venv\Scripts\python -m pip install -e .
    if !ERRORLEVEL! neq 0 (
        echo Error: pip install failed.
        exit /b 1
    )
)

echo.
echo ========================================
echo   muse-drive installation complete!
echo ========================================
echo.
echo Next: run the one-shot setup wizard
echo   .venv\Scripts\n0t_aMuseD.exe wizard
echo It verifies your Muse sign-in, mounts M:, and offers an optional
echo Google Drive snapshot. Every permission request is explained first.
echo.

endlocal
