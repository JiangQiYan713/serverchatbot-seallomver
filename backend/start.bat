@echo off
rem MatrixChatBridge backend launcher for Windows 10/11.
rem Runs in the foreground so MCSManager can track it; type "stop" to exit.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1
set PYTHONDONTWRITEBYTECODE=1
set VENV_PY=%~dp0.venv\Scripts\python.exe

if exist "%VENV_PY%" goto deps

set BASE_PY=
where py >nul 2>nul && set BASE_PY=py -3
if not defined BASE_PY where python >nul 2>nul && set BASE_PY=python
if not defined BASE_PY (
  echo [ERROR] Python 3.11+ not found. Install it from https://www.python.org/ and tick "Add python.exe to PATH".
  exit /b 1
)
%BASE_PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo [ERROR] Python 3.11 or newer is required.
  exit /b 1
)
echo [INFO] Creating virtual environment in .venv ...
%BASE_PY% -m venv .venv
if errorlevel 1 (
  echo [ERROR] Failed to create .venv
  exit /b 1
)

:deps
rem Reinstall dependencies only when requirements.txt changed.
fc /b requirements.txt .venv\requirements.installed >nul 2>nul
if not errorlevel 1 goto config
echo [INFO] Installing dependencies into .venv ...
"%VENV_PY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo [ERROR] Dependency installation failed. Check the network or pip mirror settings.
  exit /b 1
)
copy /y requirements.txt .venv\requirements.installed >nul

:config
if exist config.yml goto run
copy config.example.yml config.yml >nul
echo [INFO] Created config.yml from config.example.yml.
echo [INFO] Fill in the Matrix homeserver, bot account, password and room ID, then start again.
exit /b 1

:run
set MATRIX_BRIDGE_LAUNCHER=start.bat
"%VENV_PY%" -m app --config "%~dp0config.yml" %*
set EXIT_CODE=%errorlevel%
rem Exit code 75 means "update installed, restart me".
if not "%EXIT_CODE%"=="75" exit /b %EXIT_CODE%
echo [INFO] Restarting the backend after the update ...
rem cmd reads this file while running it, so a new launcher is swapped in
rem and started within one already-parsed line.
if exist "%~dp0start.bat.new" (move /y "%~dp0start.bat.new" "%~f0" >nul & "%~f0" %*)
goto deps
