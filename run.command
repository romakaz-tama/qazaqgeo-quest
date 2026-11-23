#!/bin/sh
# QazaqGeo Quest — запуск на macOS двойным щелчком в Finder.
# Если macOS не даёт открыть файл: правый щелчок → «Открыть», затем «Открыть».
cd "$(dirname "$0")" || exit 1
sh ./run.sh "$@"
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
    echo
    printf "Нажмите Enter, чтобы закрыть окно…"
    read -r _
fi
exit $STATUS
