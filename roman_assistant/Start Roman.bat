@echo off
setlocal
set "ROMAN_DIR=%USERPROFILE%\Documents\Prashan's_AI\roman_assistant"
if not exist "%ROMAN_DIR%\main.py" set "ROMAN_DIR=%~dp0"
if not exist "%ROMAN_DIR%\main.py" (
    echo Roman could not find main.py.
    echo Expected project folder: "%USERPROFILE%\Documents\Prashan's_AI\roman_assistant"
    pause
    exit /b 1
)
cd /d "%ROMAN_DIR%"
where pythonw >nul 2>nul
if errorlevel 1 (
    python main.py
) else (
    start "" pythonw main.py
)
