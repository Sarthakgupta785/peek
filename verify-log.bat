@echo off
rem Checks that no Peek event was changed, deleted, inserted or reordered (tamper-evident log).
cd /d "%~dp0"
".venv\Scripts\python.exe" guardian.py --verify-log
pause
