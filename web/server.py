"""Веб-сервер на стандартной библиотеке Python (http.server).

По умолчанию сервер слушает только 127.0.0.1 — программа доступна лишь на этом компьютере.
С ключом --lan (режим класса) он открыт для устройств той же сети: телефонов, планшетов,
компьютеров на Windows, macOS, Linux — нужен только браузер.
С ключом --server программа работает на сервере (Docker, Render, VPS): права учителя — по ключу.
Браузер получает страницу из web/static и общается с Python через JSON-запросы /api/...
"""
from __future__ import annotations

import gzip
import json
import mimetypes
import socket
import socketserver
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from core import config, i18n

from .service import ApiError, Service

STATIC_DIR = config.BUNDLE_DIR / "web" / "static"
MAX_BODY = 64 * 1024
GZIP_CACHE: dict = {}      # сжатые статические файлы: (путь, время изменения, размер) → байты
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")


def safe_file(base: Path, relative: str):
    """Защита от обхода каталогов: /images/../../stats.db не пройдёт."""
    base = base.resolve()
    target = (base / relative).resolve()
    if base != target and base not in target.parents:
        return None
    return target if target.is_file() else None


class Handler(BaseHTTPRequestHandler):
    service: Service = None          # задаётся в make_server
    server_version = "QazaqGeo"
    _head = False

    def _write(self, raw: bytes):
        if not self._head:
            self.wfile.write(raw)

    # ---------- маршрутизация ----------
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = url.path
        if path in ("/healthz", "/api/health"):          # проверка «сервер жив» для хостинга и Docker
            return self.send_json(self.service.health())
        if path.startswith("/api/"):
            routes = {
                "/api/bootstrap": lambda: self.service.bootstrap(),
                "/api/map": lambda: self.service.map_data(),
                "/api/region": lambda: self.service.region_dict(q.get("id", "")),
                "/api/place": lambda: self.service.place_dict(q.get("id", "")),
                "/api/search": lambda: self.service.search(q.get("q", ""), q.get("category") or None,
                                                           q.get("region") or None, q.get("scope", "main")),
                "/api/map/layer": lambda: self.service.map_layer(q.get("layer", ""), q.get("category") or None),
                "/api/game": lambda: self.service.game_state(q.get("id", "")),
                "/api/stats": lambda: self.service.statistics(),
                "/api/leaderboard": lambda: self.service.leaderboard(q.get("mode") or None),
                "/api/photos": lambda: self.service.photos_status(),
                "/api/credits": lambda: self.service.credits(),
                "/api/profile": lambda: self.service.profile(),
                "/api/admin/overview": lambda: self.service.admin_overview(),
                "/api/admin/player": lambda: self.service.admin_player(q.get("name", "")),
            }
            if path == "/api/export.csv":
                return self.send_csv(q.get("all", "1") == "1", q.get("p", ""))
            if path == "/api/admin/stats.db":
                return self.send_db()
            if path == "/api/qphoto":
                return self.send_file(self.service.quiz_photo_path(q.get("t", "")), cache=True)
            return self.call(routes.get(path))
        if path == "/":
            path = "/index.html"
        if path.startswith("/images/"):
            return self.send_file(safe_file(config.IMAGES_DIR, path[len("/images/"):]), cache=True)
        return self.send_file(safe_file(STATIC_DIR, path.lstrip("/")))

    def do_HEAD(self):
        """HEAD — как GET, но без тела ответа (так проверяют сайт некоторые мониторы доступности)."""
        self._head = True
        try:
            self.do_GET()
        finally:
            self._head = False

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self.read_json()
        except ApiError as e:
            return self.send_json({"error": str(e)}, e.status)
        s = self.service
        routes = {
            "/api/login": lambda: s.login(body.get("name", "")),
            "/api/logout": lambda: s.logout(),
            "/api/player/delete": lambda: s.delete_player(),
            "/api/settings": lambda: s.save_settings(body),
            "/api/viewed": lambda: s.region_viewed(body.get("id", "")),
            "/api/game/start": lambda: s.start_game(body.get("mode", ""), body.get("category"), body.get("players"),
                                                    body.get("count"), body.get("minutes"), body.get("seconds"),
                                                    body.get("extended", False)),
            "/api/game/answer": lambda: s.answer(body.get("game_id", ""), body.get("answer")),
            "/api/game/finish": lambda: s.finish(body.get("game_id", "")),
            "/api/stats/reset": lambda: s.reset_stats(),
            "/api/photos/download": lambda: s.start_photo_download(bool(body.get("extended"))),
            "/api/ai/retrain": lambda: s.retrain_request(),
            "/api/profile": lambda: s.save_profile(body),
            "/api/admin/player": lambda: s.admin_action(str(body.get("name", "")), str(body.get("action", "")),
                                                        body.get("value")),
            "/api/admin/backup": lambda: s.admin_backup(),
        }
        return self.call(routes.get(path))

    # ---------- вспомогательное ----------
    def is_local(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def admin_header(self) -> str:
        # ключ может быть на кириллице, а заголовки — латиница: браузер присылает его закодированным
        return unquote(self.headers.get("X-Admin-Key", "")[:600])[:200]

    def end_headers(self):
        # Базовая защита страниц в интернете: браузер не угадывает тип файла,
        # страницу нельзя встроить в чужой сайт, адрес не утекает на другие сайты
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "same-origin")
        headers = getattr(self, "headers", None)     # при испорченном запросе заголовков может не быть
        if self.service.server and headers is not None and \
                headers.get("X-Forwarded-Proto", "").lower() == "https":
            # Сайт открыт по https через прокси хостинга (Render, nginx): браузер запомнит,
            # что этот адрес открывается только по https
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def player_header(self) -> str:
        # HTTP-заголовки — латиница, поэтому имя приходит закодированным (encodeURIComponent)
        return unquote(self.headers.get("X-Player", ""))[:40]

    def call(self, func, player=None):
        if func is None:
            return self.send_json({"error": "Неизвестный адрес"}, 404)
        try:
            with self.service.lock:
                self.service.begin_request(self.player_header() if player is None else player, self.is_local(),
                                           self.admin_header())
                result = func()
        except ApiError as e:
            return self.send_json({"error": str(e)}, e.status)
        except Exception:      # ошибка в программе: пишем в консоль, пользователю — понятный текст
            traceback.print_exc()
            return self.send_json({"error": "Внутренняя ошибка программы"}, 500)
        return self.send_json(result)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ApiError("Слишком большой запрос", 413)
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError("Некорректный JSON")
        if not isinstance(data, dict):
            raise ApiError("Ожидался JSON-объект")
        return data

    def lang_header(self) -> str:
        # язык интерфейса, выбранный в браузере: "ru" или "kk"
        return i18n.pick(self.headers.get("X-Lang", "").strip().lower())

    # Сжатие gzip: слой карты «сёла» весит ~560 КБ, а сжатый — в несколько раз меньше.
    # Для телефонов в классе и сервера в интернете это заметно быстрее. Маленькие ответы не сжимаем.
    GZIP_MIN = 1024
    GZIP_TYPES = ("application/json", "text/", "application/javascript", "image/svg", "application/manifest")

    def _compressed(self, raw: bytes, ctype: str, cache_key=None) -> bytes:
        """Сжимает ответ, если браузер это умеет (заголовок Accept-Encoding) и тип — текст."""
        if len(raw) < self.GZIP_MIN or not ctype.startswith(self.GZIP_TYPES) \
                or "gzip" not in self.headers.get("Accept-Encoding", ""):
            return raw
        if cache_key is not None and cache_key in GZIP_CACHE:
            return GZIP_CACHE[cache_key]
        packed = gzip.compress(raw, compresslevel=6)
        if cache_key is not None:
            GZIP_CACHE[cache_key] = packed
        return packed

    def _send_body(self, raw: bytes, ctype: str, cache_control: str, status=200, cache_key=None):
        body = self._compressed(raw, ctype, cache_key)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        if body is not raw:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self._write(body)

    def send_json(self, data, status=200):
        data = i18n.translate(data, self.lang_header())     # подписи Python — на языке игрока
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_body(raw, "application/json; charset=utf-8", "no-store", status)

    def send_file(self, path, cache=False):
        if path is None:
            return self.send_json({"error": "Файл не найден"}, 404)
        raw = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        # сжатые статические файлы запоминаем до их изменения (ключ — путь и время изменения)
        stat = path.stat()
        self._send_body(raw, ctype, "max-age=86400" if cache else "no-cache",
                        cache_key=(str(path), stat.st_mtime_ns, stat.st_size))

    def send_csv(self, all_players: bool, player: str):
        # Ссылка на скачивание не может нести заголовок, поэтому игрок — в параметре ?p=
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.csv"
            try:
                with self.service.lock:
                    self.service.begin_request(player, self.is_local(), self.admin_header())
                    self.service.export_csv(all_players, path)
            except ApiError as e:
                return self.send_json({"error": str(e)}, e.status)
            raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="qazaqgeo_results.csv"')
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self._write(raw)

    def send_db(self):
        """Копия базы для учителя. Файл скачивается через fetch с заголовком X-Admin-Key (ключ не в адресе)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stats.db"
            try:
                with self.service.lock:
                    self.service.begin_request(self.player_header(), self.is_local(), self.admin_header())
                    self.service.export_db(path)
            except ApiError as e:
                return self.send_json({"error": str(e)}, e.status)
            raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.sqlite3")
        self.send_header("Content-Disposition", 'attachment; filename="qazaqgeo_stats.db"')
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write(raw)

    def log_message(self, fmt, *args):        # не засоряем консоль каждым запросом
        if self.service.server and args and str(args[0]).startswith(("GET /healthz", "GET /api/health")):
            return
        if self.service.server or (args and str(args[1]).startswith(("4", "5")) and str(args[1]) != "404"):
            super().log_message(fmt, *args)   # на сервере — журнал всех запросов (видно в логах хостинга)


def lan_addresses() -> list[str]:
    """IP-адреса этого компьютера в локальной сети (без интернета тоже работает)."""
    found = []
    try:   # «подключение» UDP ничего не отправляет, но показывает адрес основного интерфейса
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.168.255.255", 9))
            found.append(sk.getsockname()[0])
    except OSError:
        pass
    # Дополнительно — адреса по имени компьютера. На macOS (и в сетях без DNS) этот запрос
    # может висеть ~35 секунд, поэтому ждём не дольше 2 секунд в отдельном потоке.
    by_name: list[str] = []

    def lookup():
        try:
            by_name.extend(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
        except OSError:
            pass

    t = threading.Thread(target=lookup, daemon=True)
    t.start()
    t.join(timeout=2)
    found.extend(list(by_name))
    return [ip for ip in dict.fromkeys(found) if not ip.startswith(("127.", "0."))]


class FastServer(ThreadingHTTPServer):
    """ThreadingHTTPServer без обратного DNS-запроса при запуске.

    Стандартный HTTPServer.server_bind вызывает socket.getfqdn(адрес) — узнаёт «полное имя»
    компьютера. На macOS (и в некоторых сетях Windows) этот запрос может висеть до 30 секунд,
    и программа стартует с большой задержкой. Имя нам не нужно — берём адрес как есть."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def make_server(service: Service, port: int = 0, lan: bool = False, server: bool = False,
                host: str = "0.0.0.0", admin_key: str = "", public_url: str = "") -> ThreadingHTTPServer:
    """port=0 — система выберет свободный порт; lan=True — доступ из локальной сети;
    server=True — работа на сервере: слушает host, права учителя — только по admin_key."""
    handler = type("BoundHandler", (Handler,), {"service": service})
    httpd = FastServer((host if server else "0.0.0.0" if lan else "127.0.0.1", port), handler)
    httpd.daemon_threads = True
    service.lan = lan or server
    service.server = server
    service.admin_key = admin_key if server else ""
    service.public_url = public_url
    if lan and not server:
        service.lan_urls = [f"http://{ip}:{httpd.server_address[1]}" for ip in lan_addresses()]
    return httpd


def serve_in_background(service: Service, port: int = 0, lan: bool = False, **server_options):
    """Сервер в фоновом потоке (для тестов). server_options — как у make_server: server, admin_key…"""
    if server_options.get("server"):
        server_options.setdefault("host", "127.0.0.1")
    httpd = make_server(service, port, lan, **server_options)
    # poll_interval 0,05 с: shutdown() в тестах ждёт не полсекунды, а 50 мс
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"
