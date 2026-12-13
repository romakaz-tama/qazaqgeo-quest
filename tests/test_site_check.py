"""Ошибки, найденные при полной проверке облачного сайта 13.12.2026 (см. docs/CHANGELOG.md, 1.8.1).

Каждый тест — одна найденная ошибка, чтобы она не вернулась."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import i18n  # noqa: E402
from core.data_repository import NOT_A_VIEW, DataRepository  # noqa: E402
from core.models import Question  # noqa: E402
from core.question_generator import MODE_MIXED, QuestionGenerator, kind_tags  # noqa: E402
from core.wikidata import drop_cut_sentence  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class CutSentenceTests(unittest.TestCase):
    """Описания из Википедии обрывались на сокращении: «…Яна Мечеть (каз.»."""

    def test_cut_tail_is_removed(self):
        self.assertEqual(drop_cut_sentence("Мечеть построена в 1890 году. Находится в г."),
                         "Мечеть построена в 1890 году.")
        self.assertEqual(drop_cut_sentence("Собор в честь иконы «Казанская» (каз."), "Собор в честь иконы «Казанская».")

    def test_normal_text_is_kept(self):
        for text in ("Открыт 16 октября 1940 г.", "Длина — 48 км, ширина — 5—6 м.",
                     "Стадион им. Х. М. Мунайтпасова. Вмещает 8000 зрителей.", ""):
            self.assertEqual(drop_cut_sentence(text), text)

    def test_initials_are_not_sentence_ends(self):
        self.assertEqual(drop_cut_sentence("Стадион им. Х. М. Мунайтпасова (каз. Қажымұқан ат."),
                         "Стадион им. Х. М. Мунайтпасова.")

    def test_loaded_places_have_no_cut_descriptions(self):
        repo = DataRepository().load()
        if not repo.extra:
            self.skipTest("нет расширенной базы")
        bad = [p.name for p in repo.extra if p.description.rstrip().endswith(("(каз.", "(рус.", " ул.", "(быв."))]
        self.assertEqual(bad, [])


class AmbiguousKindTests(unittest.TestCase):
    def test_enterprise_is_not_next_to_mine(self):
        """«Что такое шахта X?» — варианты «Рудник» и «Предприятие» оба были бы верными."""
        self.assertTrue(kind_tags("Рудник") & kind_tags("Предприятие"))
        self.assertTrue(kind_tags("ГЭС") & kind_tags("Предприятие"))
        self.assertTrue(kind_tags("Мавзолей") & kind_tags("Памятник архитектуры"))
        self.assertTrue(kind_tags("Мавзолей") & kind_tags("Место паломничества"))

    def test_kind_questions_have_one_right_option(self):
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(3))
        for q in gen.kind_questions():
            for o in q.options:
                if o != q.answer:
                    self.assertFalse(kind_tags(o) & kind_tags(q.answer), (q.text, q.options))


class OneObjectPerGameTests(unittest.TestCase):
    def test_same_place_not_twice_in_a_game(self):
        """В игре «по фото» одно и то же фото Темиртау выпало дважды."""
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(1))
        pool = [Question(id=f"q{i}", category="nature", difficulty=1, text=f"Вопрос {i}", options=["а", "б"],
                         answer="а", explanation="", region_id="astana", object_id=f"o{i % 10}") for i in range(40)]
        for _ in range(30):
            objects = [q.object_id for q in gen.pick(pool, 10)]
            self.assertEqual(len(objects), len(set(objects)))

    def test_small_pool_still_gives_enough_questions(self):
        gen = QuestionGenerator(DataRepository().load(), random.Random(1))
        pool = [Question(id=f"q{i}", category="nature", difficulty=1, text="?", options=["а", "б"], answer="а",
                         explanation="", region_id="astana", object_id="same") for i in range(15)]
        self.assertEqual(len(gen.pick(pool, 15)), 15)

    def test_real_game_has_distinct_places(self):
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(2))
        for _ in range(10):
            qs = gen.build(MODE_MIXED, 15)
            objects = [q.object_id for q in qs if q.object_id]
            self.assertEqual(len(objects), len(set(objects)))


class SpacePhotoTests(unittest.TestCase):
    def test_satellite_images_are_not_quiz_photos(self):
        """Снимок Аральского моря из космоса попадал в задание «В каком регионе сделана фотография?»."""
        self.assertTrue(NOT_A_VIEW.search("AralSea_ComparisonApr2005-06.jpg Jesse Allen, NASA Earth Observatory"))
        self.assertTrue(NOT_A_VIEW.search("Zaysan.jpg NASA"))
        # а фото, снятые фотографом NASA на земле, — подходят
        self.assertIsNone(NOT_A_VIEW.search("Baikonur_Cosmodrome_Soyuz_launch_pad.jpg Bill Ingalls (NASA)"))


class KazakhTranslationTests(unittest.TestCase):
    def test_neural_feature_names_in_tuples_are_translated(self):
        """«Нейросеть»: названия признаков приходили парами (кортежами) и оставались по-русски."""
        out = i18n.translate({"importance": [("вид: карта", 0.12)]}, "kk")
        self.assertNotEqual(out["importance"][0][0], "вид: карта")
        self.assertEqual(out["importance"][0][1], 0.12)

    def test_auto_question_texts_are_translated(self):
        cases = {
            "Что изображено на фотографии?": "Фотосуретте не бейнеленген?",
            "Центром какой области является город Тараз?": "Тараз қаласы қай облыстың орталығы?",
            "Остановка 2 из 5. Найдите на карте: Астана": "5 аялдаманың 2-сі. Картадан табыңыз: Астана",
        }
        for ru, kk in cases.items():
            self.assertEqual(i18n.tr(ru, "kk"), kk)
        self.assertEqual(i18n.tr("Что изображено на фотографии?", "ru"), "Что изображено на фотографии?")

    def test_every_generated_question_text_is_translated(self):
        repo = DataRepository().load()
        gen = QuestionGenerator(repo, random.Random(1))
        texts = [q.text for q in gen.region_center_questions() + gen.place_region_questions()
                 + gen.description_questions() + gen.kazakh_name_questions() + gen.map_questions()
                 + gen.extended_where_questions()[:200] + gen.kind_questions()[:200] + gen.compare_questions()
                 + gen.district_questions()]
        untranslated = [x for x in texts if i18n.tr(x, "kk") == x]
        self.assertEqual(untranslated[:5], [])


class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
        cls.dict = (ROOT / "web" / "static" / "i18n.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "static" / "style.css").read_text(encoding="utf-8")

    def test_russian_plurals(self):
        """«104 главных достопримечательностей и 192 вопросов» → «104 главные … и 192 вопроса»."""
        self.assertIn("function plural(", self.dict)
        self.assertIn("{questions:вопрос|вопроса|вопросов}", self.dict)

    def test_name_inputs_match_server_limit(self):
        """Сервер принимает имя до 20 знаков — поле не должно позволять ввести больше."""
        self.assertNotIn('maxlength="40"', self.app)

    def test_back_button_after_results(self):
        """«Назад» после итогов снова завершал законченную игру и показывал ошибку."""
        self.assertIn("state.game = null", self.app)

    def test_wide_tables_scroll_on_phone(self):
        self.assertGreaterEqual(self.app.count("table-wrap"), 6)
        self.assertIn("overflow-x: auto", self.css.split(".tabs {", 1)[1].split("}", 1)[0])

    def test_server_uses_kazakhstan_time(self):
        """На Render время было по Гринвичу: история игр на 5 часов «отставала»."""
        self.assertIn('TZ="<+05>-5"', (ROOT / "Dockerfile").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
