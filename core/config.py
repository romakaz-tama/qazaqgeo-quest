"""Общие настройки приложения: пути к файлам и игровые константы.

Программа работает на Windows, macOS и Linux. Неизменяемые данные (data/, web/)
лежат рядом с кодом или внутри собранной программы (PyInstaller: sys._MEIPASS).
Изменяемые файлы — статистика и скачанные фото — хранятся:
  1) в папке из переменной окружения QAZAQGEO_HOME, если она задана;
  2) рядом с программой, если туда можно писать (обычный случай для курсовой);
  3) иначе в стандартной папке пользователя своей ОС (см. user_data_dir).
"""
import os
import sys
import tempfile
from pathlib import Path

APP_NAME = "QazaqGeo Quest"
APP_VERSION = "1.8"
APP_TITLE = f"{APP_NAME} {APP_VERSION} — тренажёр по географии Казахстана"


def safe_console():
    """Кириллица в консоли Windows. Если вывод идёт не в окно консоли, а в файл или в журнал
    (GitHub Actions, планировщик), Windows по умолчанию пишет в cp1252 — и print("Регионов")
    падает с UnicodeEncodeError. Переключаем такой вывод на UTF-8; в самом окне консоли
    Python и так выводит Юникод."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def user_data_dir(platform: str = sys.platform, env=os.environ, home: Path = None) -> Path:
    """Стандартная папка данных пользователя для каждой ОС."""
    home = Path(home or Path.home())
    if platform.startswith("win"):
        base = env.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(base) / "QazaqGeo"
    if platform == "darwin":
        return home / "Library" / "Application Support" / "QazaqGeo"
    base = env.get("XDG_DATA_HOME") or str(home / ".local" / "share")   # Linux и другие Unix
    return Path(base) / "qazaqgeo"


def is_writable(folder: Path) -> bool:
    """Проверка записью пробного файла: права и «только чтение» на всех ОС ведут себя по-разному."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".qg_write_test"):
            pass
        return True
    except OSError:
        return False


def choose_user_dir(program_dir: Path, env=os.environ, platform: str = sys.platform, home: Path = None) -> Path:
    if env.get("QAZAQGEO_HOME"):
        wanted = Path(env["QAZAQGEO_HOME"]).expanduser()
        if is_writable(wanted):
            return wanted
        # Например, диск хостинга подключён с правами только для root: не падаем, а работаем
        # во временной папке и громко пишем об этом в журнал (main.py) и в /healthz
        return Path(tempfile.gettempdir()) / "qazaqgeo"
    if is_writable(program_dir):
        return program_dir
    return user_data_dir(platform, env, home)


if getattr(sys, "frozen", False):           # собранная программа (.exe, .app, Linux-бинарник)
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    PROGRAM_DIR = Path(sys.executable).resolve().parent
    if sys.platform == "darwin" and PROGRAM_DIR.parent.name == "Contents":
        PROGRAM_DIR = PROGRAM_DIR.parent.parent.parent     # папка, где лежит QazaqGeo.app
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent
    PROGRAM_DIR = BUNDLE_DIR
USER_DIR = choose_user_dir(PROGRAM_DIR)
# True — QAZAQGEO_HOME задана, но писать туда нельзя: данные пропадут при перезапуске
STORAGE_FALLBACK = bool(os.environ.get("QAZAQGEO_HOME")) and \
    USER_DIR != Path(os.environ["QAZAQGEO_HOME"]).expanduser()
BASE_DIR = BUNDLE_DIR

DATA_DIR = BUNDLE_DIR / "data"
IMAGES_DIR = USER_DIR / "images"
DB_PATH = USER_DIR / "stats.db"
EXPORT_DIR = USER_DIR

REGIONS_FILE = DATA_DIR / "regions.json"
OBJECTS_FILE = DATA_DIR / "objects.json"
QUESTIONS_FILE = DATA_DIR / "questions.json"
PHOTOS_FILE = DATA_DIR / "photos.json"
# Фото не с Wikimedia Commons (например, с Google Maps) лежат прямо в проекте и копируются в images/
BUNDLED_PHOTOS_DIR = DATA_DIR / "photos"
# Настоящие границы областей (OpenStreetMap, деление 2022 года)
GEOJSON_FILE = DATA_DIR / "kazakhstan_regions.geojson"

# Игровые параметры по умолчанию (часть меняется в «Настройках»)
QUIZ_LENGTH = 15            # вопросов по умолчанию (минимум — MIN_QUESTIONS)
DAILY_LENGTH = 15           # вопросов в ежедневном челлендже
TIMED_SECONDS = 120         # длительность режима «На время», секунд
POINTS_BY_DIFFICULTY = {1: 10, 2: 15, 3: 20}
STREAK_BONUS_FROM = 3       # бонус начисляется с 3-го верного ответа подряд
STREAK_BONUS = 5
STREAK_BONUS_MAX = 25
# Насколько сильнее показывать вопросы по «слабым» регионам (0 — без адаптации)
ADAPTIVE_STRENGTH = 3.0

DEFAULT_SETTINGS = {
    "quiz_length": QUIZ_LENGTH,
    "time_limit": 0,            # ограничение времени на игру, минут (0 — без ограничения)
    "timed_seconds": TIMED_SECONDS,
    "sound": True,
    "show_labels": True,
    "last_player": "",
}
# Выбор перед каждой игрой (и значения по умолчанию в «Настройках»)
MIN_QUESTIONS = 15
QUIZ_LENGTH_CHOICES = (15, 20, 25, 30, 40, 50)
TIME_LIMIT_CHOICES = (0, 3, 5, 10, 15, 20)        # минут на всю игру; 0 — без ограничения
TIMED_CHOICES = (60, 120, 180, 300)               # секунд в режиме «На время»

PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif")
PHOTO_WIDTH = 960           # ширина скачиваемых превью
HTTP_USER_AGENT = f"QazaqGeoQuest/{APP_VERSION} (educational desktop app; Python urllib)"
