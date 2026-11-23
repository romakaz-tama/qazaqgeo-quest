"""Тесты расширенной базы мест: разбор ответов Wikidata/Википедии/Commons, сборка базы,
задания по новым местам, поиск и слои карты. Интернет не нужен — ответы подставлены вручную."""
import json
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, wikidata
from core.data_repository import DataRepository
from core.geo import load_geojson_regions
from core.question_generator import QuestionGenerator
from core.stats_store import StatsStore
from web.service import ApiError, Service

ENTITY = "http://www.wikidata.org/entity/"


def row(qid, cls, lon, lat, name, **extra):
    r = {"item": {"value": ENTITY + qid}, "c": {"value": ENTITY + cls},
         "co": {"value": f"Point({lon} {lat})"}, "l": {"value": name}}
    r.update({k: {"value": str(v)} for k, v in extra.items()})
    return r


RAW = {
    "sparql": {
        "main": {"results": {"bindings": [
            # озеро со статьёй, фото и площадью (в Wikidata площадь в м²)
            row("Q1", "Q23397", 79.1, 43.0, "Тестколь (озеро, Казахстан)", a="Тестколь", kk="Тесткөл",
                im="http://commons.wikimedia.org/wiki/Special:FilePath/Test%20lake.jpg", area=12_000_000),
            # гора без статьи и без фото — пропускается
            row("Q2", "Q8502", 77.0, 43.1, "Безымянная"),
            # точка в Китае — вне границ
            row("Q3", "Q23397", 100.0, 40.0, "Далёкое"),
            # Чарынский каньон уже есть в основной базе — дубликат
            row("Q4", "Q150784", 79.08, 43.35, "Чарынский каньон", a="Чарынский каньон"),
            # город с населением
            row("Q5", "Q515", 69.6, 42.3, "Тестоград", pop=12345),
            # неизвестный класс — пропускается
            row("Q6", "Q999999", 70.0, 45.0, "Нечто", a="Нечто"),
        ]}},
        "villages": {"results": {"bindings": [
            row("Q7", "Q130212458", 76.9, 52.3, "Тестовка", kk="Тест ауылы"),
            # то же место, что и Q5, но как село: город важнее
            row("Q5", "Q130212458", 69.6, 42.3, "Тестоград"),
        ]}},
    },
    "extracts": {"Тестколь": "Тестко́ль (каз. Тесткөл) — озеро   в горах.  Второе предложение."},
    "imageinfo": {"Test_lake.jpg": {"author": "Автор", "license": "CC BY-SA 4.0", "width": 1024}},
}


class ParseTests(unittest.TestCase):
    def test_extracts_follow_redirects_and_normalization(self):
        data = {"query": {"normalized": [{"from": "тест", "to": "Тест"}],
                          "redirects": [{"from": "Тест", "to": "Тест (озеро)"}],
                          "pages": {"1": {"title": "Тест (озеро)", "extract": "Текст."},
                                    "2": {"title": "Пусто", "missing": ""}}}}
        out = wikidata.parse_extracts(data)
        self.assertEqual(out["Тест (озеро)"], "Текст.")
        self.assertEqual(out["тест"], "Текст.")          # исходное название из запроса
        self.assertNotIn("Пусто", out)

    def test_imageinfo_strips_html(self):
        data = {"query": {"normalized": [{"from": "File:A_b.jpg", "to": "File:A b.jpg"}],
                          "pages": {"-1": {"title": "File:A b.jpg", "imageinfo": [{"width": 800, "extmetadata": {
                              "Artist": {"value": '<a href="x">Иван   Петров</a>'},
                              "LicenseShortName": {"value": "CC BY 3.0"}}}]}}}}
        self.assertEqual(wikidata.parse_imageinfo(data),
                         {"A_b.jpg": {"author": "Иван Петров", "license": "CC BY 3.0", "width": 800}})

    def test_clean_extract(self):
        text = wikidata.clean_extract("Тестко́ль (каз. Тесткөл) — озеро   в горах.")
        self.assertEqual(text, "Тестколь — озеро в горах.")
        long = wikidata.clean_extract("Раз. " * 300, limit=50)
        self.assertLessEqual(len(long), 50)
        self.assertTrue(long.endswith("."))

    def test_commons_file_name(self):
        self.assertEqual(wikidata.commons_file(
            "http://commons.wikimedia.org/wiki/Special:FilePath/Test%20lake.jpg"), "Test_lake.jpg")

    def test_queries_and_urls(self):
        self.assertIn("wd:Q23397", wikidata.sparql_main())
        self.assertNotIn("wd:Q130212458", wikidata.sparql_main())   # сёла — отдельным запросом
        self.assertIn("wd:Q130212458", wikidata.sparql_villages())
        self.assertIn("exintro=1", wikidata.extracts_url(["А"]))
        self.assertEqual(len(wikidata.batches(list("абвгдеёжз") * 2, 4)), 3)   # повторы убраны


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        repo = DataRepository().load()
        shapes = load_geojson_regions(config.GEOJSON_FILE, {r.id: r.id for r in repo.regions})
        cls.data = wikidata.build_dataset(RAW, repo.regions, shapes, repo.places)
        cls.by_qid = {p["qid"]: p for p in cls.data["places"]}

    def test_counts(self):
        s = self.data["stats"]
        self.assertEqual(set(self.by_qid), {"Q1", "Q5", "Q7"})
        self.assertEqual((s["outside"], s["duplicates"], s["no_details"]), (1, 1, 1))

    def test_lake_details(self):
        lake = self.by_qid["Q1"]
        self.assertEqual(lake["name"], "Тестколь")                  # уточнение в скобках убрано
        self.assertEqual(lake["name_kk"], "Тесткөл")
        self.assertEqual(lake["region_id"], "almaty_region")         # по нашим границам
        self.assertEqual((lake["category"], lake["kind"], lake["group"]), ("nature", "Озеро", "notable"))
        self.assertEqual(lake["facts"], {"area_km2": 12.0})            # м² → км²
        self.assertEqual(lake["description"], "Тестколь — озеро в горах. Второе предложение.")
        self.assertEqual(self.data["photos"]["wd_Q1"]["license"], "CC BY-SA 4.0")

    def test_town_wins_over_village(self):
        self.assertEqual(self.by_qid["Q5"]["group"], "town")
        self.assertEqual(self.by_qid["Q5"]["facts"], {"population": 12345})
        self.assertEqual(self.by_qid["Q7"]["group"], "village")

    def test_import_tool_unpacks_browser_format(self):
        sys.path.insert(0, str(config.BUNDLE_DIR / "tools"))
        import import_wikidata
        packed = {"main": {"vars": ["item", "c", "co", "l", "pop"],
                           "rows": [["Q5", "Q515", "Point(69.6 42.3)", "Тестоград", None]]}}
        b = import_wikidata.unpack(packed)["main"]["results"]["bindings"][0]
        self.assertEqual(b["item"]["value"], ENTITY + "Q5")
        self.assertNotIn("pop", b)


