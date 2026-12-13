"""Тесты возможностей версии 1.0: игроки, настройки, рейтинг, экспорт, фото, карта."""
import csv
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.data_repository import DataRepository
from core.geo import Projector, label_point, load_geojson_regions, point_in_polygon
from core.models import PhotoCredit, Question
from core.photos import PhotoDownloader, bundled_path, download_url, install_bundled, target_path
from core.question_generator import MODE_DUEL, MODE_MIXED, MODE_PHOTO, QuestionGenerator
from core.quiz_engine import QuizSession
from core.stats_store import StatsStore

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def q(i, region=None):
    return Question(id=f"q{i}", category="geography", difficulty=1, text="?",
                    options=["A", "B"], answer="A", region_id=region)


def play(st, answers, mode=MODE_MIXED, players=None, region="abai"):
    s = QuizSession([q(i, region) for i in range(len(answers))], mode, players=players or [st.player])
    for a in answers:
        s.submit(a)
    st.save_session(s.summary())


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.st = StatsStore(":memory:")

    def test_name_validation(self):
        self.assertEqual(StatsStore.validate_name("  Аружан   Б "), "Аружан Б")
        for bad in ("", "   ", "x" * 21, "<script>", "a;b"):
            with self.assertRaises(ValueError):
                StatsStore.validate_name(bad)

    def test_case_insensitive_player(self):
        self.st.add_player("Нурлан")
        self.assertEqual(self.st.add_player("нурлан"), "Нурлан")
        self.assertEqual(self.st.players(), ["Нурлан"])

    def test_stats_are_per_player(self):
        self.st.set_player("Аня")
        play(self.st, ["A", "A"])
        self.st.mark_viewed("abai")
        self.st.unlock("first_game")
        self.st.set_player("Ерлан")
        self.assertEqual(self.st.totals()["games"], 0)
        self.assertEqual(self.st.viewed_regions(), set())
        self.assertEqual(self.st.unlocked(), {})
        play(self.st, ["B"])
        self.st.set_player("Аня")
        self.assertEqual(self.st.totals()["correct"], 2)
        self.assertEqual(self.st.region_error_rates(), {"abai": 0.0})

    def test_reset_only_current_player(self):
        self.st.set_player("Аня"); play(self.st, ["A"])
        self.st.set_player("Ерлан"); play(self.st, ["A"])
        self.st.reset()
        self.assertEqual(self.st.totals()["games"], 0)
        self.st.set_player("Аня")
        self.assertEqual(self.st.totals()["games"], 1)

    def test_delete_player(self):
        self.st.set_player("Аня"); play(self.st, ["A"])
        self.st.delete_player("Аня")
        self.assertNotIn("Аня", self.st.players())
        self.assertEqual(self.st.leaderboard(), [])

    def test_settings(self):
        self.assertEqual(self.st.get_setting("quiz_length"), config.QUIZ_LENGTH)
        self.st.set_setting("quiz_length", 15)
        self.st.set_setting("sound", False)
        self.assertEqual(self.st.get_setting("quiz_length"), 15)
        self.assertIs(self.st.get_setting("sound"), False)
        self.assertEqual(self.st.get_setting("unknown", "x"), "x")

    def test_last_player_remembered(self):
        path = Path(tempfile.mkdtemp()) / "s.db"
        st = StatsStore(path); st.set_player("Дана"); st.close()
        self.assertEqual(StatsStore(path).get_setting("last_player"), "Дана")

    def test_leaderboard_and_record(self):
        self.st.set_player("Аня"); play(self.st, ["A", "A", "A"])
        self.st.set_player("Ерлан"); play(self.st, ["A"]); play(self.st, ["B"])
        board = self.st.leaderboard()
        self.assertEqual([r["player"] for r in board], ["Аня", "Ерлан"])
        self.assertEqual(board[1]["games"], 2)
        self.assertEqual(self.st.best_score(MODE_MIXED), 10)
        self.assertEqual(self.st.leaderboard(MODE_DUEL), [])

    def test_duel_saved_for_both(self):
        self.st.set_player("Аня")
        play(self.st, ["A", "B"], mode=MODE_DUEL, players=["Аня", "Ерлан"])
        self.assertEqual({r["player"] for r in self.st.leaderboard(MODE_DUEL)}, {"Аня", "Ерлан"})

    def test_daily_progress(self):
        self.st.set_player("Аня"); play(self.st, ["A", "B"])
        (day, acc, n), = self.st.daily_progress()
        self.assertEqual((acc, n), (0.5, 2))

    def test_export_csv(self):
        self.st.set_player("Аня"); play(self.st, ["A", "B"])
        self.st.set_player("Ерлан"); play(self.st, ["A"])
        path = Path(tempfile.mkdtemp()) / "out.csv"
        self.assertEqual(self.st.export_csv(path), 2)
        self.assertEqual(self.st.export_csv(path, all_players=False), 1)
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.reader(f, delimiter=";"))
        self.assertEqual(rows[0][0], "Дата")
        self.assertEqual(rows[1][1], "Ерлан")
        self.assertEqual(rows[1][6], "100")

    def test_migration_from_draft_db(self):
        path = Path(tempfile.mkdtemp()) / "old.db"
        con = sqlite3.connect(path)
        con.executescript("CREATE TABLE viewed_regions (region_id TEXT PRIMARY KEY, viewed_at TEXT NOT NULL);"
                          "CREATE TABLE achievements (code TEXT PRIMARY KEY, unlocked_at TEXT NOT NULL);"
                          "INSERT INTO viewed_regions VALUES ('abai', '2026-01-01');"
                          "INSERT INTO achievements VALUES ('first_game', '2026-01-01');")
        con.commit(); con.close()
        st = StatsStore(path)
        self.assertEqual(st.viewed_regions(), {"abai"})
        self.assertIn("first_game", st.unlocked())


