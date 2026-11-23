"""Тесты нейросети (core/neural.py), её подключения к игре и новых проверок моделей данных."""
import copy
import math
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, neural
from core.data_repository import DataRepository
from core.models import KIND_MAP, Place, Question, Region
from core.neural import FEATURE_NAMES, MIN_TRAINED, N_FEATURES, KnowledgeModel, NeuralNet
from core.quiz_engine import QuizSession
from core.stats_store import StatsStore
from web.service import Service


def q(qid="q1", cat="nature", kind="choice", diff=2, region="almaty_region"):
    opts = [] if kind == KIND_MAP else ["А", "Б"]
    return Question(qid, cat, diff, "Текст?", opts, region if kind == KIND_MAP else "А", kind=kind, region_id=region)


class MathTests(unittest.TestCase):
    def test_sigmoid_is_safe_for_huge_numbers(self):
        self.assertEqual(neural.sigmoid(1000), 1.0)
        self.assertEqual(neural.sigmoid(-1000), 0.0)
        self.assertAlmostEqual(neural.sigmoid(0), 0.5)

    def test_feature_vector_matches_names(self):
        x = neural.features(neural.Item.of(q()), neural.Profile(), neural.Memory())
        self.assertEqual(len(x), N_FEATURES)
        self.assertEqual(len(FEATURE_NAMES), N_FEATURES)
        self.assertTrue(all(-1.0 <= v <= 1.0 for v in x))

    def test_backprop_matches_numeric_gradient(self):
        """Производная, которую считает train_one, совпадает с численной (проверка обратного распространения)."""
        net = NeuralNet(seed=3)
        x = [random.Random(1).uniform(-1, 1) for _ in range(N_FEATURES)]
        y, eps = 1.0, 1e-5

        def loss(n):
            p = n.predict(x)
            return -(y * math.log(p) + (1 - y) * math.log(1 - p))

        for layer, idx in (("w2", (4,)), ("w1", (2, 7)), ("b1", (5,))):
            plus, minus = copy.deepcopy(net), copy.deepcopy(net)
            target_p, target_m = getattr(plus, layer), getattr(minus, layer)
            if len(idx) == 2:
                target_p[idx[0]][idx[1]] += eps
                target_m[idx[0]][idx[1]] -= eps
            else:
                target_p[idx[0]] += eps
                target_m[idx[0]] -= eps
            numeric = (loss(plus) - loss(minus)) / (2 * eps)
            step = copy.deepcopy(net)
            step.train_one(x, y, lr=1.0, l2=0.0)
            before = getattr(net, layer)
            after = getattr(step, layer)
            if len(idx) == 2:
                analytic = before[idx[0]][idx[1]] - after[idx[0]][idx[1]]
            else:
                analytic = before[idx[0]] - after[idx[0]]
            self.assertAlmostEqual(numeric, analytic, places=5, msg=layer)

    def test_learns_and_beats_baseline(self):
        """Игрок хорошо знает природу и плохо — историю: сеть должна это уловить."""
        rnd, rows = random.Random(4), []
        for i in range(700):
            cat = rnd.choice(["nature", "history"])
            ok = rnd.random() < (0.9 if cat == "nature" else 0.2)
            rows.append(("Ира", f"{cat}_{i % 40}", cat, "choice", 2, "almaty_region", int(ok)))
        model = KnowledgeModel()
        metrics = model.fit(rows)
        self.assertGreater(metrics["accuracy"], metrics["baseline_accuracy"])
        self.assertLess(metrics["loss"], metrics["baseline_loss"])
        self.assertGreater(model.chance("Ира", q("new1", cat="nature")), 0.7)
        self.assertLess(model.chance("Ира", q("new2", cat="history")), 0.35)

    def test_replay_does_not_peek_at_the_answer(self):
        rows = [("А", "q1", "nature", "choice", 2, "almaty_region", 1)] * 3
        samples, memory = neural.replay(rows)
        names = list(FEATURE_NAMES)
        first, third = samples[0][0], samples[2][0]
        self.assertEqual(first[names.index("уже видел вопрос")], 0.0)       # до первого ответа — ничего
        self.assertEqual(first[names.index("прошлый ответ на вопрос")], 0.0)
        self.assertEqual(third[names.index("прошлый ответ на вопрос")], 1.0)
        self.assertEqual(memory.profile("А").overall.total, 3)

    def test_save_and_load(self):
        model = KnowledgeModel()
        model.observe("А", q(), True)
        copy_ = KnowledgeModel.from_dict(model.to_dict())
        self.assertEqual(copy_.trained_on, 1)
        x = [0.3] * N_FEATURES
        self.assertAlmostEqual(copy_.net.predict(x), model.net.predict(x))

    def test_broken_weights_start_fresh(self):
        for bad in (None, {}, {"version": 99}, {"version": 1, "net": {"w1": []}}, {"version": 1, "net": "x"}):
            self.assertEqual(KnowledgeModel.from_dict(bad).trained_on, 0)

    def test_ready_after_enough_answers(self):
        model = KnowledgeModel()
        for i in range(MIN_TRAINED - 1):
            model.observe("А", q(f"q{i}"), i % 2 == 0)
        self.assertFalse(model.ready)
        model.observe("А", q("last"), True)
        self.assertTrue(model.ready)

    def test_question_choice_prefers_target_chance(self):
        model = KnowledgeModel()
        w = model.weights_for("А", [q()])[0]
        self.assertTrue(0.2 < w <= 1.2)
        # формула веса: максимум ровно при TARGET_CHANCE
        best = 0.2 + math.exp(0)
        self.assertLessEqual(w, best)


class StoreAndServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)
        self.service.login("Тест")

    def tearDown(self):
        self.service.stats.close()

    def play(self, n_games=3):
        for _ in range(n_games):
            g = self.service.start_game("mixed", count=15)
            while not g["finished"]:
                q = g["question"]
                value = q["options"][0] if q["kind"] != "map" else "almaty_region"
                g = self.service.answer(g["game_id"], value)["state"]
            self.service.finish(g["game_id"])

    def test_old_database_gets_new_columns(self):
        path = self.tmp / "old.db"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE answers (id INTEGER PRIMARY KEY, session_id INTEGER, question_id TEXT,"
                    " category TEXT, region_id TEXT, correct INTEGER)")
        con.commit()
        con.close()
        st = StatsStore(path)
        cols = {r[1] for r in st.conn.execute("PRAGMA table_info(answers)")}
        self.assertTrue({"kind", "difficulty"} <= cols)
        st.close()

    def test_hint_learning_then_ready(self):
        g = self.service.start_game("mixed", count=15)
        self.assertEqual(g["question"]["ai"], {"ready": False, "learned": 0, "need": MIN_TRAINED})
        self.service.finish(g["game_id"])
        self.play(3)                                     # 45 ответов > MIN_TRAINED
        g = self.service.start_game("mixed", count=15)
        ai = g["question"]["ai"]
        self.assertTrue(ai["ready"])
        self.assertTrue(0 <= ai["chance"] <= 1)
        res = self.service.answer(g["game_id"], g["question"].get("options", ["almaty_region"])[0])
        self.assertIsNotNone(res["expected"])

    def test_answers_are_saved_for_training(self):
        self.play(1)
        rows = self.service.stats.answer_rows()
        self.assertEqual(len(rows), 15)
        player, qid, cat, kind, diff, region, ok = rows[0]
        self.assertEqual(player, "Тест")
        self.assertIn(kind, ("choice", "photo", "map"))
        self.assertIn(diff, (1, 2, 3))

    def test_statistics_has_knowledge_map_and_weights_are_saved(self):
        self.play(3)
        st = self.service.retrain()                     # синхронно, для теста
        self.assertIn("accuracy", st["metrics"])
        ai = self.service.statistics()["ai"]
        self.assertTrue(ai["ready"])
        self.assertEqual(set(ai["knowledge"]), {r.id for r in self.service.repo.regions})
        self.assertTrue(all(0 <= v <= 1 for v in ai["knowledge"].values()))
        self.assertEqual(len(ai["importance"]), 6)
        saved = self.service.stats.get_setting("neural_model")
        self.assertEqual(KnowledgeModel.from_dict(saved).trained_on, ai["trained_on"])

    def test_new_service_remembers_model(self):
        self.play(3)
        self.service.retrain()
        again = Service(self.service.repo, self.service.stats, self.tmp)
        self.assertTrue(again.brain.ready)
        self.assertEqual(again.brain.memory.profile("Тест").overall.total, 45)

    def test_reset_forgets_player_answers(self):
        self.play(1)
        self.service.reset_stats()
        self.assertEqual(self.service.brain.memory.profile("Тест").overall.total, 0)


