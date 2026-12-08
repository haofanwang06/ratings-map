@echo off
rem Double-click to open the ratings map. Close this window to stop it.
cd /d "%~dp0"
start "" http://127.0.0.1:8765
python server.py
pause
