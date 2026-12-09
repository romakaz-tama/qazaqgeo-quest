"""Тесты казахского языка интерфейса: словарь в браузере (i18n.js) и перевод подписей Python (core/i18n.py)."""
import json
import re
import sys
import tempfile
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config, i18n
from core.data_repository import DataRepository
from core.stats_store import StatsStore
from web.server import STATIC_DIR, serve_in_background
from web.service import Service

PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load_dict() -> dict:
    """Читает словарь DICT из i18n.js: между метками DICT-START и DICT-END лежит JSON."""
    src = (STATIC_DIR / "i18n.js").read_text(encoding="utf-8")
    block = src.split("/* DICT-START */", 1)[1].split("/* DICT-END */", 1)[0]
    block = block.strip().removeprefix("const DICT =").strip().removesuffix(";")
    return json.loads(block)


class DictionaryTests(unittest.TestCase):
    """Словарь браузера: у каждой надписи есть оба перевода, и app.js не ссылается на несуществующие ключи."""

    @classmethod
    def setUpClass(cls):
        cls.dict = load_dict()
        cls.app = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        cls.html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    def test_every_key_has_russian_and_kazakh(self):
        self.assertGreater(len(self.dict), 200)
        for key, pair in self.dict.items():
            with self.subTest(key=key):
                self.assertEqual(len(pair), 2, "нужно [по-русски, по-казахски]")
                self.assertTrue(pair[0].strip() and pair[1].strip(), "пустой перевод")

    def test_placeholders_match(self):
        """{n}, {name}… должны быть в обоих переводах, иначе число пропадёт на одном из языков."""
        for key, (ru, kk) in self.dict.items():
            with self.subTest(key=key):
                self.assertEqual(set(PLACEHOLDER.findall(ru)), set(PLACEHOLDER.findall(kk)))

    def test_kazakh_text_is_really_translated(self):
        """Хотя бы большая часть надписей отличается от русских (защита от копирования без перевода)."""
        same = [k for k, (ru, kk) in self.dict.items() if ru == kk]
        self.assertLess(len(same), len(self.dict) * 0.1, same)

    def test_app_uses_only_known_keys(self):
        used = set(re.findall(r'(?<![\w.$])t\("([\w.]+)"', self.app))
        self.assertGreater(len(used), 150)
        for key in re.findall(r'"(tile\.\w+)"', self.app):            # плитки меню: название + пояснение
            used |= {key, key + ".text"}
        used |= set(re.findall(r'"(help\.\w+)"', self.app))
        used |= set(re.findall(r'data-i18n(?:-title|-aria)?="([\w.]+)"', self.html))
        self.assertEqual(sorted(used - set(self.dict)), [], "ключей нет в словаре i18n.js")

    def test_no_russian_text_left_in_app_js(self):
        """Русские надписи — только в словаре; в app.js остаются лишь комментарии и «Сәлем»."""
        for n, line in enumerate(self.app.splitlines(), 1):
            code = re.sub(r"/\*.*?\*/", "", line.split("//", 1)[0]).replace("Сәлем", "")
            if re.search(r"[А-Яа-яЁё]", code) and not code.lstrip().startswith(("*", "/*")):
                self.assertNotRegex(code, r"[А-Яа-яЁё]{2,}", f"app.js:{n}: {line.strip()}")

    def test_photo_fallback_text_has_no_quotes(self):
        """Текст «нет интернета» вставляется в атрибут onerror: кавычки сломали бы его."""
        for text in self.dict["photo.offline"]:
            self.assertNotRegex(text, r"[\"'`]")

    def test_script_loaded_before_app_and_cached(self):
        self.assertLess(self.html.index("/i18n.js"), self.html.index("/app.js"))
        sw = (STATIC_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn('"/i18n.js"', sw, "без i18n.js установленное приложение не откроется без сети")


class PythonLabelsTests(unittest.TestCase):
    """Подписи, которые присылает Python."""

    def test_all_program_labels_translated(self):
        self.assertEqual(i18n.missing_translations(), [])

    def test_answers_and_names_are_not_translated(self):
        """Варианты ответа и имена не меняются: иначе Python не узнал бы ответ игрока."""
        data = {"options": ["Природа", "История"], "answer": "Природа", "name": "Озеро",
                "category_label": "Природа", "error": "Регион не найден", "kinds": [["Озеро", 3]]}
        out = i18n.translate(data, "kk")
        self.assertEqual(out["options"], ["Природа", "История"])
        self.assertEqual((out["answer"], out["name"]), ("Природа", "Озеро"))
        self.assertEqual(out["category_label"], "Табиғат")
        self.assertEqual(out["error"], "Өңір табылмады")
        self.assertEqual(out["kinds"], [["Көл", 3]])

    def test_russian_and_unknown_language_unchanged(self):
        data = {"category_label": "Природа"}
        self.assertEqual(i18n.translate(data, "ru"), data)
        self.assertEqual(i18n.pick("en"), "ru")
        self.assertEqual(i18n.pick("kk"), "kk")

    def test_message_with_variable_part(self):
        self.assertEqual(i18n.tr("Допустимые значения: 5, 10", "kk"), "Рұқсат етілген мәндер: 5, 10")


class ServerLanguageTests(unittest.TestCase):
    """Сервер переводит ответ по заголовку X-Lang, а игра на казахском проверяется так же, как на русском."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.service = Service(DataRepository(config.DATA_DIR, self.tmp).load(), StatsStore(":memory:"), self.tmp)
        self.httpd, self.base = serve_in_background(self.service)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, path, body=None, lang="kk"):
        headers = {"X-Player": urllib.parse.quote("Әлия"), "X-Lang": lang}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_bootstrap_in_kazakh_and_russian(self):
        self.call("/api/login", {"name": "Әлия"})
        _, kk = self.call("/api/bootstrap")
        _, ru = self.call("/api/bootstrap", lang="ru")
        self.assertEqual(kk["categories"]["nature"], "Табиғат")
        self.assertEqual(ru["categories"]["nature"], "Природа")
        self.assertEqual(kk["modes"]["duel"], "Жекпе-жек")
        self.assertEqual(kk["player"], "Әлия")

    def test_error_message_in_kazakh(self):
        status, data = self.call("/api/region?id=nowhere")
        self.assertEqual((status, data["error"]), (404, "Өңір табылмады"))

    def test_game_in_kazakh_checks_answers(self):
        """Вся игра на казахском: варианты приходят без изменений, и верный ответ засчитывается."""
        self.call("/api/login", {"name": "Әлия"})
        status, game = self.call("/api/game/start", {"mode": "mixed", "count": 15})
        self.assertEqual(status, 200, game)
        self.assertIn(game["mode_name"], i18n.KK.values())
        q = game["question"]
        right = self.service.games[game["game_id"]]["session"].current_question.answer
        if q["kind"] != "map":
            self.assertIn(right, q["options"])
        status, res = self.call("/api/game/answer", {"game_id": game["game_id"], "answer": right})
        self.assertEqual(status, 200, res)
        self.assertTrue(res["correct"])


if __name__ == "__main__":
    unittest.main()
