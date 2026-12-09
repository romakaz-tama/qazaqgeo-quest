"""Версия 1.8: миграции базы, резервные копии, профиль ученика и панель учителя."""
import json
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.data_repository import DataRepository
from core.stats_store import AVATARS, SCHEMA_VERSION, StatsStore
from web.server import serve_in_background
from web.service import ApiError, Service

# База в том виде, в каком её создавала версия 1.7 (без user_version, у игрока два столбца)
V17_SCHEMA = """
CREATE TABLE players (name TEXT PRIMARY KEY, created_at TEXT NOT NULL);
CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, played_at TEXT NOT NULL, mode TEXT NOT NULL,
    player TEXT NOT NULL, score INTEGER NOT NULL, correct INTEGER NOT NULL, total INTEGER NOT NULL,
    best_streak INTEGER NOT NULL, duration REAL NOT NULL);
CREATE TABLE answers (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL REFERENCES sessions(id)
    ON DELETE CASCADE, question_id TEXT NOT NULL, category TEXT NOT NULL, region_id TEXT, correct INTEGER NOT NULL,
    kind TEXT, difficulty INTEGER);
CREATE TABLE viewed_regions (player TEXT NOT NULL DEFAULT '', region_id TEXT NOT NULL, viewed_at TEXT NOT NULL,
    PRIMARY KEY (player, region_id));
CREATE TABLE achievements (player TEXT NOT NULL DEFAULT '', code TEXT NOT NULL, unlocked_at TEXT NOT NULL,
    PRIMARY KEY (player, code));
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO players VALUES ('Дана', '2026-11-01T10:00:00');
INSERT INTO sessions VALUES (1, '2026-11-02T10:00:00', 'mixed', 'Дана', 150, 8, 15, 4, 120.0);
INSERT INTO answers VALUES (1, 1, 'q1', 'nature', 'abai', 1, 'choice', 1);
INSERT INTO achievements VALUES ('Дана', 'first_game', '2026-11-02T10:00:00');
"""


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "stats.db"

    def test_new_database_has_latest_schema(self):
        st = StatsStore(self.path)
        self.assertEqual(st.schema_version(), SCHEMA_VERSION)
        self.assertEqual(st.integrity(), "ok")
        self.assertFalse(list(self.dir.glob("*.before-*")), "у новой базы копировать нечего")
        st.close()

    def test_v17_database_upgraded_without_losing_data(self):
        con = sqlite3.connect(self.path)
        con.executescript(V17_SCHEMA)
        con.commit()
        con.close()
        st = StatsStore(self.path)
        self.assertEqual(st.migrated_from, 0)
        self.assertEqual(st.schema_version(), SCHEMA_VERSION)
        st.player = "Дана"
        self.assertEqual(st.totals()["games"], 1)
        self.assertEqual(st.totals()["xp"], 150)
        self.assertIn("first_game", st.unlocked())
        info = st.player_info("Дана")
        self.assertEqual((info["avatar"], info["group"]), ("", ""))
        self.assertEqual(info["last_seen"], "2026-11-02T10:00:00", "время входа — по последней игре")
        indexes = {r[0] for r in st.conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn("idx_answers_session", indexes)
        st.close()
        # копия старой базы сохранена и открывается
        backup = self.path.with_name(f"stats.before-v{SCHEMA_VERSION}.db")
        self.assertTrue(backup.exists())
        old = sqlite3.connect(backup)
        self.assertEqual(old.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
        old.close()
        # второй запуск ничего не меняет
        st = StatsStore(self.path)
        self.assertEqual(st.migrated_from, SCHEMA_VERSION)
        st.close()

    def test_daily_backup_once_and_rotation(self):
        st = StatsStore(self.path)
        st.set_player("Ерлан")
        self.assertIsNotNone(st.auto_backup(today="2026-12-01"))
        self.assertIsNone(st.auto_backup(today="2026-12-01"), "вторая копия за день не нужна")
        for day in range(2, 12):
            st.auto_backup(keep=7, today=f"2026-12-{day:02d}")
        names = [b["file"] for b in st.backups()]
        self.assertEqual(len(names), 7)
        self.assertEqual(names[0], "stats-2026-12-11.db")
        copy = StatsStore(st.backup_dir() / names[0])
        self.assertEqual(copy.players(), ["Ерлан"])
        copy.close()
        st.close()

    def test_memory_database_has_no_backups(self):
        st = StatsStore(":memory:")
        self.assertIsNone(st.auto_backup())
        self.assertEqual(st.backups(), [])


class ProfileStoreTests(unittest.TestCase):
    def setUp(self):
        self.st = StatsStore(":memory:")
        self.st.set_player("Айгерим")

    def test_avatar_and_group(self):
        self.st.update_profile("Айгерим", avatar=AVATARS[0], group="  П24-3Г ")
        info = self.st.player_info()
        self.assertEqual((info["avatar"], info["group"]), (AVATARS[0], "П24-3Г"))
        self.assertEqual(self.st.groups(), ["П24-3Г"])
        with self.assertRaises(ValueError):
            self.st.update_profile("Айгерим", avatar="<script>")
        with self.assertRaises(ValueError):
            self.st.update_profile("Айгерим", group="x" * 30)
        with self.assertRaises(ValueError):
            self.st.update_profile("Айгерим", group="<b>")

    def test_rename_keeps_history(self):
        self.st.conn.execute("INSERT INTO sessions(played_at, mode, player, score, correct, total, best_streak,"
                             " duration) VALUES ('2026-12-01T10:00:00', 'mixed', 'Айгерим', 90, 6, 15, 3, 60)")
        self.st.mark_viewed("abai")
        self.st.unlock("first_game")
        self.assertEqual(self.st.rename_player("Айгерим", "Айгерим К."), "Айгерим К.")
        self.assertEqual(self.st.player, "Айгерим К.")
        self.assertEqual(self.st.get_setting("last_player"), "Айгерим К.")
        self.assertEqual(self.st.totals()["games"], 1)
        self.assertEqual(self.st.viewed_regions(), {"abai"})
        self.assertIn("first_game", self.st.unlocked())
        self.st.add_player("Ерлан")
        with self.assertRaises(ValueError):
            self.st.rename_player("Айгерим К.", "ерлан")      # имя занято (без учёта регистра)
        with self.assertRaises(ValueError):
            self.st.rename_player("Айгерим К.", "  ")

    def test_level_and_days(self):
        self.assertEqual(StatsStore.level(0)["level"], 1)
        self.assertEqual(StatsStore.level(199)["level"], 1)
        self.assertEqual(StatsStore.level(200)["level"], 2)
        lv = StatsStore.level(500)
        self.assertEqual((lv["level"], lv["from"], lv["to"]), (2, 200, 800))
        self.assertAlmostEqual(lv["progress"], 0.5)
        self.assertEqual(self.st.play_days(), {"days": 0, "streak": 0})

    def test_class_overview(self):
        self.st.add_player("Ерлан")
        self.st.update_profile("Ерлан", group="9А")
        rows = {r["player"]: r for r in self.st.class_overview()}
        self.assertEqual(set(rows), {"Айгерим", "Ерлан"})
        self.assertEqual(rows["Ерлан"]["group"], "9А")
        self.assertEqual(rows["Ерлан"]["games"], 0)
        self.assertIsNone(rows["Ерлан"]["accuracy"])


class ServiceProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(self.tmp / "stats.db"), self.tmp)
        self.s.begin_request("", True)
        self.s.login("Учитель")

    def tearDown(self):
        self.s.stats.close()

    def play(self):
        g = self.s.start_game("mixed")
        while not g["finished"]:
            g = self.s.answer(g["game_id"], g["question"]["options"][0])["state"]
        return self.s.finish(g["game_id"])

    def test_profile_and_save(self):
        self.play()
        p = self.s.profile()
        self.assertEqual(p["player"], "Учитель")
        self.assertEqual(p["totals"]["games"], 1)
        self.assertEqual(p["rank"], 1)
        self.assertEqual(p["level"]["xp"], p["totals"]["xp"])
        self.assertEqual(p["days"]["streak"], 1)
        self.assertTrue(p["avatars"])
        p = self.s.save_profile({"avatar": AVATARS[2], "group": "П24-3Г", "name": "Ramazan"})
        self.assertEqual((p["player"], p["avatar"], p["group"]), ("Ramazan", AVATARS[2], "П24-3Г"))
        self.assertEqual(p["totals"]["games"], 1)
        self.assertEqual(self.s.bootstrap()["avatar"], AVATARS[2])
        with self.assertRaises(ApiError):
            self.s.save_profile({"avatar": "💀💀"})

    def test_finish_makes_daily_backup(self):
        self.play()
        self.assertEqual(len(self.s.stats.backups()), 1)

    def test_rename_keeps_unfinished_game(self):
        g = self.s.start_game("mixed")
        self.s.save_profile({"name": "Новое имя"})
        self.s.answer(g["game_id"], g["question"]["options"][0])      # игра не стала «чужой»

    def test_admin_overview_and_actions(self):
        self.play()
        self.s.login("Ученик")
        self.s.begin_request("Учитель", True)
        o = self.s.admin_overview()
        self.assertEqual(o["summary"]["players"], 2)
        self.assertEqual(o["summary"]["active"], 1)
        self.assertEqual(o["db"]["integrity"], "ok")
        self.assertEqual(o["db"]["schema"], 3)
        detail = self.s.admin_player("Учитель")
        self.assertEqual(detail["totals"]["games"], 1)
        self.assertEqual(self.s.stats.player, "Учитель", "просмотр чужого профиля не меняет текущего игрока")
        self.s.admin_action("Ученик", "group", "9А")
        self.assertEqual(self.s.admin_overview()["groups"], ["9А"])
        self.assertEqual(self.s.admin_action("Ученик", "rename", "Ученик 2")["player"], "Ученик 2")
        self.s.admin_action("Учитель", "reset")
        self.assertEqual(self.s.admin_player("Учитель")["totals"]["games"], 0)
        self.s.admin_action("Ученик 2", "delete")
        self.assertNotIn("Ученик 2", self.s.stats.players())
        info = self.s.admin_backup()
        self.assertTrue(any(b["file"].startswith("manual-") for b in info["backups"]) or
                        list((self.tmp / "backups").glob("manual-*.db")))
        for bad in (lambda: self.s.admin_action("Никто", "reset"), lambda: self.s.admin_action("Учитель", "drop"),
                    lambda: self.s.admin_player("Никто")):
            with self.assertRaises(ApiError):
                bad()

    def test_admin_only_for_host(self):
        self.s.lan = True
        self.s.begin_request("Учитель", False)            # телефон в классе — не учитель
        for action in (self.s.admin_overview, lambda: self.s.admin_player("Учитель"),
                       lambda: self.s.admin_action("Учитель", "delete"), self.s.admin_backup,
                       lambda: self.s.export_db(self.tmp / "x.db")):
            with self.assertRaises(ApiError) as cm:
                action()
            self.assertEqual(cm.exception.status, 403)
        self.assertIn("Учитель", self.s.stats.players())
        self.s.profile()                                   # свой профиль — можно


class ServerAdminTests(unittest.TestCase):
    """Режим сервера: панель учителя и скачивание базы — только с ключом."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(self.tmp / "s.db"),
                               self.tmp)
        self.httpd, self.base = serve_in_background(self.service, server=True, admin_key="ключ-учителя")

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.service.stats.close()

    def get(self, path, key=""):
        headers = {"X-Player": urllib.parse.quote("Аружан")}
        if key:
            headers["X-Admin-Key"] = urllib.parse.quote(key)
        req = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_key_required(self):
        self.assertEqual(self.get("/api/admin/overview")[0], 403)
        self.assertEqual(self.get("/api/admin/stats.db")[0], 403)
        self.assertEqual(self.get("/api/admin/overview", "не тот")[0], 403)
        code, raw = self.get("/api/admin/overview", "ключ-учителя")
        self.assertEqual(code, 200)
        self.assertIn("players", json.loads(raw))
        code, raw = self.get("/api/admin/stats.db", "ключ-учителя")
        self.assertEqual(code, 200)
        self.assertTrue(raw.startswith(b"SQLite format 3"))


if __name__ == "__main__":
    unittest.main()
