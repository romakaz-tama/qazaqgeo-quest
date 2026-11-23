@echo off
chcp 65001 >nul
REM QazaqGeo Quest — запуск на Windows. Режим класса: run.bat --lan
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 main.py %*
) else (
  python main.py %*
)
if errorlevel 1 (
  echo.
  echo Если пишет, что python не найден: установите Python 3.11+ с https://www.python.org/downloads/
  echo и отметьте галочку "Add python.exe to PATH".
  pause
)
