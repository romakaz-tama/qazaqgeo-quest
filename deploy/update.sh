#!/bin/sh
# Обновить программу на сервере из GitHub (вариант Б, без Docker):  sudo sh deploy/update.sh
set -e
cd /opt/qazaqgeo
sudo -u qazaqgeo git pull --ff-only
python3 tools/validate_data.py
systemctl restart qazaqgeo
sleep 2
curl -sf http://127.0.0.1:8000/healthz && echo "\nQazaqGeo обновлён и работает"
