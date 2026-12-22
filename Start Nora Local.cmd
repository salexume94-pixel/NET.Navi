@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
python "%~dp0nora_local.py" %*
if errorlevel 1 pause