class HudDataTests(unittest.TestCase):
    def test_points_split_into_base_and_streak_bonus(self):
        qs = [q(f"q{i}", diff=2) for i in range(4)]
        s = QuizSession(qs, "mixed")
        self.assertEqual(s.next_bonus, 0)
        results = [s.submit("А") for _ in range(3)]
        third = results[2]
        self.assertEqual((third.base_points, third.bonus, third.streak), (15, config.STREAK_BONUS, 3))
        self.assertEqual(third.points, 15 + config.STREAK_BONUS)
        self.assertEqual(s.next_bonus, 2 * config.STREAK_BONUS)

    def test_game_state_for_hud(self):
        tmp = Path(tempfile.mkdtemp())
        service = Service(DataRepository(config.DATA_DIR, tmp).load(), StatsStore(":memory:"), tmp)
        service.login("Тест")
        g = service.start_game("timed", seconds=60)
        self.assertEqual(g["time_limit"], 60)
        self.assertIn("bonus_next", g["players"][0])
        service.stats.close()


class ModelCheckTests(unittest.TestCase):
    def test_question_problems(self):
        self.assertEqual(q().problems(), [])
        bad = Question("x", "magic", 5, " ", ["А", "а"], "В")
        text = " ".join(bad.problems())
        for part in ("категория", "сложность", "пустой текст", "отсутствует", "повторяющиеся"):
            self.assertIn(part, text)
        self.assertEqual(q(kind=KIND_MAP).problems(), [])

    def test_question_helpers(self):
        self.assertEqual(q(diff=3).points, 20)
        self.assertEqual(q(diff=1).stars, "★☆☆")
        self.assertTrue(q("wd_where_Q1").is_extended)
        self.assertEqual(q(kind=KIND_MAP).kind_label, "На карте")

    def test_place_and_region_problems(self):
        good = Place("p", "Место", "almaty_region", "nature", "Озеро", 43.0, 77.0, "Описание", "")
        self.assertEqual(good.problems(), [])
        self.assertEqual(good.coords, "43.00° с. ш., 77.00° в. д.")
        far = Place("p", "Место", "almaty_region", "nature", "Озеро", 10.0, 77.0, "Описание", "")
        self.assertIn("вне Казахстана", far.problems()[0])
        extra = Place("wd_Q1", "Село", "almaty_region", "geography", "Село", 43.0, 77.0, "", "",
                      source="wikidata", group="village", summary="село в районе")
        self.assertEqual(extra.text, "Село в районе.")
        self.assertEqual(extra.group_label, "Село")
        region = Region("r", "Тестовая область", "oblast", "Центр", 43.0, 77.0, 0, (0, 0, 1, 1), "", "", "")
        self.assertEqual(len(region.problems()), 2)
        self.assertEqual(region.short_name, "Тестовая обл.")

    def test_every_generated_question_is_valid(self):
        from core.question_generator import QuestionGenerator
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(1))
        everything = (gen.pool("mixed") + gen.map_questions() + gen.extended_pool("mixed")
                      + gen.extended_map_questions())
        self.assertGreater(len(everything), 2500)
        for question in everything:
            self.assertEqual(question.problems(), [], question.id)


if __name__ == "__main__":
    unittest.main()
