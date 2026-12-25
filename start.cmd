@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python local-web\server.py --open-edge
) else (
    py -3 local-web\server.py --open-edge
)
if errorlevel 1 pause
