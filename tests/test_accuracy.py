"""Точность заданий: у каждого вопроса ровно один верный вариант, а ответ не спорит с данными.

Эти тесты появились после проверки данных в версии 1.8 (см. docs/CHANGELOG.md)."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.data_repository import DataRepository
from core.models import KIND_MAP
from core.question_generator import MODE_MIXED, QuestionGenerator, kind_tags


class AccuracyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()
        cls.gen = QuestionGenerator(cls.repo, random.Random(5))

    def test_border_objects_never_offer_a_second_correct_region(self):
        """Балхаш лежит в нескольких областях: среди «неверных» вариантов их быть не должно."""
        balkhash = self.repo.place("balkhash")
        self.assertIn("zhetisu", balkhash.also_in)
        names = {self.repo.region(r).name for r in balkhash.region_ids}
        for _ in range(20):                          # варианты случайные — проверяем много раз
            for q in self.gen.place_region_questions():
                if q.object_id == "balkhash":
                    self.assertEqual(set(q.options) & names, {q.answer})

    def test_border_objects_accept_any_of_their_regions_on_the_map(self):
        q = next(q for q in self.gen.map_questions() if q.object_id == "alakol")
        self.assertTrue(q.is_correct("zhetisu"))
        self.assertTrue(q.is_correct("abai"))
        self.assertFalse(q.is_correct("kostanay"))

    def test_kind_question_has_one_fitting_kind(self):
        """«Что такое X?»: нельзя предлагать «Месторождение» вместе с «Нефтяным месторождением»."""
        self.assertEqual(kind_tags("Нефтяное месторождение"), kind_tags("Месторождение"))
        for q in self.gen.kind_questions():
            others = [o for o in q.options if o != q.answer]
            self.assertFalse(any(kind_tags(o) & kind_tags(q.answer) for o in others), q.options)

    def test_hint_options_are_of_the_same_kind(self):
        """Задание по описанию «мавзолей…» — все варианты тоже мавзолеи."""
        q = next(q for q in self.gen.description_questions() if q.object_id == "aisha_bibi")
        kinds = [kind_tags(next(p for p in self.repo.places if p.name == o).kind) for o in q.options]
        self.assertTrue(all("tomb" in k for k in kinds), q.options)

    def test_space_photos_and_maps_are_not_used_in_photo_questions(self):
        self.assertIsNone(self.repo.quiz_photo("barsakelmes"))   # снимок с МКС
        self.repo.photo_for = lambda pid: Path(f"{pid}.jpg")     # будто все фото уже скачаны
        try:
            ids = {q.object_id for q in self.gen.extended_photo_questions()}
            files = [self.repo.extra_photos[i].file for i in ids]
            self.assertFalse([f for f in files if "Sentinel" in f or "_map" in f])
            self.assertEqual(len(files), len(set(files)), "один файл — одно место")
        finally:
            del self.repo.photo_for

    def test_wikidata_fixes_are_applied(self):
        by_qid = {p.qid: p for p in self.repo.extra}
        self.assertEqual(by_qid["Q2224859"].region_id, "akmola")      # Целиноградский район
        self.assertNotIn("Q48807767", by_qid)                          # курганы с координатами Алматы
        self.assertFalse(by_qid["Q2039551"].quiz)                      # озеро на границе областей
        ids = {q.object_id for q in self.gen.extended_pool(MODE_MIXED)}
        self.assertNotIn(by_qid["Q2039551"].id, ids)

    def test_region_names_found_in_text(self):
        self.assertEqual(self.repo.regions_named_in("озеро в Узункольском районе Костанайской области"),
                         {"kostanay"})
        self.assertEqual(self.repo.regions_named_in("село в области Абай"), {"abai"})
        self.assertEqual(self.repo.regions_named_in("Музей Абая в Семее"), set())

    def test_explanation_does_not_contradict_the_answer(self):
        for q in self.gen.extended_where_questions():
            region = self.repo.region(q.region_id).name
            text = q.explanation.split(f"— {region}.", 1)[1]        # описание после ответа
            named = self.repo.regions_named_in(text)
            self.assertTrue(not named or named == {q.region_id}, q.explanation)

    def test_every_choice_question_has_exactly_one_answer(self):
        pool = self.gen.pool(MODE_MIXED, extended=True)
        for q in pool:
            if q.kind == KIND_MAP:
                continue
            self.assertIn(q.answer, q.options, q.id)
            self.assertEqual(len(set(q.options)), len(q.options), q.id)
            self.assertFalse(set(q.also_correct) & (set(q.options) - {q.answer}), q.id)


if __name__ == "__main__":
    unittest.main()
