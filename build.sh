#!/bin/sh
# Сборка QazaqGeo Quest для macOS и Linux в папку dist/.
# Требуется: Python 3.11+, затем один раз: python3 -m pip install pyinstaller
# Собирать нужно на той ОС, для которой нужна программа (PyInstaller не делает кросс-сборку).
cd "$(dirname "$0")" || exit 1
if [ "$(uname)" = "Darwin" ]; then
    # macOS: приложение QazaqGeo.app; при запуске открывается окно Терминала с сервером и браузер
    python3 -m PyInstaller --noconfirm --clean --onedir --name QazaqGeo \
        --add-data "data:data" --add-data "web/static:web/static" main.py || exit 1
    echo "Готово: dist/QazaqGeo/QazaqGeo (запускать из Терминала или двойным щелчком)"
else
    python3 -m PyInstaller --noconfirm --clean --onedir --name QazaqGeo \
        --add-data "data:data" --add-data "web/static:web/static" main.py || exit 1
    echo "Готово: dist/QazaqGeo/QazaqGeo"
fi
echo "Статистика и фото сохраняются рядом с программой, а если там нельзя писать —"
echo "в папке пользователя (macOS: ~/Library/Application Support/QazaqGeo, Linux: ~/.local/share/qazaqgeo)."
