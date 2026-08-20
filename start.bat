@echo off
title JARVIS - Voice AI Assistant
cd /d "%~dp0"

REM Activate virtual environment if it exists
if exist .venv\Scripts\activate.bat (
    call .venv\Scripts\activate.bat
) else (
    echo [WARNING] Virtual environment not found. Run setup.bat first.
    echo           Press any key to try running with system Python...
    pause >nul
)

REM Launch JARVIS
python run.py %*

REM If JARVIS exits, keep window open so user can see any errors
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] JARVIS exited with an error. Check the messages above.
    pause
)
