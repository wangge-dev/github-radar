@echo off
cd /d "%~dp0"
python -X utf8 server.py --stop %*
if errorlevel 1 pause
