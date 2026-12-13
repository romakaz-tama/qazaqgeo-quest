"""Генерация вопросов: ручные из questions.json + автоматические из данных.

Автоматические вопросы — главная идея масштабирования: добавили объект
в objects.json, и по нему сразу появляются задания. Код менять не нужно.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import random
from typing import Iterable, Optional

from . import config
from .data_repository import DataRepository
from .models import KIND_MAP, KIND_PHOTO, Question

# Режимы игры
MODE_MIXED = "mixed"          # всё вперемешку
MODE_CATEGORY = "category"    # одна категория
MODE_MAP = "map"              # найди регион на карте
MODE_PHOTO = "photo"          # угадай по фото / описанию
MODE_TIMED = "timed"          # на время
MODE_DUEL = "duel"            # два игрока
MODE_REVIEW = "review"        # повторение слабых регионов
MODE_DAILY = "daily"          # ежедневный челлендж
MODE_TRAVEL = "travel"        # путешествие: маршрут из 5 остановок (core/journey.py)

MODE_NAMES = {
    MODE_MIXED: "Викторина: всё вперемешку",
    MODE_CATEGORY: "Викторина по теме",
    MODE_MAP: "Найди на карте",
    MODE_PHOTO: "Угадай по фото и описанию",
    MODE_TIMED: "На время",
    MODE_DUEL: "Дуэль",
    MODE_REVIEW: "Работа над ошибками",
    MODE_DAILY: "Ежедневный челлендж",
    MODE_TRAVEL: "Путешествие по Казахстану",
}


# Похожие виды мест. В вопросе «Что такое X?» два вида из одной группы были бы оба
# «почти верными» (месторождение и нефтяное месторождение), поэтому их не ставим рядом.
# А в заданиях «по описанию» и «по фото», наоборот, неверные варианты берём из той же группы:
# если в подсказке сказано «мавзолей», все варианты должны быть мавзолеями.
KIND_FAMILIES = {
    "water": ("озер", "озёр", "водоём", "водохранилище", "море", "залив"),
    "river": ("река", "канал", "родник", "водопад", "источник", "ключи"),
    "relief": ("каньон", "ущелье", "впадина", "урочище", "пещера", "перевал", "ледник"),
    "plain": ("пустыня", "песчаный", "равнина", "пески"),
    "island": ("остров",),
    "mountain": ("гора", "горы", "вершина", "хребет", "плато"),
    "protected": ("парк", "заповедн", "заказник", "резерват", "охраняем", "природоохран", "памятник природы",
                  "природный памятник", "роща", "ленточный бор"),
    "religious": ("мечеть", "храм", "собор", "монастыр", "паломничеств", "церковь"),
    "tomb": ("мавзолей", "некрополь", "курган", "мемориальный комплекс", "паломничеств"),
    # мавзолей, мечеть, городище — это тоже «памятник архитектуры/истории»: в «Что такое X?» не рядом
    "heritage": ("памятник архитектуры", "памятник истории", "историческое здание", "археологический памятник",
                 "мавзолей", "некрополь", "мечеть", "храм", "собор", "монастыр", "крепость", "городище",
                 "курган", "петроглиф", "паломничеств"),
    "archaeology": ("городище", "археолог", "петроглиф", "наскальн", "древний город", "поселение", "курган",
                    "геоглиф", "крепость"),
    "monument": ("памятник", "монумент", "мемориал", "историческое здание", "историко", "архитектур"),
    "deposit": ("месторождение", "рудник", "карьер"),
    "power": ("гэс", "электростанц", "электроцентраль", "плотина"),
    "space": ("космодром", "старт", "посадк", "обсерватор", "научн"),
    # рудник, шахта, ГЭС — тоже «предприятие»: такие виды не ставим рядом в вопросе «Что такое X?»
    "industry": ("промышлен", "завод", "комбинат", "предприятие", "порт", "рудник", "шахт", "карьер",
                 "месторождение", "гэс", "электростанц", "электроцентраль"),
    "city": ("площадь", "театр", "музей", "концертный зал", "смотровая", "башня", "ботанический сад"),
    "sport": ("стадион", "спортивный", "горнолыж", "каток"),
}


BROAD_FAMILIES = {"heritage", "industry"}


def kind_tags(kind: str) -> set:
    """Группы, к которым относится вид места: «Нефтяное месторождение» → {"deposit"}."""
    k = (kind or "").casefold()
    return {name for name, words in KIND_FAMILIES.items() if any(w in k for w in words)}


class QuestionGenerator:
    def __init__(self, repo: DataRepository, rng: Optional[random.Random] = None):
        self.repo = repo
        self.rng = rng or random.Random()
        self._name_counts: Optional[dict] = None

    # ---------- вспомогательное ----------
    def _options(self, correct: str, pool: Iterable[str], n: int = 4, exclude: Iterable[str] = ()) -> list[str]:
        """Правильный ответ + (n-1) случайных отвлекающих без повторов.
        exclude — варианты, которые тоже были бы верными (соседний регион для озера на границе).
        Пул может быть большим (тысячи мест), поэтому берём случайные элементы,
        а не сортируем весь список заново для каждого вопроса."""
        pool = pool if isinstance(pool, list) else list(pool)
        banned = {correct, *exclude}
        if len(pool) <= 60:
            distractors = sorted({p for p in pool if p not in banned})
            picked = self.rng.sample(distractors, min(n - 1, len(distractors)))
        else:
            picked, seen, tries = [], banned, 0
            while len(picked) < n - 1 and tries < 500:      # защита от пула из одинаковых названий
                tries += 1
                cand = pool[self.rng.randrange(len(pool))]
                if cand not in seen:
                    seen.add(cand)
                    picked.append(cand)
        options = picked + [correct]
        self.rng.shuffle(options)
        return options

    def _similar_options(self, place, places, n: int = 4) -> list[str]:
        """Варианты-названия для заданий «по описанию» и «по фото»: сначала места того же вида
        (мавзолей — к мавзолеям), потом той же темы, потом любые. Так подсказка «мавзолей…»
        не выдаёт ответ, если среди вариантов только один мавзолей."""
        # широкие группы («памятник», «предприятие») нужны только чтобы не ставить рядом почти верные
        # виды; для подбора «таких же» мест берём узкие группы: мавзолей — к мавзолеям
        narrow = lambda k: kind_tags(k) - BROAD_FAMILIES or kind_tags(k)
        tags = narrow(place.kind)
        tiers = ([p.name for p in places if tags & narrow(p.kind)],
                 [p.name for p in places if p.category == place.category],
                 [p.name for p in places])
        picked = []
        for tier in tiers:
            free = sorted({name for name in tier if name != place.name and name not in picked})
            picked += self.rng.sample(free, min(n - 1 - len(picked), len(free)))
            if len(picked) == n - 1:
                break
        options = picked + [place.name]
        self.rng.shuffle(options)
        return options

    def _also_text(self, place) -> str:
        """« (заходит также в …)» — для объяснения у объектов на границе регионов."""
        if not place.also_in:
            return ""
        return " Объект заходит и в соседние регионы: " + \
            ", ".join(self.repo.region(r).name for r in place.also_in) + " — такой ответ тоже верный."

    # ---------- автоматические вопросы ----------
    def region_center_questions(self) -> list[Question]:
        regions = [r for r in self.repo.regions if not r.is_city]
        centers = [r.center for r in regions]
        names = [r.name for r in regions]
        result = []
        for r in regions:
            result.append(Question(
                id=f"auto_center_{r.id}", category="geography", difficulty=1,
                text=f"Какой город является административным центром региона «{r.name}»?",
                options=self._options(r.center, centers), answer=r.center,
                explanation=f"Центр — {r.center}. {r.description}", region_id=r.id,
            ))
            result.append(Question(
                id=f"auto_center_rev_{r.id}", category="geography", difficulty=2,
                text=f"Центром какой области является город {r.center}?",
                options=self._options(r.name, names), answer=r.name,
                explanation=f"{r.center} — центр региона «{r.name}».", region_id=r.id,
            ))
        return result

    def place_region_questions(self) -> list[Question]:
        names = [r.name for r in self.repo.regions]
        result = []
        for p in self.repo.places:
            region = self.repo.region(p.region_id)
            also = [self.repo.region(r).name for r in p.also_in]
            result.append(Question(
                id=f"auto_where_{p.id}", category=p.category if p.category != "space" else "geography",
                difficulty=2,
                text=f"В каком регионе находится объект «{p.name}»?",
                options=self._options(region.name, names, exclude=also), answer=region.name,
                explanation=f"{p.name} — {region.name}.{self._also_text(p)} {p.description}",
                region_id=p.region_id, object_id=p.id,
            ))
        return result

    def description_questions(self) -> list[Question]:
        places = self.repo.places
        return [Question(
            id=f"auto_hint_{p.id}", category=p.category, difficulty=2,
            text=f"О каком объекте идёт речь?\n«{p.hint}»",
            options=self._similar_options(p, places), answer=p.name,
            explanation=p.description, region_id=p.region_id, object_id=p.id,
        ) for p in self.repo.places if p.hint]

    def photo_questions(self) -> list[Question]:
        """Два вида заданий по фото: «что это?» и «в каком регионе?»."""
        regions = [r.name for r in self.repo.regions]
        result = []
        for p in self.repo.places:
            photo = self.repo.quiz_photo(p.id)
            if photo is None:
                continue
            region = self.repo.region(p.region_id)
            also = [self.repo.region(r).name for r in p.also_in]
            result.append(Question(
                id=f"auto_photo_{p.id}", category=p.category, difficulty=2,
                text="Что изображено на фотографии?", kind=KIND_PHOTO,
                options=self._similar_options(p, self.repo.places), answer=p.name,
                explanation=p.description, region_id=p.region_id,
                object_id=p.id, image_path=str(photo),
            ))
            result.append(Question(
                id=f"auto_photo_region_{p.id}", category="geography", difficulty=3,
                text="В каком регионе сделана эта фотография?", kind=KIND_PHOTO,
                options=self._options(region.name, regions, exclude=also), answer=region.name,
                explanation=f"Это {p.name} — {region.name}.{self._also_text(p)} {p.description}",
                region_id=p.region_id,
                object_id=p.id, image_path=str(photo),
            ))
        return result

    def kazakh_name_questions(self) -> list[Question]:
        """Казахские названия городов, которые заметно отличаются от русских."""
        pairs = [(r, r.center, r.center_kk) for r in self.repo.regions
                 if r.center_kk and r.center_kk.casefold() != r.center.casefold()]
        names_kk = [kk for _, _, kk in pairs]
        return [Question(
            id=f"auto_kk_{r.id}", category="culture", difficulty=2,
            text=f"Как по-казахски называется город {ru}?",
            options=self._options(kk, names_kk), answer=kk,
            explanation=f"{ru} — по-казахски {kk}; центр региона «{r.name}» ({r.name_kk}).",
            region_id=r.id,
        ) for r, ru, kk in pairs]

    def map_questions(self) -> list[Question]:
        result = []
        for r in self.repo.regions:
            result.append(Question(
                id=f"auto_map_{r.id}", category="geography",
                difficulty=1 if r.is_city else 2, kind=KIND_MAP,
                text=f"Найдите на карте: {r.name}", options=[], answer=r.id,
                explanation=f"{r.name} ({r.type_label.lower()}, центр — {r.center}).",
                region_id=r.id,
            ))
        for p in self.repo.places:
            region = self.repo.region(p.region_id)
            result.append(Question(
                id=f"auto_map_place_{p.id}", category="geography", difficulty=3, kind=KIND_MAP,
                text=f"Укажите на карте регион, где находится: {p.name}",
                options=[], answer=p.region_id, also_correct=tuple(p.also_in),
                explanation=f"{p.name} находится: {region.name}.{self._also_text(p)}",
                region_id=p.region_id, object_id=p.id,
            ))
        return result

    # ---------- расширенная база мест (Wikidata) ----------
    def _unique(self, places):
        """Только места с уникальным названием: «Акколь» бывает и озером, и селом в разных
        областях — задание про такое место было бы неоднозначным."""
        if self._name_counts is None:           # считаем один раз: база мест не меняется
            counts = {}
            for p in self.repo.all_places:
                key = p.name.casefold()
                counts[key] = counts.get(key, 0) + 1
            self._name_counts = counts
        # quiz=False — места с сомнительным регионом (data/wikidata_fixes.json)
        return [p for p in places if p.quiz and self._name_counts[p.name.casefold()] == 1]

    def _explain(self, p, region) -> str:
        """Описание места для объяснения ответа «где находится». Если в тексте Википедии названа
        другая область (часто — деление до 2022 года), текст не показываем: он спорил бы с ответом."""
        text = (p.description or p.summary or "").strip()
        named = self.repo.regions_named_in(text)
        return "" if named and named != {region.id} else text

    # Объекты, которые тянутся через несколько регионов: вопрос «в каком регионе» был бы спорным
    WIDE_KINDS = {"Река", "Горный хребет", "Пустыня", "Песчаный массив", "Равнина", "Плато", "Канал",
                  "Особо охраняемая природная территория", "Природоохранная зона", "Ленточный бор", "Залив"}

    def _local(self, places):
        return [p for p in places if p.kind not in self.WIDE_KINDS
                and p.facts.get("area_km2", 0) <= 300 and p.facts.get("length_km", 0) <= 100]

    def extended_where_questions(self) -> list[Question]:
        names = [r.name for r in self.repo.regions]
        out = []
        for p in self._local(self._unique(self.repo.extended())):
            region = self.repo.region(p.region_id)
            what = p.kind.lower() if p.kind else "объект"
            out.append(Question(
                id=f"wd_where_{p.qid}", category=p.category, difficulty=3,
                text=f"В каком регионе находится {what} «{p.name}»?",
                options=self._options(region.name, names), answer=region.name,
                explanation=f"{p.name} — {region.name}. {self._explain(p, region)}".strip(),
                region_id=p.region_id, object_id=p.id))
        return out

    def extended_map_questions(self) -> list[Question]:
        out = []
        for p in self._local(self._unique(self.repo.extended())):
            region = self.repo.region(p.region_id)
            out.append(Question(
                id=f"wd_map_{p.qid}", category="geography", difficulty=3, kind=KIND_MAP,
                text=f"Укажите на карте регион, где находится {p.kind.lower() or 'объект'} «{p.name}»",
                options=[], answer=p.region_id, explanation=f"{p.name} находится: {region.name}.",
                region_id=p.region_id, object_id=p.id))
        return out

    def kind_questions(self) -> list[Question]:
        """«Что такое Кольсай?» — озеро, гора, мавзолей… (только достопримечательности)."""
        places = self._unique(self.repo.extended(("notable",)))
        kinds = sorted({p.kind for p in places if p.kind})
        out = []
        for p in places:
            # «Петроглифы Тайгак», «Ледник Городецкого» — ответ уже в названии
            if not p.kind or p.kind.casefold()[:5] in p.name.casefold():
                continue
            region = self.repo.region(p.region_id)
            short = region.name.replace(" область", " обл.")
            tags = kind_tags(p.kind)
            similar = [k for k in kinds if tags & kind_tags(k)]     # «Мечеть» и «Собор» — не ставим рядом
            out.append(Question(
                id=f"wd_kind_{p.qid}", category=p.category, difficulty=2,
                text=f"Что такое «{p.name}» ({short})?",
                options=self._options(p.kind, kinds, exclude=similar), answer=p.kind,
                explanation=(p.description or p.summary or f"{p.name} — {p.kind.lower()}.").strip(),
                region_id=p.region_id, object_id=p.id))
        return out

    COMPARE = (
        # вид мест, факт, текст вопроса, единица, тема
        (("Гора", "Вершина"), "elevation_m", "Какая из этих вершин выше?", "м", "nature"),
        (("Озеро", "Минеральное озеро"), "area_km2", "Какое из этих озёр больше по площади?", "км²", "nature"),
        (("Река",), "length_km", "Какая из этих рек длиннее?", "км", "nature"),
        (("Город",), "population", "В каком из этих городов больше жителей?", "чел.", "geography"),
    )

    def compare_questions(self, per_kind: int = 25) -> list[Question]:
        """Сравнение по фактам Wikidata: высота, площадь, длина, население."""
        rng = random.Random(7)          # набор заданий не меняется от запуска к запуску
        out = []
        for kinds, fact, text, unit, category in self.COMPARE:
            items = [p for p in self._unique(self.repo.extended()) if p.kind in kinds and p.facts.get(fact)]
            if len(items) < 4:
                continue
            for i in range(per_kind):
                group = rng.sample(items, 4)
                values = sorted((p.facts[fact] for p in group), reverse=True)
                if values[0] < values[1] * 1.05:        # слишком близко — пропускаем
                    continue
                best = max(group, key=lambda p: p.facts[fact])
                fmt = lambda v: f"{v:,.0f}".replace(",", " ") if v >= 100 else f"{v:g}"
                details = "; ".join(f"{p.name} — {fmt(p.facts[fact])} {unit}"
                                    for p in sorted(group, key=lambda p: -p.facts[fact]))
                out.append(Question(
                    id=f"wd_cmp_{fact}_{i}", category=category, difficulty=3,
                    text=text, options=[p.name for p in group], answer=best.name,
                    explanation=f"{details} (по данным Wikidata).",
                    region_id=best.region_id, object_id=best.id))
        return out

    def district_questions(self) -> list[Question]:
        names = [r.name for r in self.repo.regions if not r.is_city]
        out = []
        for p in self._unique(self.repo.extended(("district",))):
            region = self.repo.region(p.region_id)
            if region.is_city:
                continue
            out.append(Question(
                id=f"wd_district_{p.qid}", category="geography", difficulty=3,
                text=f"В какой области находится {p.name}?",
                options=self._options(region.name, names), answer=region.name,
                explanation=f"{p.name} — {region.name}.", region_id=p.region_id, object_id=p.id))
        return out

    def extended_photo_questions(self) -> list[Question]:
        places = self._unique(self.repo.extended())
        out = []
        for p in places:
            photo = self.repo.quiz_photo(p.id)     # без снимков из космоса и карт
            if photo is None:
                continue
            out.append(Question(
                id=f"wd_photo_{p.qid}", category=p.category, difficulty=3,
                text="Что изображено на фотографии?", kind=KIND_PHOTO,
                options=self._similar_options(p, places), answer=p.name,
                explanation=(p.description or p.summary).strip(), region_id=p.region_id,
                object_id=p.id, image_path=str(photo)))
        return out

    def extended_pool(self, mode: str) -> list[Question]:
        if not self.repo.extra:
            return []
        if mode == MODE_MAP:
            return self.extended_map_questions()
        if mode == MODE_PHOTO:
            return self.extended_photo_questions()
        return (self.extended_where_questions() + self.kind_questions() + self.compare_questions()
                + self.district_questions() + self.extended_photo_questions())

    # ---------- пулы для режимов ----------
    def pool(self, mode: str, category: Optional[str] = None, extended: bool = False) -> list[Question]:
        """extended=True — добавить задания по всем местам Казахстана из расширенной базы."""
        base = self._base_pool(mode, category)
        if not extended:
            return base
        extra = self.extended_pool(mode)
        if mode == MODE_CATEGORY and category:
            extra = [q for q in extra if q.category == category]
        # новые места — примерно 60 % игры, остальное — задания основной базы
        if len(extra) > len(base) * 1.5:
            extra = self.rng.sample(extra, int(len(base) * 1.5))
        return base + extra

    def _base_pool(self, mode: str, category: Optional[str] = None) -> list[Question]:
        """Задания основной базы для режима."""
        if mode == MODE_MAP:
            return self.map_questions()
        if mode == MODE_PHOTO:
            # Фото, если они есть, плюс задания по описанию (работает и без картинок)
            return self.photo_questions() + self.description_questions()
        all_choice = (list(self.repo.questions) + self.region_center_questions()
                      + self.place_region_questions() + self.description_questions()
                      + self.kazakh_name_questions() + self.photo_questions())
        if mode == MODE_CATEGORY and category:
            return [q for q in all_choice if q.category == category]
        return all_choice

    def pick(self, pool: list[Question], n: int,
             region_error_rates: Optional[dict] = None, advisor=None) -> list[Question]:
        """Выбирает n разных вопросов. Если переданы ошибки по регионам,
        вопросы по «слабым» регионам выпадают чаще (адаптивность).
        advisor(questions) → веса от нейросети: чаще выпадают вопросы «по силам»."""
        if not pool:
            return []
        n = min(n, len(pool))
        rates = region_error_rates or {}
        weights = [1.0 + config.ADAPTIVE_STRENGTH * rates.get(q.region_id, 0.0) for q in pool]
        if advisor is not None:
            weights = [w * a for w, a in zip(weights, advisor(pool))]
        chosen, items, w = [], list(pool), list(weights)
        for i in range(n):
            if not items:
                break
            idx = self.rng.choices(range(len(items)), weights=w, k=1)[0]
            q = items.pop(idx)
            w.pop(idx)
            chosen.append(self._shuffled(q))
            # Одно и то же место дважды за игру подсказывает ответ (то же фото, «что это?» и «где это?»).
            # Убираем остальные задания о нём, если вопросов всё равно хватит.
            if q.object_id:
                keep = [j for j, x in enumerate(items) if x.object_id != q.object_id]
                if len(keep) >= n - i - 1:
                    items, w = [items[j] for j in keep], [w[j] for j in keep]
        return chosen

    def _shuffled(self, q: Question) -> Question:
        """Копия вопроса с перемешанными вариантами: в questions.json правильный
        ответ часто стоит первым, и без перемешивания его можно было бы угадать."""
        if not q.options:
            return q
        options = list(q.options)
        self.rng.shuffle(options)
        return dataclasses.replace(q, options=options)

    def build(self, mode: str, n: int, category: Optional[str] = None,
              region_error_rates: Optional[dict] = None, extended: bool = False,
              advisor=None) -> list[Question]:
        if mode == MODE_REVIEW:
            weak = {rid for rid, rate in (region_error_rates or {}).items() if rate > 0}
            pool = [q for q in self.pool(MODE_MIXED, extended=extended) + self.map_questions()
                    if q.region_id in weak]
            return self.pick(pool, n, region_error_rates, advisor)
        return self.pick(self.pool(mode, category, extended), n, region_error_rates, advisor)

    @staticmethod
    def daily_seed(day: Optional[dt.date] = None) -> int:
        """Одинаковый набор вопросов для всех в течение одного дня."""
        day = day or dt.date.today()
        return day.year * 10000 + day.month * 100 + day.day

    def daily(self, day: Optional[dt.date] = None) -> list[Question]:
        gen = QuestionGenerator(self.repo, random.Random(self.daily_seed(day)))
        return gen.pick(gen.pool(MODE_MIXED), config.DAILY_LENGTH)