class PhotoTests(unittest.TestCase):
    def credit(self, pid="charyn", file="Panorama(sharyn).jpg", width=1479):
        return PhotoCredit(pid, file, width, "Iris", "PD", "https://x")

    def test_url_and_target(self):
        c = self.credit()
        self.assertIn("Special:FilePath/Panorama%28sharyn%29.jpg?width=960", download_url(c))
        self.assertNotIn("width", download_url(self.credit(width=600)))
        self.assertEqual(target_path(Path("img"), self.credit(file="A.JPEG")).name, "charyn.jpg")
        self.assertEqual(target_path(Path("img"), self.credit(file="a.png")).name, "charyn.png")

    def test_download_skips_existing_and_reports_errors(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "a.jpg").write_bytes(JPEG)
        credits = {pid: self.credit(pid, f"{pid}.jpg") for pid in ("a", "b", "c", "d")}

        def fetch(url):
            if "c.jpg" in url:
                raise OSError("нет сети")
            if "d.jpg" in url:
                return b"<html>error</html>"
            return JPEG

        report = PhotoDownloader(credits, folder, fetch=fetch).run()
        self.assertEqual(report.downloaded, ["b"])
        self.assertEqual(report.skipped, ["a"])
        self.assertEqual(set(report.failed), {"c", "d"})
        self.assertTrue((folder / "b.jpg").exists())
        self.assertFalse(any(p.suffix == ".part" for p in folder.iterdir()))

    def test_bundled_photos_copied_without_internet(self):
        """Фото из data/photos/ (не с Commons) копируются в images/ без интернета, подпись — с названием сайта."""
        repo = DataRepository().load()
        bundled = {pid: c for pid, c in repo.photos.items() if c.bundled}
        self.assertGreaterEqual(len(bundled), 6)
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(sorted(install_bundled(repo.photos, folder)), sorted(bundled))
        self.assertEqual(install_bundled(repo.photos, folder), [])          # второй раз — ничего не копирует
        self.assertTrue((folder / "koblandy.jpg").read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertIn("Google Maps", bundled["koblandy"].caption)

        def fetch(url):
            raise AssertionError("фото из проекта не должно скачиваться: " + url)
        report = PhotoDownloader(bundled, Path(tempfile.mkdtemp()), fetch=fetch).run()
        self.assertEqual(sorted(report.downloaded), sorted(bundled))

    def test_photos_enable_photo_questions(self):
        folder = Path(tempfile.mkdtemp())
        repo = DataRepository(config.DATA_DIR, folder).load()
        gen = QuestionGenerator(repo, random.Random(1))
        self.assertEqual(gen.photo_questions(), [])
        (folder / "charyn.jpg").write_bytes(JPEG)
        qs = gen.photo_questions()
        self.assertEqual(len(qs), 2)
        for x in qs:
            self.assertIn(x.answer, x.options)
        self.assertTrue(any(x.id.startswith("auto_photo_") for x in gen.pool(MODE_PHOTO)))

    def test_photo_data_integrity(self):
        repo = DataRepository().load()
        self.assertGreaterEqual(len(repo.photos), 55)
        for pid, c in repo.photos.items():
            self.assertIsNotNone(repo.place(pid))
            self.assertTrue(c.license, pid)
            if c.bundled:       # фото не с Commons входит в проект: файл должен лежать в data/photos/
                self.assertTrue(bundled_path(c).is_file(), pid)
                self.assertTrue(c.author and c.site and c.source.startswith("https://"), pid)
            else:
                self.assertTrue(c.source.startswith("https://commons.wikimedia.org/wiki/File:"), pid)


class MapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()
        cls.shapes = load_geojson_regions(config.GEOJSON_FILE, {r.id: r.id for r in cls.repo.regions})

    def test_all_regions_have_borders(self):
        self.assertEqual(set(self.shapes), {r.id for r in self.repo.regions})

    def test_label_point_inside_region(self):
        for r in self.repo.regions:
            if r.is_city:
                continue
            lon, lat = label_point(self.shapes[r.id])
            self.assertTrue(any(point_in_polygon(lon, lat, ring) for ring in self.shapes[r.id]), r.id)

    def test_objects_inside_their_region(self):
        exceptions = {"medeu", "shymbulak", "big_almaty_lake", "sayram"}
        cities = [r for r in self.repo.regions if r.is_city]
        regions = cities + [r for r in self.repo.regions if not r.is_city]
        for p in self.repo.places:
            if p.id in exceptions:
                continue
            found = next((r.id for r in regions
                          if any(point_in_polygon(p.lon, p.lat, ring) for ring in self.shapes[r.id])), None)
            self.assertEqual(found, p.region_id, p.id)

    def test_zoom_inverse(self):
        pr = Projector(900, 600, zoom=3.5, pan=(-120, 40))
        lat, lon = pr.to_latlon(*pr.to_xy(45.5, 63.2))
        self.assertAlmostEqual(lat, 45.5)
        self.assertAlmostEqual(lon, 63.2)

    def test_kazakh_questions(self):
        qs = QuestionGenerator(self.repo).kazakh_name_questions()
        self.assertTrue(any(x.answer == "Өскемен" for x in qs))
        for x in qs:
            self.assertIn(x.answer, x.options)


if __name__ == "__main__":
    unittest.main()
