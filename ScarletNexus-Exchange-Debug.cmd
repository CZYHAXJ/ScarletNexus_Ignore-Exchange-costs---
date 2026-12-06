@echo off
rem ============================================================
rem  Scarlet Nexus - exchange bypass  (diagnostic launcher)
rem  Keeps a console open so errors are visible.
rem  ASCII only on purpose.
rem ============================================================
setlocal
set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python.exe"
"%PY%" "%~dp0snx_gui.py"
echo.
echo ---- exit code %errorlevel% ----
pause