class ExtendedRepoTests(unittest.TestCase):
    """Настоящий файл data/wikidata_places.json, который идёт с программой."""

    @classmethod
    def setUpClass(cls):
        cls.repo = DataRepository().load()
        cls.gen = QuestionGenerator(cls.repo, rng=random.Random(1))

    def test_file_is_loaded_and_valid(self):
        self.assertGreater(len(self.repo.extra), 5000)
        self.assertGreater(len(self.repo.extended(("notable",))), 1000)
        self.assertEqual(self.repo.validate(), [])
        ids = [p.id for p in self.repo.all_places]
        self.assertEqual(len(ids), len(set(ids)))
        for p in self.repo.extra[:300]:
            self.assertIsNotNone(self.repo.region(p.region_id))

    def test_meta_has_licenses(self):
        sources = json.dumps(self.repo.extra_meta.get("sources", {}), ensure_ascii=False)
        self.assertIn("CC0", sources)
        self.assertIn("CC BY-SA", sources)

    def test_search_scope(self):
        main = self.repo.search("озеро")
        everything = self.repo.search("озеро", scope="all")
        self.assertTrue(all(p.is_main for p in main))
        self.assertGreater(len(everything), len(main))
        self.assertTrue(everything[0].is_main)            # сначала основная база

    def test_extended_questions_are_correct(self):
        pool = self.gen.extended_pool("mixed")
        self.assertGreater(len(pool), 1000)
        for q in random.Random(2).sample(pool, 300):
            self.assertIn(q.answer, q.options, q.id)
            self.assertEqual(len(q.options), len(set(q.options)), q.id)
            self.assertGreaterEqual(len(q.options), 2, q.id)

    def test_wide_objects_not_asked_by_region(self):
        for q in self.gen.extended_where_questions():
            place = self.repo.place(q.object_id)
            self.assertNotIn(place.kind, self.gen.WIDE_KINDS)

    def test_kind_question_does_not_contain_answer(self):
        for q in self.gen.kind_questions():
            self.assertNotIn(q.answer.casefold()[:5], self.repo.place(q.object_id).name.casefold())

    def test_compare_answer_is_maximum(self):
        for q in self.gen.compare_questions():
            self.assertEqual(len(q.options), 4)

    def test_extended_game_mixes_both_bases(self):
        qs = self.gen.build("mixed", 30, extended=True)
        self.assertEqual(len(qs), 30)
        new = sum(q.id.startswith("wd_") for q in qs)
        self.assertTrue(0 < new < 30, new)
        plain = self.gen.build("mixed", 30)
        self.assertFalse(any(q.id.startswith("wd_") for q in plain))


class ExtendedServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)

    def tearDown(self):
        self.service.stats.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_bootstrap_counts(self):
        c = self.service.bootstrap()["counts"]
        self.assertEqual(c["all"], c["places"] + sum(c["extra_by_group"].values()))

    def test_map_layers(self):
        villages = self.service.map_layer("villages")
        self.assertGreater(len(villages), 5000)
        pid, x, y, cat, name, region = villages[0]
        self.assertTrue(0 <= x <= 1000 and 0 <= y <= 620)
        history = self.service.map_layer("extra", "history")
        self.assertTrue(history and all(r[3] == "history" for r in history))
        with self.assertRaises(ApiError):
            self.service.map_layer("planets")
        with self.assertRaises(ApiError):
            self.service.map_layer("extra", "magic")

    def test_search_limit_and_scope(self):
        res = self.service.search("", scope="all")
        self.assertEqual(len(res["items"]), self.service.SEARCH_LIMIT)
        self.assertGreater(res["total"], 9000)
        with self.assertRaises(ApiError):
            self.service.search("", scope="space")

    def test_extended_place_card(self):
        pid = self.service.repo.extended(("notable",))[0].id
        card = self.service.place_dict(pid)
        self.assertEqual(card["source"], "wikidata")
        self.assertTrue(card["wikidata_url"].startswith("https://www.wikidata.org/wiki/Q"))

    def test_region_card_counts_extra_places(self):
        r = self.service.region_dict("kostanay")
        self.assertGreater(r["extra_total"], 100)
        self.assertTrue(r["extra_kinds"])

    def test_extended_game(self):
        self.service.login("Тест")
        g = self.service.start_game("mixed", count=15, extended=True)
        self.assertEqual(g["total"], 15)
