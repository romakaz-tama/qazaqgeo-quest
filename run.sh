#!/bin/sh
# QazaqGeo Quest — запуск на Linux и macOS (из терминала: ./run.sh или sh run.sh).
# Режим класса для телефонов в той же сети: ./run.sh --lan
cd "$(dirname "$0")" || exit 1
for PY in python3 python; do
    if command -v "$PY" >/dev/null 2>&1 && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        exec "$PY" main.py "$@"
    fi
done
echo "Не найден Python 3.11 или новее."
echo "  Ubuntu/Debian:  sudo apt install python3"
echo "  Fedora:         sudo dnf install python3"
echo "  macOS:          https://www.python.org/downloads/  (или brew install python)"
exit 1
