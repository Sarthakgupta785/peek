@echo off
rem Lists every remote action of the last 30 days (screenshots, camera, lock, power...).
rem Works on this PC without the Peek password, so whoever uses the PC can always check.
cd /d "%~dp0"
".venv\Scripts\python.exe" guardian.py --remote-actions
pause
