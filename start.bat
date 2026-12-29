@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [오류] 가상환경이 없습니다. 먼저 setup.bat을 실행하세요.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" app.py
pause