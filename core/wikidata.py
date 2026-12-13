"""Расширенная база мест Казахстана из открытых источников.

Источники:
  * Wikidata (лицензия CC0) — список объектов, координаты, названия на русском и казахском,
    высота гор, площадь озёр, длина рек, население городов, фото;
  * Русская Википедия (CC BY-SA 4.0) — первые предложения статьи как описание;
  * Wikimedia Commons — автор и лицензия каждой фотографии.

Модуль разделён на две части:
  1) «сырые» запросы (URL и SPARQL) — fetch_raw() скачивает ответы как есть;
  2) build_dataset() превращает сырые ответы в данные программы. Эта часть ничего
     не скачивает, поэтому её можно проверить тестами без интернета.

Регион каждого объекта определяется не по Wikidata, а по нашим границам
(алгоритм «точка в многоугольнике»), — так база согласована с картой.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from typing import Callable, Iterable, Optional

from . import config
from .geo import point_in_polygon

SPARQL_URL = "https://query.wikidata.org/sparql"
RUWIKI_API = "https://ru.wikipedia.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
EXTRACT_BATCH = 20          # ограничение API Википедии на число выдержек за запрос
IMAGEINFO_BATCH = 50

# Класс Wikidata (P31) → (тема, вид объекта, группа).
# Группы: notable — достопримечательности и природные объекты (полная карточка и задания),
#         town — города и посёлки, district — районы, village — сёла (только справочник).
CLASSES = {
    # природа
    "Q23397": ("nature", "Озеро", "notable"), "Q188025": ("nature", "Минеральное озеро", "notable"),
    "Q47486890": ("nature", "Бывшее озеро", "notable"), "Q4022": ("nature", "Река", "notable"),
    "Q4366834": ("nature", "Река", "notable"), "Q8502": ("nature", "Гора", "notable"),
    "Q207326": ("nature", "Вершина", "notable"), "Q54050": ("nature", "Холм", "notable"),
    "Q46831": ("nature", "Горный хребет", "notable"), "Q75520": ("nature", "Плато", "notable"),
    "Q160091": ("nature", "Равнина", "notable"), "Q8514": ("nature", "Пустыня", "notable"),
    "Q34379419": ("nature", "Песчаный массив", "notable"), "Q35666": ("nature", "Ледник", "notable"),
    "Q150784": ("nature", "Каньон", "notable"), "Q2042028": ("nature", "Ущелье", "notable"),
    "Q34038": ("nature", "Водопад", "notable"), "Q35509": ("nature", "Пещера", "notable"),
    "Q133056": ("nature", "Перевал", "notable"), "Q124714": ("nature", "Родник", "notable"),
    "Q1365924": ("nature", "Минеральный источник", "notable"), "Q23442": ("nature", "Остров", "notable"),
    "Q34763": ("nature", "Полуостров", "notable"), "Q39594": ("nature", "Залив", "notable"),
    "Q46169": ("nature", "Национальный парк", "notable"), "Q179049": ("nature", "Заповедник", "notable"),
    "Q7212557": ("nature", "Заказник", "notable"), "Q23790": ("nature", "Памятник природы", "notable"),
    "Q112128334": ("nature", "Особо охраняемая природная территория", "notable"),
    "Q112537478": ("nature", "Особо охраняемая природная территория", "notable"),
    "Q473972": ("nature", "Природоохранная зона", "notable"), "Q166735": ("nature", "Ленточный бор", "notable"),
    "Q167346": ("nature", "Ботанический сад", "notable"),
    # история
    "Q839954": ("history", "Археологический памятник", "notable"), "Q744099": ("history", "Городище", "notable"),
    "Q162875": ("history", "Мавзолей", "notable"), "Q5737": ("history", "Курган", "notable"),
    "Q34023": ("history", "Курган", "notable"), "Q42195": ("history", "Петроглифы", "notable"),
    "Q109607": ("history", "Руины", "notable"), "Q57831": ("history", "Крепость", "notable"),
    "Q1785071": ("history", "Форт", "notable"), "Q200141": ("history", "Некрополь", "notable"),
    "Q1081138": ("history", "Памятник истории", "notable"), "Q35112127": ("history", "Историческое здание", "notable"),
    "Q2319498": ("history", "Памятник архитектуры", "notable"),
    # культура
    "Q33506": ("culture", "Музей", "notable"), "Q24354": ("culture", "Театр", "notable"),
    "Q32815": ("culture", "Мечеть", "notable"), "Q2031836": ("culture", "Православный храм", "notable"),
    "Q16970": ("culture", "Храм", "notable"), "Q2977": ("culture", "Собор", "notable"),
    "Q56242225": ("culture", "Собор", "notable"), "Q44613": ("culture", "Монастырь", "notable"),
    "Q4989906": ("culture", "Памятник", "notable"), "Q1060829": ("culture", "Концертный зал", "notable"),
    "Q483110": ("culture", "Стадион", "notable"), "Q22698": ("culture", "Парк", "notable"),
    "Q174782": ("culture", "Площадь", "notable"), "Q15135589": ("culture", "Место паломничества", "notable"),
    "Q12518": ("culture", "Башня", "notable"),
    # экономика
    "Q1248784": ("economy", "Аэропорт", "notable"), "Q15104915": ("economy", "Месторождение", "notable"),
    "Q211748": ("economy", "Нефтяное месторождение", "notable"), "Q820477": ("economy", "Рудник", "notable"),
    "Q131681": ("economy", "Водохранилище", "notable"), "Q12284": ("economy", "Канал", "notable"),
    "Q12323": ("economy", "Плотина", "notable"), "Q159719": ("economy", "Электростанция", "notable"),
    "Q1601458": ("economy", "Теплоэлектроцентраль", "notable"), "Q6558431": ("economy", "Угольная электростанция", "notable"),
    "Q15911738": ("economy", "ГЭС", "notable"), "Q6881511": ("economy", "Предприятие", "notable"),
    # космос и наука
    "Q62832": ("space", "Обсерватория", "notable"), "Q194188": ("space", "Космодром", "notable"),
    "Q1353183": ("space", "Стартовый комплекс", "notable"), "Q31855": ("space", "Научно-исследовательский институт", "notable"),
    # населённые пункты и районы
    "Q515": ("geography", "Город", "town"), "Q1549591": ("geography", "Город", "town"),
    "Q129725870": ("geography", "Город", "town"), "Q130108094": ("geography", "Город", "town"),
    "Q7930989": ("geography", "Город", "town"), "Q2989457": ("geography", "Посёлок", "town"),
    "Q2643128": ("geography", "Район", "district"),
    "Q130212458": ("geography", "Село", "village"), "Q486972": ("geography", "Населённый пункт", "village"),
    "Q771444": ("geography", "Аул", "village"), "Q10354598": ("geography", "Село", "village"),
}
GROUP_ORDER = ("notable", "town", "district", "village")   # если у объекта несколько классов


def _values(groups: Iterable[str]) -> str:
    return " ".join(f"wd:{q}" for q, (_, _, g) in sorted(CLASSES.items()) if g in groups)


def sparql_main() -> str:
    """Достопримечательности, природа, города и районы с подробностями."""
    return f"""SELECT ?item (SAMPLE(?cls) AS ?c) (SAMPLE(?coord) AS ?co) (SAMPLE(?lab) AS ?l) (SAMPLE(?kkl) AS ?kk)
 (SAMPLE(?d) AS ?desc) (SAMPLE(?img) AS ?im) (SAMPLE(?art) AS ?a) (SAMPLE(?sl) AS ?links)
 (MAX(?elev) AS ?e) (MAX(?ar) AS ?area) (MAX(?ln) AS ?len) (MAX(?pp) AS ?pop) WHERE {{
 VALUES ?cls {{ {_values(("notable", "town", "district"))} }}
 ?item wdt:P31 ?cls; wdt:P17 wd:Q232; wdt:P625 ?coord; rdfs:label ?lab FILTER(lang(?lab)="ru")
 OPTIONAL {{ ?item rdfs:label ?kkl FILTER(lang(?kkl)="kk") }}
 OPTIONAL {{ ?item schema:description ?d FILTER(lang(?d)="ru") }}
 OPTIONAL {{ ?item wdt:P18 ?img }}
 OPTIONAL {{ ?w schema:about ?item; schema:isPartOf <https://ru.wikipedia.org/>; schema:name ?art }}
 OPTIONAL {{ ?item wikibase:sitelinks ?sl }}
 OPTIONAL {{ ?item p:P2044/psn:P2044/wikibase:quantityAmount ?elev }}
 OPTIONAL {{ ?item p:P2046/psn:P2046/wikibase:quantityAmount ?ar }}
 OPTIONAL {{ ?item p:P2043/psn:P2043/wikibase:quantityAmount ?ln }}
 OPTIONAL {{ ?item wdt:P1082 ?pp }}
}} GROUP BY ?item"""


def sparql_villages() -> str:
    """Сёла: только название, координаты и казахское название — для справочника."""
    return f"""SELECT ?item (SAMPLE(?cls) AS ?c) (SAMPLE(?coord) AS ?co) (SAMPLE(?lab) AS ?l) (SAMPLE(?kkl) AS ?kk)
 (MAX(?pp) AS ?pop) WHERE {{
 VALUES ?cls {{ {_values(("village",))} }}
 ?item wdt:P31 ?cls; wdt:P17 wd:Q232; wdt:P625 ?coord; rdfs:label ?lab FILTER(lang(?lab)="ru")
 OPTIONAL {{ ?item rdfs:label ?kkl FILTER(lang(?kkl)="kk") }}
 OPTIONAL {{ ?item wdt:P1082 ?pp }}
}} GROUP BY ?item"""


def sparql_url(query: str) -> str:
    return SPARQL_URL + "?format=json&query=" + urllib.parse.quote(query)


def extracts_url(titles: list[str]) -> str:
    params = {"action": "query", "format": "json", "prop": "extracts", "exintro": "1", "explaintext": "1",
              "exsentences": "3", "exlimit": str(EXTRACT_BATCH), "redirects": "1", "titles": "|".join(titles)}
    return RUWIKI_API + "?" + urllib.parse.urlencode(params)


def imageinfo_url(files: list[str]) -> str:
    params = {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "extmetadata|size",
              "iiextmetadatafilter": "Artist|LicenseShortName", "titles": "|".join("File:" + f for f in files)}
    return COMMONS_API + "?" + urllib.parse.urlencode(params)


def batches(items: list, size: int) -> list[list]:
    items = sorted(set(items))
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---------------- скачивание (нужен интернет) ----------------
def _http_get(url: str, timeout: float = 120) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": config.HTTP_USER_AGENT,
                                               "Accept": "application/sparql-results+json, application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def fetch_raw(fetch: Callable[[str], str] = _http_get, progress: Optional[Callable[[str], None]] = None) -> dict:
    """Скачивает всё, что нужно для build_dataset(). Несколько минут на обычном интернете."""
    say = progress or (lambda text: None)
    raw = {"sparql": {}, "extracts": {}, "imageinfo": {}}
    for name, query in (("main", sparql_main()), ("villages", sparql_villages())):
        say(f"Wikidata: {name}")
        raw["sparql"][name] = json.loads(fetch(sparql_url(query)))
    rows = raw["sparql"]["main"]["results"]["bindings"]
    titles = [r["a"]["value"] for r in rows if "a" in r]
    files = [commons_file(r["im"]["value"]) for r in rows if "im" in r]
    for i, part in enumerate(batches(titles, EXTRACT_BATCH), 1):
        say(f"Википедия: {i}")
        data = json.loads(fetch(extracts_url(part)))
        raw["extracts"].update(parse_extracts(data))
    for i, part in enumerate(batches(files, IMAGEINFO_BATCH), 1):
        say(f"Commons: {i}")
        data = json.loads(fetch(imageinfo_url(part)))
        raw["imageinfo"].update(parse_imageinfo(data))
    return raw


# ---------------- разбор ответов ----------------
def commons_file(url: str) -> str:
    """http://commons.wikimedia.org/wiki/Special:FilePath/A%20b.jpg → A_b.jpg"""
    return urllib.parse.unquote(url.rsplit("/", 1)[-1]).replace(" ", "_")


def parse_extracts(data: dict) -> dict:
    """{название статьи: текст}. Учитываются перенаправления и нормализация названий."""
    q = data.get("query", {})
    alias = {}
    for step in q.get("normalized", []) + q.get("redirects", []):
        alias[step["to"]] = alias.get(step["from"], step["from"])
    out = {}
    for page in q.get("pages", {}).values():
        text = (page.get("extract") or "").strip()
        if text:
            out[page["title"]] = text
            if page["title"] in alias:                  # исходное название → тот же текст
                out[alias[page["title"]]] = text
    return out


def parse_imageinfo(data: dict) -> dict:
    strip = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()
    q = data.get("query", {})
    names = {n["to"]: n["from"] for n in q.get("normalized", [])}
    out = {}
    for page in q.get("pages", {}).values():
        info = (page.get("imageinfo") or [None])[0]
        if not info:
            continue
        meta = info.get("extmetadata", {})
        title = names.get(page["title"], page["title"])
        out[title.replace("File:", "", 1).replace(" ", "_")] = {
            "author": strip(meta.get("Artist", {}).get("value"))[:100],
            "license": strip(meta.get("LicenseShortName", {}).get("value"))[:40],
            "width": int(info.get("width") or 0),
        }
    return out


_POINT = re.compile(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)")


def _num(row, key) -> Optional[float]:
    try:
        return float(row[key]["value"])
    except (KeyError, ValueError):
        return None


def clean_extract(text: str, limit: int = 600) -> str:
    """Первые предложения статьи без ударений, скобок с произношением и лишних пробелов."""
    text = text.replace("́", "")
    text = re.sub(r"\s*\((?:[^()]*?(?:каз\.|англ\.|лат\.)[^()]*?)\)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        text = cut[:cut.rfind(". ") + 1] if ". " in cut else cut.rstrip() + "…"
    return drop_cut_sentence(text)


# Википедия отдаёт «первые 3 предложения» и иногда режет текст на сокращении:
# «…построена в 1893 году (ул.», «…называлась Яна Мечеть (каз.». Такой обрывок убираем.
_CUT_ABBR = re.compile(r"(?:^|[\s(])(?:каз|рус|англ|досл|быв|устар|рук|упр|ул|пл|им|ат|р|пос|просп|букв|лат|"
                       r"каракалп|монг|тюрк|др|см|ок|обл|род|ср|т|д|с|кв|окр|бывш|дореф|пер|кит|уйг|узб|тадж|кирг|туркм|ног|баш)\.$", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[«\"(]?[A-ZА-ЯЁӘҒҚҢӨҰҮҺІ0-9])")


def _broken_tail(sentence: str) -> bool:
    s = sentence.rstrip()
    if (s.count("(") > s.count(")") or s.count("«") > s.count("»")) and not s.endswith((".", ")", "»", "!", "?")):
        return True
    if _CUT_ABBR.search(s):
        return True
    # «в г.» — город, а не год: «Открыт в 1940 г.» оставляем
    return bool(re.search(r"(?:^|\s)гг?\.$", s)) and not re.search(r"\d(?:[–—-]\d+)?\s*гг?\.$", s)


def _sentences(text: str) -> list[str]:
    """Разбить текст на предложения. Точка после инициала («Х. М.») или сокращения («им.») — не конец."""
    parts, start = [], 0
    for m in _SENTENCE_END.finditer(text):
        before = text[start:m.start()]
        word = re.search(r"(\S+)$", before)
        token = word.group(1) if word else ""
        if re.fullmatch(r"[(«]?\w\.", token) or _CUT_ABBR.search(" " + token):
            continue
        parts.append(before)
        start = m.end()
    parts.append(text[start:])
    return parts


def drop_cut_sentence(text: str) -> str:
    """Убрать в конце текста предложение, оборванное на сокращении. Если обрывок — весь текст,
    оставляем как есть."""
    text = (text or "").strip()
    if not text or not _broken_tail(text):
        return text
    parts = _sentences(text)
    while len(parts) > 1 and _broken_tail(parts[-1]):
        parts.pop()
    result = " ".join(parts)
    if _broken_tail(result):
        # обрыв внутри скобок: «Собор … «Казанская» (каз.» → «Собор … «Казанская».»
        # короче 25 знаков («Урал.») — пусто: тогда в карточке будет краткое описание из Wikidata
        cut = _cut_open_bracket(result)
        result = cut if len(cut) >= 25 else ""
    return result


def _cut_open_bracket(text: str) -> str:
    """Отрезать текст от последней незакрытой скобки «(» или кавычки «»."""
    depth, pos = {"(": 0, "«": 0}, {"(": [], "«": []}
    pairs = {")": "(", "»": "«"}
    for i, ch in enumerate(text):
        if ch in depth:
            pos[ch].append(i)
        elif ch in pairs and pos[pairs[ch]]:
            pos[pairs[ch]].pop()
    opened = pos["("] + pos["«"]
    if not opened:
        return re.sub(r"\s*\S+$", "", text).rstrip(" ,;:—") + "…"   # «…в 40 км от г.» → «…в 40 км от…»
    return text[:min(opened)].rstrip(" ,;:—") + "."


def _norm_name(name: str) -> str:
    name = name.casefold().replace("ё", "е")
    name = re.sub(r"[«»\"'()]", " ", name)
    for word in ("озеро", "река", "гора", "мавзолей", "мечеть", "музей", "заповедник", "национальный парк",
                 "городище", "водохранилище", "собор", "театр", "монумент", "памятник", "каньон"):
        name = name.replace(word, " ")
    return " ".join(name.split())


def _distance_km(a_lat, a_lon, b_lat, b_lon) -> float:
    dy = (a_lat - b_lat) * 111.0
    dx = (a_lon - b_lon) * 111.0 * math.cos(math.radians((a_lat + b_lat) / 2))
    return math.hypot(dx, dy)


class RegionLocator:
    """Определяет регион точки по границам; города проверяются раньше областей."""

    NEAR_KM = 25        # объект у самой границы страны (река, озеро) — ближайший регион

    def __init__(self, shapes: dict, regions: list):
        self.order = [r.id for r in sorted(regions, key=lambda r: not r.is_city)]
        self.shapes = shapes
        self.vertices = {rid: [pt for ring in rings for pt in ring[::3]] for rid, rings in shapes.items()}

    def locate(self, lat: float, lon: float) -> Optional[str]:
        for rid in self.order:
            if any(point_in_polygon(lon, lat, ring) for ring in self.shapes[rid]):
                return rid
        best, best_d = None, self.NEAR_KM
        for rid in self.order:
            for x, y in self.vertices[rid]:
                d = _distance_km(lat, lon, y, x)
                if d < best_d:
                    best, best_d = rid, d
        return best


def build_dataset(raw: dict, regions: list, shapes: dict, curated: list) -> dict:
    """Возвращает {"places": [...], "photos": {...}, "stats": {...}} для data/wikidata_places.json."""
    locator = RegionLocator(shapes, regions)
    curated_index = [(_norm_name(p.name), p.lat, p.lon) for p in curated]
    places, photos = {}, {}
    stats = {"rows": 0, "outside": 0, "duplicates": 0, "no_details": 0}

    def add(row, detailed: bool):
        stats["rows"] += 1
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        cls = row["c"]["value"].rsplit("/", 1)[-1]
        if cls not in CLASSES or "co" not in row:
            return
        category, kind, group = CLASSES[cls]
        m = _POINT.search(row["co"]["value"])
        if not m:
            return
        lon, lat = float(m.group(1)), float(m.group(2))
        region = locator.locate(lat, lon)
        if region is None:
            stats["outside"] += 1
            return
        # «Комендантское (озеро, Казахстан)» → «Комендантское»: уточнение нужно только Википедии
        name = re.sub(r"\s*\([^()]*\)$", "", row["l"]["value"]).strip()
        if not name or re.fullmatch(r"Q\d+", name):
            return
        key = _norm_name(name)
        if any(key and key == k and _distance_km(lat, lon, la, lo) < 15 for k, la, lo in curated_index):
            stats["duplicates"] += 1                   # уже есть в основной базе с подробным описанием
            return
        old = places.get(qid)
        if old and GROUP_ORDER.index(old["group"]) <= GROUP_ORDER.index(group):
            return
        article = row.get("a", {}).get("value")
        text = clean_extract(raw["extracts"].get(article, "")) if (detailed and article) else ""
        if detailed and group == "notable" and not text and "im" not in row:
            stats["no_details"] += 1                   # ни статьи, ни фото — слишком мало сведений
            return
        facts = {}
        for key_, field, scale in (("elevation_m", "e", 1), ("area_km2", "area", 1e-6),
                                   ("length_km", "len", 1e-3), ("population", "pop", 1)):
            value = _num(row, field)
            if value is not None and value > 0:
                facts[key_] = round(value * scale, 1 if scale != 1 else 0)
        place = {
            "id": f"wd_{qid}", "qid": qid, "name": name, "name_kk": row.get("kk", {}).get("value", ""),
            "region_id": region, "category": category, "kind": kind, "group": group,
            "lat": round(lat, 4), "lon": round(lon, 4),
            "summary": row.get("desc", {}).get("value", ""), "description": text,
            "wiki": article or "", "facts": facts,
        }
        places[qid] = place
        if detailed and "im" in row:
            file = commons_file(row["im"]["value"])
            meta = raw["imageinfo"].get(file)
            if meta and meta["license"]:
                photos[place["id"]] = {"file": file, "width": meta["width"], "author": meta["author"],
                                       "license": meta["license"],
                                       "source": "https://commons.wikimedia.org/wiki/File:" + file}

    for row in raw["sparql"]["main"]["results"]["bindings"]:
        add(row, True)
    for row in raw["sparql"].get("villages", {}).get("results", {}).get("bindings", []):
        add(row, False)
    result = sorted(places.values(), key=lambda p: (GROUP_ORDER.index(p["group"]), p["category"], p["name"]))
    stats["places"] = len(result)
    stats["photos"] = len(photos)
    return {"places": result, "photos": photos, "stats": stats}
