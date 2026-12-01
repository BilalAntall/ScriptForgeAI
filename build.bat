@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.bat first.
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --noconfirm ScriptForgeAI.spec
if errorlevel 1 exit /b 1
echo Build complete. Open dist\ScriptForgeAI.exe.
