@echo off
cd /d "%~dp0"
python personality_ui.py
if errorlevel 1 pause
