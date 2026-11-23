@echo off
chcp 65001 >nul
REM Сборка QazaqGeo Quest в папку dist\QazaqGeo (Windows).
REM Требуется: Python 3.11+, затем один раз: pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onedir ^
  --name QazaqGeo ^
  --add-data "data;data" ^
  --add-data "web\static;web\static" ^
  main.py
if errorlevel 1 (
  echo Сборка не удалась. Проверьте, что установлен PyInstaller: pip install pyinstaller
  exit /b 1
)
echo.
echo Готово: dist\QazaqGeo\QazaqGeo.exe
echo При запуске откроется окно консоли и браузер с тренажёром.
echo Фото и статистика сохраняются рядом с QazaqGeo.exe, а если там нельзя писать
echo (например, в Program Files) - в папке %%APPDATA%%\QazaqGeo
