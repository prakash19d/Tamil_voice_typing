@echo off
cd /d "%~dp0"
echo === Tamil Voice Typer setup ===
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3.11 -m venv .venv
    if errorlevel 1 python -m venv .venv
    if errorlevel 1 (
        echo Python 3.11 is required. Install it from https://www.python.org/downloads/
        pause
        exit /b 1
    )
)
echo Installing packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Package installation failed.
    pause
    exit /b 1
)
echo Downloading offline Tamil speech model (tamil-244m)...
".venv\Scripts\python.exe" model_setup.py tamil-244m
if errorlevel 1 (
    echo Model download failed.
    pause
    exit /b 1
)
echo Setup complete. Run run.bat to start.
pause
