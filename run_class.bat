@echo off
chcp 65001 >nul
REM QazaqGeo Quest — режим класса: телефоны и другие компьютеры в той же сети Wi-Fi
cd /d "%~dp0"
call run.bat --lan
