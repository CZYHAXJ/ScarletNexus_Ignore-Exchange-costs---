@echo off
rem ============================================================
rem  Scarlet Nexus - exchange bypass  (GUI launcher)
rem  ASCII only on purpose: cmd.exe reads .cmd as ANSI/GBK.
rem  Uses pythonw.exe so no console window stays open.
rem ============================================================
setlocal
set "PYW=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"
start "" "%PYW%" "%~dp0snx_gui.py"
exit /b 0
