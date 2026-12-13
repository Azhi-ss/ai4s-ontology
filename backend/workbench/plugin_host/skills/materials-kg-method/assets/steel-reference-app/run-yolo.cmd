@echo off
cd /d "%~dp0"
conda run --no-capture-output -n yolo python app.py
pause
