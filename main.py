"""QazaqGeo Quest — интерактивный тренажёр по географии и достопримечательностям Казахстана.

Запуск (Windows, macOS, Linux):  python main.py   (или run.bat / run.command / run.sh)
Программа запускает локальный сервер на Python и открывает тренажёр в браузере.
Чтобы закрыть программу, закройте окно консоли или нажмите Ctrl+C.

Параметры:  --port 8765      постоянный порт (по умолчанию выбирается свободный)
            --no-browser     не открывать браузер автоматически
            --lan            режим класса: подключение телефонов, планшетов и других
                             компьютеров из той же сети Wi‑Fi (порт по умолчанию 8765)
            --server         работа на сервере (Docker, Render, VPS): без браузера, порт из
                             переменной PORT (по умолчанию 8000), права учителя — по ключу
                             из переменной QAZAQGEO_ADMIN_KEY; данные — в QAZAQGEO_HOME
"""
import sys

MIN_PYTHON = (3, 11)
if sys.version_info < MIN_PYTHON:      # проверка до импорта остального кода
    sys.exit(f"Нужен Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} или новее, а запущен {sys.version.split()[0]}. "
             "Скачайте его с https://www.python.org/downloads/")

import argparse  # noqa: E402
import os  # noqa: E402
import signal  # noqa: E402
import sqlite3  # noqa: E402
import webbrowser  # noqa: E402

from core import config  # noqa: E402
from core.data_repository import DataError, DataRepository  # noqa: E402
from core.stats_store import StatsStore  # noqa: E402

LAN_DEFAULT_PORT = 8765
SERVER_DEFAULT_PORT = 8000


def stop_on_sigterm():
    """Docker и хостинг останавливают программу сигналом SIGTERM — завершаемся так же аккуратно, как по Ctrl+C."""
    def handler(signum, frame):
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, handler)
    except (ValueError, AttributeError):     # не главный поток или нет такого сигнала (Windows)
        pass


def main(argv=None):
    config.safe_console()
    parser = argparse.ArgumentParser(description=config.APP_TITLE)
    parser.add_argument("--port", type=int, default=None, help="номер порта (0 — любой свободный)")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    parser.add_argument("--lan", action="store_true", help="режим класса: доступ из локальной сети")
    parser.add_argument("--server", action="store_true", help="работа на сервере (Docker, Render, VPS)")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"),
                        help="адрес для --server (за nginx на том же сервере — 127.0.0.1)")
    args = parser.parse_args(argv)
    if args.server:
        args.no_browser = True
        if args.port is None:
            try:
                args.port = int(os.environ.get("PORT") or SERVER_DEFAULT_PORT)
            except ValueError:
                print("Переменная PORT должна быть числом")
                return 1
        stop_on_sigterm()

    try:
        repo = DataRepository().load()
    except DataError as e:
        print("Ошибка данных:\n", e)
        return 1
    try:
        stats = StatsStore(config.DB_PATH)
    except sqlite3.Error as e:
        print(f"Не удалось открыть файл статистики {config.DB_PATH}: {e}")
        return 1
    if stats.migrated_from and stats.migrated_from < stats.schema_version():
        print(f"База статистики обновлена до версии {stats.schema_version()} (копия старой — рядом с базой).")
    if stats.integrity() != "ok":
        print("ВНИМАНИЕ: файл статистики повреждён. Резервные копии — в папке", stats.backup_dir())

    from web.server import make_server
    from web.service import Service

    service = Service(repo, stats)
    admin_key = os.environ.get("QAZAQGEO_ADMIN_KEY", "").strip()
    public_url = (os.environ.get("QAZAQGEO_PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    ports = [args.port] if args.port is not None else ([LAN_DEFAULT_PORT, 0] if args.lan else [0])
    httpd = None
    for port in ports:          # в режиме класса пробуем удобный порт 8765, если занят — любой
        try:
            httpd = make_server(service, port, lan=args.lan, server=args.server, host=args.host,
                                admin_key=admin_key, public_url=public_url)
            break
        except OSError as e:
            error = e
    if httpd is None:
        print(f"Не удалось запустить сервер на порту {ports[-1]}: {error}")
        stats.close()
        return 1

    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    print(config.APP_TITLE, flush=True)
    if args.server:
        print(f"Режим сервера: {args.host}:{httpd.server_address[1]}" + (f", адрес {public_url}" if public_url else ""))
        print("Ключ учителя задан." if admin_key else
              "ВНИМАНИЕ: переменная QAZAQGEO_ADMIN_KEY не задана — настройки и загрузка фото недоступны никому.")
        print(f"Данные и статистика: {config.USER_DIR}", flush=True)
        if config.STORAGE_FALLBACK:
            print(f"ВНИМАНИЕ: в папку {os.environ.get('QAZAQGEO_HOME')} нельзя записывать — статистика "
                  f"временно хранится в {config.USER_DIR} и пропадёт при перезапуске. См. docs/DEPLOY.md.",
                  flush=True)
        auto = os.environ.get("QAZAQGEO_AUTO_PHOTOS", "1").strip().lower()
        if auto not in ("0", "no", "false", "off"):
            # На хостинге диск бывает временным (Render Free): после каждого перезапуска папка images/
            # пустая. Докачиваем недостающие фото с Wikimedia Commons в фоне — сайт работает сразу.
            status = service.download_photos(extended=auto == "all")
            if status["running"] and status["todo"]:
                print(f"Скачиваю недостающие фото в фоне: {status['todo']}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("Сервер остановлен.", flush=True)
        finally:
            httpd.server_close()
            stats.close()
        return 0
    print(f"Откройте в браузере: {url}")
    if args.lan:
        print("Режим класса: на телефонах и других компьютерах в той же сети откройте")
        for lan_url in service.lan_urls or ["(адрес в сети не найден — проверьте подключение к Wi‑Fi)"]:
            print(f"    {lan_url}")
        print("Если устройства не подключаются, разрешите доступ для Python в брандмауэре.")
    print(f"Данные и статистика: {config.USER_DIR}")
    print("Для выхода закройте это окно или нажмите Ctrl+C.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nПрограмма завершена.")
    finally:
        httpd.server_close()
        stats.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
