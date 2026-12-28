@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.bat first.
    pause
    exit /b 1
)
echo Installing PyInstaller...
".venv\Scripts\python.exe" -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo PyInstaller install failed.
    pause
    exit /b 1
)
echo Building TamilVoiceTyper.exe...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name TamilVoiceTyper ^
  --collect-all faster_whisper ^
  --collect-all ctranslate2 ^
  --collect-all onnxruntime ^
  --hidden-import=sounddevice ^
  --hidden-import=_sounddevice_data ^
  --hidden-import=pynput.keyboard._win32 ^
  --hidden-import=pynput.mouse._win32 ^
  tamil_voice_typer.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo.
echo Build complete: dist\TamilVoiceTyper.exe
echo Copy dist\TamilVoiceTyper.exe next to your models\ folder and config.json to run.
pause
