"""Тесты веб-сервера: настоящий HTTP-сервер на свободном порту, запросы через urllib."""
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.data_repository import DataRepository
from core.models import KIND_MAP
from core.photos import PhotoDownloader
from core.stats_store import StatsStore
from web.server import serve_in_background
from web.service import Service

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.orig_images = config.IMAGES_DIR
        config.IMAGES_DIR = self.tmp
        repo = DataRepository(config.DATA_DIR, self.tmp).load()
        factory = lambda credits, folder: PhotoDownloader(credits, folder, fetch=lambda url: JPEG)
        self.service = Service(repo, StatsStore(":memory:"), self.tmp, downloader_factory=factory)
        self.httpd, self.base = serve_in_background(self.service)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.service.stats.close()
        config.IMAGES_DIR = self.orig_images

    # ---------- помощники ----------
    def get(self, path, raw=False):
        with urllib.request.urlopen(self.base + path) as r:
            data = r.read()
            return (r.status, r.headers, data) if raw else json.loads(data)

    def post(self, path, body=None, raw_body=None):
        data = raw_body if raw_body is not None else json.dumps(body or {}).encode()
        req = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def status(self, path):
        try:
            with urllib.request.urlopen(self.base + path) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def login(self, name="Аружан"):
        code, data = self.post("/api/login", {"name": name})
        self.assertEqual(code, 200)
        return data

    def play_to_end(self, game, pick):
        while not game["finished"]:
            code, res = self.post("/api/game/answer", {"game_id": game["game_id"], "answer": pick(game["question"])})
            self.assertEqual(code, 200, res)
            game = res["state"]
        return self.post("/api/game/finish", {"game_id": game["game_id"]})[1]

    # ---------- тесты ----------
    def test_static_and_security(self):
        status, headers, body = self.get("/", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertEqual(self.status("/app.js"), 200)
        self.assertEqual(self.status("/style.css"), 200)
        self.assertEqual(self.status("/nope.html"), 404)
        self.assertEqual(self.status("/api/nope"), 404)
        # обход каталогов не работает
        self.assertEqual(self.status("/images/../../core/config.py"), 404)
        self.assertEqual(self.status("/../main.py"), 404)

    def test_server_listens_only_locally(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_login_validation(self):
        for bad in ("", "   ", "x" * 30, "<script>"):
            code, data = self.post("/api/login", {"name": bad})
            self.assertEqual(code, 400)
            self.assertTrue(data["error"])
        self.assertEqual(self.post("/api/login", raw_body=b"{oops")[0], 400)
        self.assertEqual(self.post("/api/login", raw_body=b"[1,2]")[0], 400)
        self.assertEqual(self.login()["player"], "Аружан")
        self.assertEqual(self.get("/api/bootstrap")["player"], "Аружан")

    def test_game_requires_login(self):
        code, data = self.post("/api/game/start", {"mode": "mixed"})
        self.assertEqual(code, 401)

    def test_answer_is_not_sent_to_browser(self):
        self.login()
        code, game = self.post("/api/game/start", {"mode": "mixed"})
        self.assertEqual(code, 200)
        q = game["question"]
        self.assertNotIn("answer", q)
        self.assertNotIn("explanation", q)

    def test_full_quiz_correct_answers(self):
        self.login()
        code, game = self.post("/api/game/start", {"mode": "mixed"})

        # «Подсматриваем» правильный ответ через сервис — так проверяется подсчёт баллов
        def pick(q):
            s = self.service.games[game["game_id"]]["session"]
            return s.current_question.answer
        result = self.play_to_end(game, pick)
        p = result["players"][0]
        self.assertEqual(p["correct"], config.QUIZ_LENGTH)
        self.assertEqual(p["answered"], config.QUIZ_LENGTH)
        self.assertEqual(result["mistakes"], [])
        self.assertTrue(result["record"])
        codes = {a["code"] for a in result["achievements"]}
        self.assertTrue({"first_game", "perfect", "streak5", "streak10"} <= codes)
        self.assertEqual(self.get("/api/stats")["totals"]["games"], 1)

    def test_invalid_answers(self):
        self.login()
        _, game = self.post("/api/game/start", {"mode": "mixed"})
        for bad in (None, "", "   ", "такого варианта нет"):
            code, data = self.post("/api/game/answer", {"game_id": game["game_id"], "answer": bad})
            self.assertEqual(code, 400)
        self.assertEqual(self.get(f"/api/game?id={game['game_id']}")["number"], 1, "игра не сдвинулась")
        self.assertEqual(self.post("/api/game/answer", {"game_id": "nope", "answer": "x"})[0], 404)

    def test_map_game(self):
        self.login()
        _, game = self.post("/api/game/start", {"mode": "map"})
        self.assertEqual(game["question"]["kind"], KIND_MAP)
        self.assertNotIn("options", game["question"])
        code, res = self.post("/api/game/answer", {"game_id": game["game_id"], "answer": "abai"})
        self.assertEqual(code, 200)
        self.assertIsNotNone(self.service.repo.region(res["answer"]))
        self.assertTrue(res["answer_text"])

    def test_finish_is_idempotent(self):
        self.login()
        _, game = self.post("/api/game/start", {"mode": "mixed"})
        opt = game["question"]["options"][0]
        self.post("/api/game/answer", {"game_id": game["game_id"], "answer": opt})
        first = self.post("/api/game/finish", {"game_id": game["game_id"]})[1]
        second = self.post("/api/game/finish", {"game_id": game["game_id"]})[1]
        self.assertEqual(first, second)
        self.assertEqual(self.get("/api/stats")["totals"]["games"], 1, "результат сохранён один раз")

    def test_empty_game_gives_no_achievements(self):
        self.login()
        _, game = self.post("/api/game/start", {"mode": "duel", "players": ["Аружан", "Нурлан"]})
        result = self.post("/api/game/finish", {"game_id": game["game_id"]})[1]
        self.assertEqual(result["achievements"], [])
        self.assertEqual(self.get("/api/stats")["totals"]["games"], 0)

    def test_duel_validation_and_turns(self):
        self.login()
        for players in (["Аня"], ["Аня", "аня"], ["Аня", ""], "Аня"):
            self.assertEqual(self.post("/api/game/start", {"mode": "duel", "players": players})[0], 400)
        _, game = self.post("/api/game/start", {"mode": "duel", "players": ["Аружан", "Нурлан"]})
        self.assertEqual(game["turn"], "Аружан")
        _, res = self.post("/api/game/answer", {"game_id": game["game_id"], "answer": game["question"]["options"][0]})
        self.assertEqual(res["state"]["turn"], "Нурлан")
        self.assertIn("Нурлан", self.get("/api/bootstrap")["players"])

    def test_category_and_unknown_mode(self):
        self.login()
        self.assertEqual(self.post("/api/game/start", {"mode": "hack"})[0], 400)
        self.assertEqual(self.post("/api/game/start", {"mode": "category", "category": "hack"})[0], 400)
        code, game = self.post("/api/game/start", {"mode": "category", "category": "space"})
        self.assertEqual(game["question"]["category"], "space")

    def test_review_without_mistakes(self):
        self.login()
        code, data = self.post("/api/game/start", {"mode": "review"})
        self.assertEqual(code, 400)
        self.assertIn("ошибок", data["error"])

    def test_settings(self):
        self.login()
        for bad in (7, 5, 10, "abc"):                       # меньше 15 вопросов выбрать нельзя
            self.assertEqual(self.post("/api/settings", {"quiz_length": bad})[0], 400)
        self.assertEqual(self.post("/api/settings", {"time_limit": 7})[0], 400)
        code, st = self.post("/api/settings", {"quiz_length": 20, "time_limit": 5, "timed_seconds": 60,
                                               "sound": False})
        self.assertEqual((st["quiz_length"], st["time_limit"], st["timed_seconds"], st["sound"]), (20, 5, 60, False))
        self.assertEqual(st["min_questions"], 15)
        _, game = self.post("/api/game/start", {"mode": "mixed"})
        self.assertEqual(game["total"], 20)
        self.assertTrue(295 <= game["time_left"] <= 300)     # 5 минут на всю игру
        _, timed = self.post("/api/game/start", {"mode": "timed"})
        self.assertLessEqual(timed["time_left"], 60)
        self.assertIsNone(timed["total"])

    def test_choose_count_and_time_per_game(self):
        self.login()
        _, g = self.post("/api/game/start", {"mode": "map", "count": 30, "minutes": 0})
        self.assertEqual((g["total"], g["time_left"]), (30, None))
        _, g = self.post("/api/game/start", {"mode": "mixed", "count": 50, "minutes": 10})
        self.assertEqual(g["total"], 50)
        self.assertTrue(590 <= g["time_left"] <= 600)
        _, g = self.post("/api/game/start", {"mode": "timed", "seconds": 300})
        self.assertTrue(295 <= g["time_left"] <= 300)
        _, g = self.post("/api/game/start", {"mode": "daily", "count": 50, "minutes": 3})
        self.assertEqual((g["total"], g["time_left"]), (config.DAILY_LENGTH, None))   # одинаков для всех
        for bad in ({"count": 14}, {"count": 5}, {"count": "x"}, {"minutes": 2}, {"seconds": 30}):
            self.assertEqual(self.post("/api/game/start", {"mode": "mixed", **bad})[0], 400, bad)
        _, d = self.post("/api/game/start", {"mode": "duel", "players": ["Аня", "Ерлан"], "count": 15})
        self.assertEqual(d["total"], 16)                     # поровну: по 8 каждому

    def test_every_topic_has_at_least_15_questions(self):
        self.login()
        for cat in self.get("/api/bootstrap")["categories"]:
            _, g = self.post("/api/game/start", {"mode": "category", "category": cat, "count": 15})
            self.assertEqual(g["total"], 15, cat)

    def test_old_short_quiz_setting_is_raised_to_minimum(self):
        self.login()
        self.service.stats.set_setting("quiz_length", 5)     # значение из прошлой версии
        self.assertEqual(self.get("/api/bootstrap")["settings"]["quiz_length"], 15)
        _, g = self.post("/api/game/start", {"mode": "mixed"})
        self.assertEqual(g["total"], 15)

    def test_search_and_cards(self):
        names = [p["name"] for p in self.get("/api/search?q=%D1%87%D0%B0%D1%80%D1%8B%D0%BD")["items"]]  # «чарын»
        self.assertEqual(names, ["Чарынская ясеневая роща", "Чарынский каньон"])
        self.assertEqual(self.status("/api/search?category=hack"), 400)
        region = self.get("/api/region?id=abai")
        self.assertEqual(region["center"], "Семей")
        self.assertTrue(region["places"])
        self.assertEqual(self.status("/api/region?id=hack"), 404)
        place = self.get("/api/place?id=charyn")
        self.assertIsNone(place["photo"])
        self.assertIn("commons.wikimedia.org", place["credit"]["source"])

    def test_map_data(self):
        m = self.get("/api/map")
        self.assertEqual(len(m["regions"]), 20)
        self.assertTrue(all(r["d"].startswith("M") for r in m["regions"]))
        self.assertEqual([r["city"] for r in m["regions"]][-3:], [True, True, True], "города рисуются последними")
        for p in m["places"]:
            self.assertTrue(0 <= p["x"] <= m["width"] and 0 <= p["y"] <= m["height"])

    def test_gzip_only_when_browser_accepts_it(self):
        import gzip
        for path in ("/api/bootstrap", "/app.js"):
            req = urllib.request.Request(self.base + path, headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.headers["Content-Encoding"], "gzip")
                packed = r.read()
            with urllib.request.urlopen(self.base + path) as r:        # без заголовка — как раньше
                self.assertIsNone(r.headers["Content-Encoding"])
                plain = r.read()
            self.assertEqual(gzip.decompress(packed), plain)
            self.assertLess(len(packed), len(plain) / 2)
        req = urllib.request.Request(self.base + "/api/health", headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req) as r:          # маленький ответ не сжимается; /api/health раньше давал 404
            self.assertIsNone(r.headers["Content-Encoding"])

    def test_photo_download_and_serving(self):
        self.login()
        self.post("/api/photos/download")
        import time
        for _ in range(600):                 # до 30 секунд: на Windows запись файлов медленнее
            st = self.get("/api/photos")
            if not st["running"]:
                break
            time.sleep(0.05)
        self.assertEqual(st["have"], st["total"])
        place = self.get("/api/place?id=charyn")
        status, headers, body = self.get(place["photo"], raw=True)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(body, JPEG)
        _, game = self.post("/api/game/start", {"mode": "photo"})
        photo_q = [q for q in self.service.generator.photo_questions()]
        usable = [pid for pid in self.service.repo.photos if self.service.repo.quiz_photo(pid)]
        self.assertLess(len(usable), st["total"], "снимки из космоса в задания не попадают")
        self.assertEqual(len(photo_q), 2 * len(usable), "по каждому подходящему фото — два задания")
        q = self.service._question_dict(photo_q[0])
        # ссылка на фото в викторине не содержит id места (иначе «/images/tengiz.jpg» подсказывает ответ)
        self.assertTrue(q["image"].startswith("/api/qphoto?t="))
        self.assertNotIn(photo_q[0].object_id, q["image"])
        status, headers, body = self.get(q["image"], raw=True)
        self.assertEqual((status, headers["Content-Type"], body), (200, "image/jpeg", JPEG))
        self.assertEqual(self.status("/api/qphoto?t=nope"), 404)
        self.assertIn("Wikimedia Commons", q["credit"])

    def test_viewed_and_explorer(self):
        self.login()
        for r in self.service.repo.regions:
            data = self.post("/api/viewed", {"id": r.id})[1]
        self.assertEqual(data["viewed"], 20)
        self.assertIn("explorer", [a["code"] for a in data["achievements"]])
        self.assertEqual(self.post("/api/viewed", {"id": "hack"})[0], 404)

    def test_leaderboard_csv_and_profiles(self):
        self.login("Аня")
        _, game = self.post("/api/game/start", {"mode": "mixed"})
        self.post("/api/game/answer", {"game_id": game["game_id"], "answer": game["question"]["options"][0]})
        self.post("/api/game/finish", {"game_id": game["game_id"]})
        board = self.get("/api/leaderboard")
        self.assertEqual(board[0]["player"], "Аня")
        self.assertTrue(board[0]["me"])
        self.assertEqual(self.status("/api/leaderboard?mode=hack"), 400)
        status, headers, body = self.get("/api/export.csv?all=1", raw=True)
        self.assertIn("text/csv", headers["Content-Type"])
        self.assertTrue(body.decode("utf-8-sig").startswith("Дата;Игрок"))
        self.post("/api/player/delete")
        self.assertEqual(self.get("/api/bootstrap")["player"], "")
        self.assertEqual(self.get("/api/leaderboard"), [])


if __name__ == "__main__":
    unittest.main()
