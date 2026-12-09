"""Режим «Путешествие по Казахстану» (core/journey.py + Service)."""
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.achievements import ACHIEVEMENTS
from core.data_repository import DataRepository
from core.journey import PER_STOP, STOPS, build_route, distance_km, journey_questions
from core.models import KIND_MAP
from core.question_generator import MODE_NAMES, MODE_TRAVEL, QuestionGenerator
from core.stats_store import StatsStore
from web.service import Service


class JourneyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()

    def test_distance_almaty_astana(self):
        a = next(p for p in self.repo.places if p.region_id == "almaty_city")
        b = next(p for p in self.repo.places if p.region_id == "astana")
        self.assertTrue(900 < distance_km(a, b) < 1100)          # по прямой около 970 км

    def test_route_has_five_stops_in_different_regions(self):
        for seed in range(50):
            route = build_route(self.repo, random.Random(seed))
            self.assertEqual(len(route), STOPS)
            self.assertEqual(len({s.place.region_id for s in route}), STOPS)
            self.assertEqual([s.number for s in route], list(range(1, STOPS + 1)))

    def test_fifteen_questions_three_per_stop(self):
        gen = QuestionGenerator(self.repo)
        for seed in range(200):
            gen.rng = random.Random(seed)
            route = build_route(self.repo, gen.rng)
            pairs = journey_questions(gen, route)
            self.assertEqual(len(pairs), STOPS * PER_STOP, seed)
            self.assertGreaterEqual(len(pairs), config.MIN_QUESTIONS)
            for n in range(1, STOPS + 1):
                stop_qs = [q for k, q in pairs if k == n]
                self.assertEqual(len(stop_qs), PER_STOP)
                place = route[n - 1].place
                map_q = [q for q in stop_qs if q.kind == KIND_MAP]
                self.assertEqual(len(map_q), 1)
                self.assertEqual(map_q[0].answer, place.region_id)
                self.assertTrue(stop_qs[0].text.startswith(f"Остановка {n} из {STOPS}"))
            for _, q in pairs:
                if q.kind != KIND_MAP:
                    self.assertIn(q.answer, q.options)

    def test_names_mode_and_achievement(self):
        self.assertIn(MODE_TRAVEL, MODE_NAMES)
        self.assertIn("navigator", {a.code for a in ACHIEVEMENTS})


class JourneyServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        repo = DataRepository(config.DATA_DIR, tmp).load()
        self.service = Service(repo, StatsStore(":memory:"), tmp)
        self.service.begin_request("Тестер", local=True)
        self.service.login("Тестер")

    def tearDown(self):
        self.service.stats.close()

    def test_browser_never_sees_future_stops(self):
        state = self.service.start_game(MODE_TRAVEL)
        self.assertEqual(state["total"], STOPS * PER_STOP)
        tr = state["travel"]
        self.assertEqual((tr["stop"], tr["total"], tr["visited"], tr["km"]), (1, STOPS, [], None))
        game = self.service.games[state["game_id"]]
        route = game["travel"]["route"]
        # первое задание остановки — «что это за место?»: название не должно быть в состоянии игры
        self.assertNotIn(route[0]["name"], repr(tr))
        # и внутренний id задания (в нём есть id объекта) тоже не уходит в браузер
        self.assertNotIn(route[0]["id"], repr(state))

    def test_full_journey_saves_route(self):
        state = self.service.start_game(MODE_TRAVEL)
        gid = state["game_id"]
        session = self.service.games[gid]["session"]
        seen_stops = []
        while not session.finished:
            q = session.current_question
            res = self.service.answer(gid, q.answer)
            self.assertTrue(res["correct"])
            if not res["state"]["finished"]:
                tr = res["state"]["travel"]
                seen_stops.append(tr["stop"])
                self.assertEqual(len(tr["visited"]), tr["stop"] - 1)
        self.assertEqual(sorted(set(seen_stops)), list(range(1, STOPS + 1)))
        result = self.service.finish(gid)
        self.assertEqual(len(result["travel"]["route"]), STOPS)
        self.assertGreater(result["travel"]["km"], 0)
        self.assertIn("navigator", {a["code"] for a in result["achievements"]})


if __name__ == "__main__":
    unittest.main()
