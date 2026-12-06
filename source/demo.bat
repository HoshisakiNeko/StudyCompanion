@echo off
cd /d "%~dp0"
if "%DATABASE_PATH%"=="" set DATABASE_PATH=demo.db
echo ============================================
echo   Study Companion - Demo Launcher
echo   DB : %DATABASE_PATH%
echo   URL: http://127.0.0.1:5000
echo   Stop: press Ctrl+C
echo ============================================
echo.
python app.py
pause
