@echo off
rem ============================================================
rem  Build ScarletNexus-Exchange.exe  (PyInstaller, one file)
rem  ASCII only on purpose.
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"

echo [1/2] installing pyinstaller if needed...
"%PY%" -m pip install --disable-pip-version-check --no-input pyinstaller
if errorlevel 1 goto :fail

echo [2/2] building...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name ScarletNexus-Exchange ^
  --version-file version_info.txt ^
  --distpath dist --workpath build --specpath build ^
  snx_gui.py
if errorlevel 1 goto :fail

echo.
echo BUILD OK: dist\ScarletNexus-Exchange.exe
dir /b dist
pause
exit /b 0

:fail
echo.
echo BUILD FAILED
pause
exit /b 1
