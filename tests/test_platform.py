"""Тесты кроссплатформенности: папки данных для Windows/macOS/Linux, режим класса
(подключение других устройств по сети), отдельные игроки на разных устройствах."""
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.data_repository import DataRepository
from core.photos import PhotoDownloader
from core.stats_store import StatsStore
from web.server import lan_addresses, serve_in_background
from web.service import ApiError, Service

ROOT = Path(__file__).resolve().parent.parent


class UserDirTests(unittest.TestCase):
    HOME = Path("/home/aruzhan")

    def test_windows(self):
        env = {"APPDATA": r"C:\Users\Aruzhan\AppData\Roaming"}
        self.assertEqual(config.user_data_dir("win32", env, self.HOME),
                         Path(r"C:\Users\Aruzhan\AppData\Roaming") / "QazaqGeo")
        self.assertEqual(config.user_data_dir("win32", {}, self.HOME),
                         self.HOME / "AppData" / "Roaming" / "QazaqGeo")

    def test_macos(self):
        self.assertEqual(config.user_data_dir("darwin", {}, self.HOME),
                         self.HOME / "Library" / "Application Support" / "QazaqGeo")

    def test_linux(self):
        self.assertEqual(config.user_data_dir("linux", {}, self.HOME), self.HOME / ".local" / "share" / "qazaqgeo")
        self.assertEqual(config.user_data_dir("linux", {"XDG_DATA_HOME": "/data"}, self.HOME),
                         Path("/data") / "qazaqgeo")

    def test_choose_dir(self):
        tmp = Path(tempfile.mkdtemp())
        # переменная окружения важнее всего
        self.assertEqual(config.choose_user_dir(tmp, {"QAZAQGEO_HOME": str(tmp / "x")}), tmp / "x")
        # в QAZAQGEO_HOME писать нельзя (диск хостинга только для root) — временная папка, а не падение
        with mock.patch.object(config, "is_writable", return_value=False):
            self.assertEqual(config.choose_user_dir(tmp, {"QAZAQGEO_HOME": "/data"}),
                             Path(tempfile.gettempdir()) / "qazaqgeo")
        # папка программы доступна для записи — данные рядом с программой
        self.assertEqual(config.choose_user_dir(tmp, {}), tmp)
        # только чтение (Program Files, /opt, приложение macOS) — папка пользователя ОС
        with mock.patch.object(config, "is_writable", return_value=False):
            self.assertEqual(config.choose_user_dir(tmp, {}, "darwin", self.HOME),
                             self.HOME / "Library" / "Application Support" / "QazaqGeo")

    def test_is_writable_leaves_no_files(self):
        tmp = Path(tempfile.mkdtemp())
        self.assertTrue(config.is_writable(tmp / "new"))
        self.assertEqual(list((tmp / "new").iterdir()), [])
        self.assertFalse(config.is_writable(ROOT / "README.md" / "sub"))   # файл вместо папки


class LauncherTests(unittest.TestCase):
    """Скрипты запуска: правильные окончания строк для своей ОС."""

    def test_line_endings(self):
        for name in ("run.bat", "run_class.bat", "build_exe.bat"):
            raw = (ROOT / name).read_bytes()
            self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), f"{name}: нужны CRLF для Windows")
        for name in ("run.sh", "run.command", "build.sh"):
            raw = (ROOT / name).read_bytes()
            self.assertNotIn(b"\r", raw, f"{name}: нужны LF для macOS/Linux")
            self.assertTrue(raw.startswith(b"#!/bin/sh"), name)

    def test_text_files_are_utf8(self):
        for path in list(ROOT.glob("data/*.json")) + list(ROOT.glob("web/static/*")) + list(ROOT.glob("**/*.py")):
            if path.is_file():
                path.read_bytes().decode("utf-8")      # на Windows по умолчанию cp1251 — читаем явно


