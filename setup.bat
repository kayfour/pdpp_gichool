@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

echo ==========================================
echo   gichool 환경 자동 설치 시작 (Python 3.14)
echo ==========================================
echo 현재 폴더: %CD%
echo.

REM 1. Python 확인 (없으면 winget으로 Python 3.14 자동 설치 시도)
where python >nul 2>nul
if errorlevel 1 (
    echo [안내] Python이 감지되지 않았습니다. winget으로 Python 3.14 자동 설치를 시도합니다...
    where winget >nul 2>nul
    if errorlevel 1 (
        echo [오류] winget을 사용할 수 없습니다. python.org에서 Python 3.14를 직접 설치하세요.
        echo 설치 시 "Add python.exe to PATH" 옵션을 반드시 체크하세요.
        pause
        exit /b 1
    )

    winget install --id Python.Python.3.14 -e --source winget --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo [오류] Python 3.14 자동 설치에 실패했습니다. python.org에서 직접 설치하세요.
        pause
        exit /b 1
    )

    REM 방금 설치한 Python 3.14를 현재 창 PATH에 임시 반영
    set "PATH=%LOCALAPPDATA%\Programs\Python\Python314;%LOCALAPPDATA%\Programs\Python\Python314\Scripts;%PATH%"

    where python >nul 2>nul
    if errorlevel 1 (
        echo [안내] Python 설치가 완료되었습니다. 창을 닫고 setup.bat을 한 번 더 실행해 주세요.
        pause
        exit /b 0
    )
)

REM 2. requirements.txt 확인
if not exist "requirements.txt" (
    echo [오류] requirements.txt 파일을 찾을 수 없습니다.
    pause
    exit /b 1
)

REM 3. 가상환경(.venv) 생성
if exist ".venv\Scripts\python.exe" (
    echo [안내] 기존 .venv 폴더가 이미 존재합니다. 패키지 설치만 진행합니다.
) else (
    echo [1/3] 가상환경(.venv) 생성 중...
    python -m venv .venv
    if errorlevel 1 (
        echo [오류] 가상환경 생성에 실패했습니다.
        pause
        exit /b 1
    )
)

REM 4. pip 업그레이드 및 패키지 일괄 설치
echo.
echo [2/3] pip 최신화 중...
".venv\Scripts\python.exe" -m pip install --upgrade pip

echo.
echo [3/3] requirements.txt 패키지 일괄 설치 중...
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [오류] 일부 패키지 설치 중 문제가 발생했습니다.
    pause
    exit /b 1
)

echo.
echo ==========================================
echo   설치가 모두 완료되었습니다!
echo   start.bat을 더블클릭하여 실행하세요.
echo ==========================================
pause