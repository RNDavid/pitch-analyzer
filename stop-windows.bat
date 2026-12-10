@echo off
rem Double-click to stop Pitch Analyzer. Your analyses are kept in the data folder.
cd /d "%~dp0"
docker compose down
echo Stopped.
pause
