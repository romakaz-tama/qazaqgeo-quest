"""Тесты работы на сервере (--server, Docker, Render) и установки как приложения (PWA)."""
import json
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.data_repository import DataRepository
from core.stats_store import StatsStore
from web.server import STATIC_DIR, serve_in_background
from web.service import ApiError, Service

ROOT = Path(__file__).resolve().parent.parent
KEY = "ключ-учителя-123"


def request(url, body=None, player="", key="", method=None):
    headers = {"X-Player": urllib.parse.quote(player)}
    if key:
        headers["X-Admin-Key"] = urllib.parse.quote(key)      # как encodeURIComponent в браузере
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def j(raw):
    return json.loads(raw.decode("utf-8")) if raw else {}


class ServerModeTests(unittest.TestCase):
    """Программа на сервере за прокси: все запросы приходят с 127.0.0.1, но учитель — только по ключу."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)
        self.httpd, self.base = serve_in_background(self.service, server=True, admin_key="secret-key")
        request(self.base + "/api/login", {"name": "Айгерім"})

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.service.stats.close()

    def boot(self, key=""):
        return j(request(self.base + "/api/bootstrap", player="Айгерім", key=key)[2])

    def test_localhost_is_not_teacher_on_server(self):
        """Главная опасность: за nginx/Render каждый запрос «с 127.0.0.1» — нельзя считать его учителем."""
        b = self.boot()
        self.assertTrue(b["host"]["server"])
        self.assertFalse(b["host"]["is_host"])
        status, _, _ = request(self.base + "/api/settings", {"quiz_length": 20}, player="Айгерім")
        self.assertEqual(status, 403)

    def test_cyrillic_teacher_key(self):
        self.service.admin_key = KEY
        self.assertTrue(self.boot(KEY)["host"]["is_host"])
        self.assertFalse(self.boot("ключ")["host"]["is_host"])

    def test_teacher_key(self):
        self.assertFalse(self.boot("wrong")["host"]["is_host"])
        self.assertTrue(self.boot("secret-key")["host"]["is_host"])
        status, _, body = request(self.base + "/api/settings", {"quiz_length": 20}, player="Айгерім", key="secret-key")
        self.assertEqual(status, 200, body)

    def test_names_are_hidden_from_pupils(self):
        self.assertEqual(self.boot()["players"], [])
        self.assertEqual(self.boot("secret-key")["players"], ["Айгерім"])

    def test_pupil_cannot_delete_or_reset(self):
        for path in ("/api/player/delete", "/api/stats/reset"):
            status, _, body = request(self.base + path, {}, player="Айгерім")
            self.assertEqual(status, 403, path)
            self.assertIn("учителю", j(body)["error"])
        status, _, _ = request(self.base + "/api/player/delete", {}, player="Айгерім", key="secret-key")
        self.assertEqual(status, 200)

    def test_csv_of_all_players_needs_key(self):
        url = self.base + "/api/export.csv?all=1&p=" + urllib.parse.quote("Айгерім")
        self.assertEqual(request(url)[0], 403)
        status, headers, raw = request(url, key="secret-key")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["Content-Type"])

    def test_health_and_head(self):
        status, _, body = request(self.base + "/healthz")
        self.assertEqual((status, j(body)["ok"], j(body)["version"]), (200, True, config.APP_VERSION))
        status, headers, body = request(self.base + "/", method="HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertIn("text/html", headers["Content-Type"])

    def test_security_headers(self):
        _, headers, _ = request(self.base + "/")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotIn("Strict-Transport-Security", headers)          # по http — без HSTS

    def test_hsts_behind_https_proxy(self):
        """Render и nginx открывают сайт по https и сообщают об этом заголовком X-Forwarded-Proto."""
        req = urllib.request.Request(self.base + "/", headers={"X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(req, timeout=10) as r:
            self.assertIn("max-age=", r.headers["Strict-Transport-Security"])

    def test_health_reports_storage(self):
        _, _, body = request(self.base + "/healthz")
        self.assertIn(j(body)["storage"], ("ok", "temporary"))

    def test_pwa_files_are_served(self):
        for path, ctype in (("/manifest.webmanifest", "application/manifest+json"), ("/sw.js", "javascript"),
                            ("/icons/icon-192.png", "image/png")):
            status, headers, _ = request(self.base + path)
            self.assertEqual(status, 200, path)
            self.assertIn(ctype, headers["Content-Type"], path)


class AutoPhotosTests(unittest.TestCase):
    def test_server_downloads_missing_photos_without_teacher_key(self):
        """На хостинге с временным диском папка images/ после перезапуска пустая —
        main.py --server сам докачивает фото (download_photos не требует ключа учителя)."""
        from core.photos import PhotoDownloader
        tmp = Path(tempfile.mkdtemp())
        factory = lambda credits, folder: PhotoDownloader(credits, folder, fetch=lambda url: b"\xff\xd8\xff")
        s = Service(DataRepository(config.DATA_DIR, tmp).load(), StatsStore(":memory:"), tmp,
                    downloader_factory=factory)
        s.server = s.lan = True
        s.begin_request("", True, "")                     # ученик без ключа
        with self.assertRaises(ApiError):
            s.start_photo_download()                      # вручную — только учитель
        s.download_photos()
        deadline = time.time() + 20
        while s.photo_job["running"] and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(s.photos_status()["have"], len(s.repo.photos))


class ServerLimitsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)
        self.s.server = self.s.lan = True

    def tearDown(self):
        self.s.stats.close()

    def test_without_admin_key_nobody_is_teacher(self):
        self.s.admin_key = ""
        self.s.begin_request("", True, "")
        self.assertFalse(self.s.client_local)
        self.s.begin_request("", True, "anything")
        self.assertFalse(self.s.client_local)

    def test_too_many_profiles(self):
        self.s.MAX_PLAYERS = 3
        self.s.begin_request("", True)
        for name in ("А", "Б", "В"):
            self.s.login(name)
        with self.assertRaises(ApiError):
            self.s.login("Г")
        self.s.login("А")                          # существующий игрок входит как раньше

    def test_old_games_are_forgotten(self):
        self.s.begin_request("", True)
        self.s.login("Игрок")
        self.s.begin_request("Игрок", False)
        self.s.MAX_GAMES = 5
        for _ in range(12):
            self.s.start_game("mixed")
        self.assertLessEqual(len(self.s.games), 5)
        for g in self.s.games.values():
            g["created"] -= self.s.GAME_TTL + 1
        self.s.start_game("mixed")
        self.assertEqual(len(self.s.games), 1)


@unittest.skipIf(sys.platform == "win32", "SIGTERM на Windows работает иначе")
class LaunchTests(unittest.TestCase):
    def test_main_server_uses_port_env_and_stops_on_sigterm(self):
        """Так программу запускают Docker и Render: python main.py --server, порт в PORT, остановка — SIGTERM."""
        home = str(Path(tempfile.mkdtemp()) / "новая папка" / "данные")   # ещё не существует
        env = dict(os.environ, PORT="0", QAZAQGEO_HOME=home, QAZAQGEO_ADMIN_KEY="k", PYTHONUNBUFFERED="1",
                   QAZAQGEO_AUTO_PHOTOS="0")      # в тестах не ходим в интернет за фото
        proc = subprocess.Popen([sys.executable, str(ROOT / "main.py"), "--server", "--host", "127.0.0.1"],
                                cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8")
        try:
            port, lines = None, []
            deadline = time.time() + 30
            while port is None and time.time() < deadline:
                line = proc.stdout.readline()
                lines.append(line)
                m = re.search(r"Режим сервера: [\d.]+:(\d+)", line)
                if m:
                    port = int(m.group(1))
            self.assertIsNotNone(port, "".join(lines))
            self.assertTrue(any("Ключ учителя задан" in ln for ln in lines + [proc.stdout.readline()]))
            status, _, body = request(f"http://127.0.0.1:{port}/healthz")
            self.assertEqual(status, 200)
            self.assertTrue(Path(home, "stats.db").exists(), "данные — в QAZAQGEO_HOME")
            proc.send_signal(signal.SIGTERM)
            out, _ = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn("Сервер остановлен", out)
        finally:
            if proc.poll() is None:
                proc.kill()


def png_size(path: Path):
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", raw[16:24])


class FilesTests(unittest.TestCase):
    def test_manifest(self):
        m = json.loads((STATIC_DIR / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"][0], "/")
        sizes = {i["sizes"] for i in m["icons"]}
        self.assertTrue({"192x192", "512x512"} <= sizes)
        self.assertTrue(any(i.get("purpose") == "maskable" for i in m["icons"]))
        for icon in m["icons"]:
            w, h = png_size(STATIC_DIR / icon["src"].lstrip("/"))
            self.assertEqual(f"{w}x{h}", icon["sizes"], icon["src"])

    def test_service_worker_caches_existing_files(self):
        sw = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")
        shell = json.loads(re.search(r"const SHELL = (\[.*?\]);", sw, re.S).group(1))
        for path in shell:
            if path != "/":
                self.assertTrue((STATIC_DIR / path.lstrip("/")).is_file(), path)
        self.assertIn(config.APP_VERSION, sw, "новая версия — новое имя кэша, иначе телефоны покажут старую")

    def test_index_links_pwa(self):
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        for part in ('rel="manifest"', 'name="theme-color"', 'rel="apple-touch-icon"', "viewport-fit=cover"):
            self.assertIn(part, html)
        self.assertEqual(png_size(STATIC_DIR / "icons" / "apple-touch-icon.png"), (180, 180))

    def test_dockerfile(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^USER \w+")                  # не от root
        self.assertIn("HEALTHCHECK", text)
        self.assertIn('"--server"', text)
        self.assertIn("QAZAQGEO_HOME=/data", text)
        ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
        for secret in (".env", "stats.db", ".git"):
            self.assertIn(secret, ignore)

    def test_deploy_configs(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("нет PyYAML")
        render = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))["services"][0]
        self.assertEqual(render["healthCheckPath"], "/healthz")
        keys = {v["key"]: v for v in render["envVars"]}
        self.assertTrue(keys["QAZAQGEO_ADMIN_KEY"]["generateValue"])
        compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
        self.assertIn("qazaqgeo-data:/data", compose["services"]["qazaqgeo"]["volumes"])
        for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
            self.assertIn("jobs", yaml.safe_load(wf.read_text(encoding="utf-8")), wf.name)

    def test_secrets_not_in_git(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
        for item in (".env", "stats.db"):
            self.assertIn(item, ignore)


if __name__ == "__main__":
    unittest.main()