class ServiceDeviceTests(unittest.TestCase):
    """Логика «кто прислал запрос» без сети."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)
        self.s.begin_request("", True)
        self.s.login("Учитель")

    def tearDown(self):
        self.s.stats.close()

    def test_local_without_header_gets_last_player(self):
        self.s.begin_request("", True)
        self.assertEqual(self.s.stats.player, "Учитель")

    def test_lan_device_without_header_must_log_in(self):
        self.s.lan = True
        self.s.begin_request("", False)
        self.assertEqual(self.s.stats.player, "")
        with self.assertRaises(ApiError):
            self.s.statistics()

    def test_unknown_or_deleted_player_is_logged_out(self):
        self.s.begin_request("Никто", False)
        self.assertEqual(self.s.stats.player, "")

    def test_device_login_does_not_change_default_player(self):
        self.s.lan = True
        self.s.begin_request("", False)
        self.s.login("Аружан")
        self.assertEqual(self.s.stats.get_setting("last_player"), "Учитель")
        self.s.logout()
        self.assertEqual(self.s.stats.get_setting("last_player"), "Учитель")

    def test_host_only_actions(self):
        self.s.lan = True
        self.s.begin_request("Учитель", False)          # даже под именем учителя, но с телефона
        for action in (lambda: self.s.save_settings({"quiz_length": 20}),
                       lambda: self.s.start_photo_download(),
                       lambda: self.s.export_csv(True, self.tmp / "a.csv")):
            with self.assertRaises(ApiError) as cm:
                action()
            self.assertEqual(cm.exception.status, 403)
        self.assertGreaterEqual(self.s.export_csv(False, self.tmp / "me.csv"), 0)   # свои результаты — можно
        self.s.begin_request("Учитель", True)
        self.assertEqual(self.s.save_settings({"quiz_length": 20})["quiz_length"], 20)

    def test_without_lan_everything_is_allowed(self):
        self.s.begin_request("Учитель", False)
        self.s.save_settings({"quiz_length": 15})

    def test_cannot_play_someone_elses_game(self):
        game = self.s.start_game("mixed")
        self.s.begin_request("", True)
        self.s.login("Ерлан")
        with self.assertRaises(ApiError) as cm:
            self.s.answer(game["game_id"], game["question"]["options"][0])
        self.assertEqual(cm.exception.status, 403)
        self.s.begin_request("Учитель", True)
        self.s.answer(game["game_id"], game["question"]["options"][0])


class LanHttpTests(unittest.TestCase):
    """Настоящий сервер в режиме класса: «телефон» обращается по сетевому адресу."""

    @classmethod
    def setUpClass(cls):
        cls.ips = lan_addresses()

    def setUp(self):
        if not self.ips:
            self.skipTest("у компьютера нет адреса в локальной сети")
        self.tmp = Path(tempfile.mkdtemp())
        factory = lambda credits, folder: PhotoDownloader(credits, folder, fetch=lambda url: b"\xff\xd8\xff")
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"),
                               self.tmp, downloader_factory=factory)
        self.httpd, self.local = serve_in_background(self.service, lan=True)
        self.remote = f"http://{self.ips[0]}:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.service.stats.close()

    def call(self, base, path, body=None, player=""):
        headers = {"X-Player": urllib.parse.quote(player), "Content-Type": "application/json"}
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_lan_urls_announced(self):
        _, boot = self.call(self.local, "/api/bootstrap")
        self.assertTrue(boot["host"]["lan"])
        self.assertTrue(boot["host"]["is_host"])
        self.assertIn(self.remote, boot["host"]["urls"])

    def test_two_devices_two_players(self):
        self.call(self.local, "/api/login", {"name": "Учитель"})
        _, boot = self.call(self.remote, "/api/bootstrap")
        self.assertEqual(boot["player"], "")                 # телефон не входит под учителем
        self.assertFalse(boot["host"]["is_host"])
        _, r = self.call(self.remote, "/api/login", {"name": "Аружан"})
        self.assertEqual(r["player"], "Аружан")

        # Обе игры идут одновременно и сохраняются каждому своя
        _, g1 = self.call(self.local, "/api/game/start", {"mode": "mixed"}, "Учитель")
        _, g2 = self.call(self.remote, "/api/game/start", {"mode": "mixed"}, "Аружан")
        st, _ = self.call(self.remote, "/api/game/answer",
                          {"game_id": g1["game_id"], "answer": g1["question"]["options"][0]}, "Аружан")
        self.assertEqual(st, 403)
        for base, g, who in ((self.local, g1, "Учитель"), (self.remote, g2, "Аружан")):
            st, _ = self.call(base, "/api/game/answer", {"game_id": g["game_id"],
                                                          "answer": g["question"]["options"][0]}, who)
            self.assertEqual(st, 200)
            st, res = self.call(base, "/api/game/finish", {"game_id": g["game_id"]}, who)
            self.assertEqual(res["players"][0]["name"], who)
        _, board = self.call(self.remote, "/api/leaderboard", player="Аружан")
        self.assertEqual({r["player"] for r in board}, {"Учитель", "Аружан"})
        self.assertEqual([r["player"] for r in board if r["me"]], ["Аружан"])
        _, stats = self.call(self.remote, "/api/stats", player="Аружан")
        self.assertEqual(stats["totals"]["games"], 1)

    def test_phone_cannot_change_settings_or_download(self):
        self.call(self.local, "/api/login", {"name": "Учитель"})
        self.call(self.remote, "/api/login", {"name": "Аружан"})
        st, _ = self.call(self.remote, "/api/settings", {"quiz_length": 20}, "Аружан")
        self.assertEqual(st, 403)
        st, _ = self.call(self.remote, "/api/photos/download", {}, "Аружан")
        self.assertEqual(st, 403)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(self.remote + "/api/export.csv?all=1&p=" + urllib.parse.quote("Аружан"))
        self.assertEqual(cm.exception.code, 403)
        with urllib.request.urlopen(self.remote + "/api/export.csv?all=0&p=" + urllib.parse.quote("Аружан")) as r:
            self.assertIn("Дата", r.read().decode("utf-8-sig"))
        st, _ = self.call(self.local, "/api/settings", {"quiz_length": 20}, "Учитель")
        self.assertEqual(st, 200)

    def test_files_outside_static_stay_closed_over_network(self):
        for path in ("/../core/config.py", "/images/../../stats.db", "/%2e%2e/main.py"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(self.remote + path)


class DefaultModeTests(unittest.TestCase):
    def test_default_server_is_not_reachable_from_network(self):
        ips = lan_addresses()
        if not ips:
            self.skipTest("нет адреса в локальной сети")
        tmp = Path(tempfile.mkdtemp())
        service = Service(DataRepository(config.DATA_DIR, tmp).load(), StatsStore(":memory:"), tmp)
        httpd, _ = serve_in_background(service)
        self.addCleanup(service.stats.close)
        try:
            with self.assertRaises(OSError):
                urllib.request.urlopen(f"http://{ips[0]}:{httpd.server_address[1]}/api/bootstrap", timeout=3)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
