@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>&1
if errorlevel 1 goto python_on_path
py -3 -m venv .venv
if not errorlevel 1 goto install

:python_on_path
python -m venv .venv
if errorlevel 1 goto failure

:install
".venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 ".venv\Scripts\python.exe" -m ensurepip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failure
echo Setup complete. Run run.bat to open ScriptForge AI.
exit /b 0

:failure
echo Setup could not finish. Install Python 3.11 or newer and run setup.bat again.
exit /b 1
