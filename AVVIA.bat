@echo off
cd /d "%~dp0"
start "" venv\Scripts\pythonw.exe mano_mouse.py %1
