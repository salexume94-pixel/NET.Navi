@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not "%~1"=="" goto cli
python "%~dp0personality_ui.py"
if errorlevel 1 pause
exit /b
:cli
python "%~dp0nora_local.py" %*
if errorlevel 1 pause
