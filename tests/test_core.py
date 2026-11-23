"""Автотесты логики (без интерфейса). Запуск: python -m unittest discover tests -v"""
import datetime as dt
import json
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config
from core.achievements import check_achievements
from core.data_repository import DataError, DataRepository
from core.geo import Projector, point_in_polygon
from core.models import KIND_MAP, Question
from core.question_generator import (MODE_CATEGORY, MODE_DUEL, MODE_MAP, MODE_MIXED, MODE_PHOTO,
                                     MODE_REVIEW, MODE_TIMED, QuestionGenerator)
from core.quiz_engine import InvalidAnswerError, QuizSession, SessionFinishedError
from core.stats_store import StatsStore


def q(i, answer="A", difficulty=1, region=None):
    return Question(id=f"q{i}", category="geography", difficulty=difficulty, text="?",
                    options=["A", "B", "C", "D"], answer=answer, region_id=region)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()

    def test_counts(self):
        self.assertEqual(len([r for r in self.repo.regions if not r.is_city]), 17)
        self.assertEqual(len([r for r in self.repo.regions if r.is_city]), 3)
        self.assertGreaterEqual(len(self.repo.places), 40)
        self.assertGreaterEqual(len(self.repo.questions), 50)

    def test_every_region_has_place(self):
        for r in self.repo.regions:
            self.assertTrue(self.repo.places_in(r.id), f"нет объектов в {r.name}")

    def test_no_validation_problems(self):
        self.assertEqual(self.repo.validate(), [])

    def test_search(self):
        self.assertEqual([p.id for p in self.repo.search("чарын")], ["charyn_ash", "charyn"])   # по алфавиту
        self.assertTrue(all(p.category == "nature" for p in self.repo.search(category="nature")))
        self.assertTrue(all(p.region_id == "mangystau" for p in self.repo.search(region_id="mangystau")))

    def test_coords_inside_kazakhstan(self):
        for item in list(self.repo.regions) + list(self.repo.places):
            self.assertTrue(40.3 <= item.lat <= 55.6 and 46.0 <= item.lon <= 87.6, item.id)

    def test_broken_file_reports_error(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            for f in ("regions.json", "objects.json", "questions.json"):
                shutil.copy(config.DATA_DIR / f, tmp / f)
            data = json.loads((tmp / "questions.json").read_text(encoding="utf-8"))
            data["questions"][0]["answer"] = "нет такого"
            (tmp / "questions.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(DataError):
                DataRepository(tmp, tmp).load()
            (tmp / "objects.json").write_text("{ broken", encoding="utf-8")
            with self.assertRaises(DataError):
                DataRepository(tmp, tmp).load()
        finally:
            shutil.rmtree(tmp)

    def test_missing_file(self):
        with self.assertRaises(DataError):
            DataRepository(Path("/nonexistent")).load()


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()

    def setUp(self):
        self.gen = QuestionGenerator(self.repo, random.Random(1))

    def check_question(self, question):
        if question.kind == KIND_MAP:
            self.assertIsNotNone(self.repo.region(question.answer))
            return
        self.assertIn(question.answer, question.options)
        self.assertEqual(len(question.options), len(set(question.options)))
        self.assertGreaterEqual(len(question.options), 2)

    def test_all_modes_produce_valid_questions(self):
        for mode in (MODE_MIXED, MODE_MAP, MODE_PHOTO, MODE_TIMED, MODE_DUEL):
            qs = self.gen.build(mode, 10)
            self.assertEqual(len(qs), 10, mode)
            self.assertEqual(len({x.id for x in qs}), 10, "вопросы повторяются")
            for x in qs:
                self.check_question(x)

    def test_category_mode(self):
        for x in self.gen.build(MODE_CATEGORY, 10, category="history"):
            self.assertEqual(x.category, "history")

    def test_auto_question_count_scales_with_data(self):
        self.assertEqual(len(self.gen.region_center_questions()), 17 * 2)
        self.assertEqual(len(self.gen.place_region_questions()), len(self.repo.places))
        self.assertEqual(len(self.gen.map_questions()), 20 + len(self.repo.places))

    def test_adaptive_prefers_weak_regions(self):
        pool = self.gen.pool(MODE_MIXED)
        rates = {"mangystau": 1.0}
        hits_adaptive = sum(x.region_id == "mangystau"
                            for _ in range(200) for x in self.gen.pick(pool, 5, rates))
        hits_plain = sum(x.region_id == "mangystau"
                         for _ in range(200) for x in self.gen.pick(pool, 5))
        self.assertGreater(hits_adaptive, hits_plain)

    def test_review_only_weak_regions(self):
        qs = self.gen.build(MODE_REVIEW, 10, region_error_rates={"abai": 0.5, "astana": 0.0})
        self.assertTrue(qs)
        self.assertTrue(all(x.region_id == "abai" for x in qs))
        self.assertEqual(self.gen.build(MODE_REVIEW, 10, region_error_rates={}), [])

    def test_daily_is_deterministic(self):
        day = dt.date(2027, 3, 21)
        a = [x.id for x in self.gen.daily(day)]
        b = [x.id for x in QuestionGenerator(self.repo).daily(day)]
        self.assertEqual(a, b)
        self.assertNotEqual(a, [x.id for x in self.gen.daily(dt.date(2027, 3, 22))])


class EngineTests(unittest.TestCase):
    def test_scoring_and_streak_bonus(self):
        s = QuizSession([q(i) for i in range(4)], MODE_MIXED)
        points = [s.submit("A").points for _ in range(4)]
        # 10, 10, 10+5 (серия 3), 10+10 (серия 4)
        self.assertEqual(points, [10, 10, 15, 20])
        self.assertTrue(s.finished)
        self.assertEqual(s.players[0].best_streak, 4)

    def test_wrong_answer_resets_streak(self):
        s = QuizSession([q(i) for i in range(4)], MODE_MIXED)
        s.submit("A"); s.submit("A"); r = s.submit("B")
        self.assertFalse(r.correct)
        self.assertEqual(r.points, 0)
        self.assertEqual(s.players[0].streak, 0)
        self.assertEqual(r.correct_answer, "A")

    def test_difficulty_points(self):
        s = QuizSession([q(0, difficulty=3)], MODE_MIXED)
        self.assertEqual(s.submit("A").points, 20)

    def test_invalid_input(self):
        s = QuizSession([q(0)], MODE_MIXED)
        for bad in (None, "", "   "):
            with self.assertRaises(InvalidAnswerError):
                s.submit(bad)
        with self.assertRaises(InvalidAnswerError):
            s.submit("Z")
        self.assertEqual(s.index, 0, "некорректный ввод не должен двигать игру")
        s.submit("A")
        with self.assertRaises(SessionFinishedError):
            s.submit("A")

    def test_case_insensitive(self):
        question = Question("x", "geography", 1, "?", ["Астана", "Алматы"], "Астана")
        self.assertTrue(question.is_correct("  астана "))

    def test_duel_alternates_players(self):
        s = QuizSession([q(i) for i in range(4)], MODE_DUEL, players=["Аружан", "Нурлан"])
        self.assertEqual(s.current_player.name, "Аружан"); s.submit("A")
        self.assertEqual(s.current_player.name, "Нурлан"); s.submit("B")
        s.submit("A"); s.submit("B")
        summary = s.summary()
        self.assertEqual(summary.winner, "Аружан")

    def test_duel_bad_names(self):
        with self.assertRaises(InvalidAnswerError):
            QuizSession([q(0)], MODE_DUEL, players=["Аня", "  "])
        with self.assertRaises(InvalidAnswerError):
            QuizSession([q(0)], MODE_DUEL, players=["Аня", "Аня"])

    def test_timer(self):
        clock = FakeClock()
        s = QuizSession([q(i) for i in range(50)], MODE_TIMED, time_limit=60, clock=clock)
        s.submit("A")
        clock.t = 59.5
        self.assertFalse(s.finished)
        clock.t = 60.1
        self.assertTrue(s.finished)
        self.assertEqual(s.time_left, 0.0)
        with self.assertRaises(SessionFinishedError):
            s.submit("A")

    def test_map_question(self):
        mq = Question("m", "geography", 2, "Найдите", [], "abai", kind=KIND_MAP)
        s = QuizSession([mq], MODE_MAP, answer_formatter=lambda qq, a: a.upper())
        r = s.submit("abai")
        self.assertTrue(r.correct)
        self.assertEqual(r.correct_answer, "ABAI")

    def test_empty_questions(self):
        with self.assertRaises(ValueError):
            QuizSession([], MODE_MIXED)


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.st = StatsStore(":memory:")
        self.st.set_player("Игрок")   # имя по умолчанию в QuizSession

    def play(self, answers, mode=MODE_MIXED, region="abai"):
        s = QuizSession([q(i, region=region) for i in range(len(answers))], mode)
        for a in answers:
            s.submit(a)
        self.st.save_session(s.summary())
        return s.summary()

    def test_totals_and_error_rates(self):
        self.play(["A", "B", "A", "B"])
        t = self.st.totals()
        self.assertEqual((t["games"], t["correct"], t["total"]), (1, 2, 4))
        self.assertAlmostEqual(self.st.region_error_rates()["abai"], 0.5)
        self.assertEqual(self.st.category_accuracy()["geography"], (2, 4))

    def test_achievements(self):
        summary = self.play(["A"] * 10)
        codes = {a.code for a in check_achievements(self.st, 20, summary)}
        self.assertTrue({"first_game", "perfect", "streak5", "streak10"} <= codes)
        self.assertEqual(check_achievements(self.st, 20, summary), [], "повторно не выдаются")

    def test_explorer(self):
        for i in range(20):
            self.st.mark_viewed(f"r{i}")
        self.st.mark_viewed("r0")
        self.assertEqual(len(self.st.viewed_regions()), 20)
        self.assertIn("explorer", {a.code for a in check_achievements(self.st, 20)})

    def test_reset(self):
        self.play(["A"])
        self.st.reset()
        self.assertEqual(self.st.totals()["games"], 0)

    def test_file_persistence(self):
        path = Path(tempfile.mkdtemp()) / "s.db"
        st = StatsStore(path); st.mark_viewed("abai"); st.close()
        self.assertEqual(StatsStore(path).viewed_regions(), {"abai"})


class GeoTests(unittest.TestCase):
    def test_projection_orientation(self):
        p = Projector(800, 500)
        west = p.to_xy(47, 51)
        east = p.to_xy(47, 85)
        north = p.to_xy(55, 70)
        south = p.to_xy(41, 70)
        self.assertLess(west[0], east[0])
        self.assertLess(north[1], south[1])
        for x, y in (west, east, north, south):
            self.assertTrue(0 <= x <= 800 and 0 <= y <= 500)

    def test_point_in_polygon(self):
        square = [(0, 0), (10, 0), (10, 10), (0, 10)]
        self.assertTrue(point_in_polygon(5, 5, square))
        self.assertFalse(point_in_polygon(15, 5, square))



class ShuffleTests(unittest.TestCase):
    def test_answer_position_is_not_biased(self):
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(7))
        manual = list(repo.questions)
        positions = [x.options.index(x.answer) for x in gen.pick(manual, len(manual))]
        self.assertLess(positions.count(0), len(manual) * 0.4)
        # исходные данные не меняются
        self.assertEqual(repo.questions[0].options, DataRepository().load().questions[0].options)


if __name__ == "__main__":
    unittest.main()
