@echo off
title JARVIS Setup
echo.
echo ================================================
echo   JARVIS - Voice AI Assistant Setup
echo ================================================
echo.

REM Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in PATH.
    echo         Download Python 3.10+ from https://www.python.org/downloads/
    echo         Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

echo [1/3] Creating virtual environment...
python -m venv .venv
if %errorlevel% neq 0 (
    echo [ERROR] Failed to create virtual environment.
    pause
    exit /b 1
)

echo [2/3] Activating environment and installing dependencies...
call .venv\Scripts\activate.bat
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

echo [3/3] Setting up configuration...
if not exist .env (
    copy .env.example .env >nul
    echo         Created .env from template.
    echo         Please edit .env to add your API keys before first run.
) else (
    echo         .env already exists, skipping.
)

echo.
echo ================================================
echo   Setup complete!
echo.
echo   Next steps:
echo     1. Edit .env to add your API keys
echo     2. Double-click start.bat to launch JARVIS
echo ================================================
echo.
pause
