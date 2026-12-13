"""Модели данных (dataclass) для регионов, объектов и вопросов.

У каждой модели есть метод problems(): он возвращает список понятных сообщений
о том, что в данных не так (пустой список — всё в порядке). Его вызывают
DataRepository.validate() и tools/validate_data.py, поэтому правила проверки
записаны в одном месте — рядом с описанием самих данных."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .config import POINTS_BY_DIFFICULTY   # баллы за верный ответ по сложности

CATEGORY_NAMES = {
    "geography": "География",
    "nature": "Природа",
    "history": "История",
    "culture": "Культура",
    "economy": "Экономика",
    "space": "Космос и наука",
}

# Виды вопросов
KIND_CHOICE = "choice"   # выбор одного из вариантов
KIND_PHOTO = "photo"     # выбор варианта по фотографии
KIND_MAP = "map"         # клик по региону на карте
KIND_NAMES = {KIND_CHOICE: "Выбор ответа", KIND_PHOTO: "По фотографии", KIND_MAP: "На карте"}

GROUP_NAMES = {"notable": "Достопримечательность", "town": "Город или посёлок",
               "district": "Район", "village": "Село"}

# Казахстан с небольшим запасом: 40,5–55,5° с. ш., 46,5–87,5° в. д.
KZ_LAT = (40.0, 56.0)
KZ_LON = (46.0, 88.0)


def in_kazakhstan_box(lat: float, lon: float) -> bool:
    """Грубая проверка «точка где-то в Казахстане» (точная — по границам, core/geo.py)."""
    return KZ_LAT[0] <= lat <= KZ_LAT[1] and KZ_LON[0] <= lon <= KZ_LON[1]


def coords_text(lat: float, lon: float) -> str:
    return f"{lat:.2f}° с. ш., {lon:.2f}° в. д."


@dataclass(frozen=True)
class Region:
    id: str
    name: str
    type: str            # "region" или "city"
    center: str
    lat: float
    lon: float
    area: float          # тыс. км²
    tile: tuple          # (столбец, строка, ширина, высота)
    description: str
    nature: str
    economy: str
    geojson_names: tuple = ()
    name_kk: str = ""
    center_kk: str = ""

    @property
    def is_city(self) -> bool:
        return self.type == "city"

    @property
    def type_label(self) -> str:
        return "Город республиканского значения" if self.is_city else "Область"

    @property
    def short_name(self) -> str:
        """«Алматинская обл.» — для подсказок и вопросов, где мало места."""
        return self.name.replace(" область", " обл.")

    def problems(self) -> list[str]:
        out = []
        if self.type not in ("region", "city"):
            out.append(f"Регион {self.id}: тип должен быть region или city, а не {self.type!r}")
        if not in_kazakhstan_box(self.lat, self.lon):
            out.append(f"Регион {self.id}: центр {coords_text(self.lat, self.lon)} вне Казахстана")
        if self.area <= 0:
            out.append(f"Регион {self.id}: площадь должна быть больше нуля")
        if not self.name.strip() or not self.center.strip():
            out.append(f"Регион {self.id}: пустое название или центр")
        return out


@dataclass(frozen=True)
class Place:
    """Достопримечательность или географический объект."""
    id: str
    name: str
    region_id: str
    category: str
    kind: str
    lat: float
    lon: float
    description: str
    hint: str
    unesco: bool = False
    # Поля расширенной базы (data/wikidata_places.json). У основных объектов source="main".
    source: str = "main"         # "main" — основная база, "wikidata" — расширенная
    group: str = "notable"       # notable — достопримечательность, town — город, district — район, village — село
    qid: str = ""                # идентификатор Wikidata
    wiki: str = ""               # название статьи в русской Википедии
    name_kk: str = ""
    summary: str = ""            # краткое описание из Wikidata
    facts: dict = field(default_factory=dict, compare=False, hash=False)
    # Крупные объекты (Балхаш, Алаколь…) заходят и в соседние регионы: эти регионы тоже верный
    # ответ на вопрос «где находится?», поэтому их нельзя предлагать как неверные варианты.
    also_in: tuple = ()
    # Место можно показывать на карте и в справочнике, но не задавать о нём вопросы
    # (регион или описание вызывают сомнения — см. data/wikidata_fixes.json).
    quiz: bool = True

    @property
    def region_ids(self) -> tuple:
        """Все регионы, где находится объект: основной — первым."""
        return (self.region_id,) + tuple(self.also_in)

    @property
    def category_label(self) -> str:
        return CATEGORY_NAMES.get(self.category, self.category)

    @property
    def is_main(self) -> bool:
        return self.source == "main"

    @property
    def group_label(self) -> str:
        return GROUP_NAMES.get(self.group, self.group)

    @property
    def coords(self) -> str:
        return coords_text(self.lat, self.lon)

    @property
    def text(self) -> str:
        """Лучшее описание, какое есть: своё, из Википедии или краткое из Wikidata."""
        if self.description:
            return self.description
        return (self.summary[:1].upper() + self.summary[1:] + ".") if self.summary else ""

    def problems(self) -> list[str]:
        where = f"Объект {self.id}" if self.is_main else f"wikidata_places.json: {self.id}"
        out = []
        if self.category not in CATEGORY_NAMES:
            out.append(f"{where} — неизвестная категория {self.category}")
        if self.group not in GROUP_NAMES:
            out.append(f"{where} — неизвестная группа {self.group}")
        if not in_kazakhstan_box(self.lat, self.lon):
            out.append(f"{where} — координаты {coords_text(self.lat, self.lon)} вне Казахстана")
        if not self.name.strip():
            out.append(f"{where} — пустое название")
        if self.is_main and not self.description.strip():
            out.append(f"{where} — нет описания")
        if self.region_id in self.also_in:
            out.append(f"{where} — регион {self.region_id} указан и в region_id, и в also_in")
        return out


@dataclass(frozen=True)
class PhotoCredit:
    """Сведения о фотографии (для указания авторства).

    Обычно фото лежит на Wikimedia Commons и скачивается программой. Если bundled=True,
    файл data/photos/<file> уже входит в проект (фото с другого сайта, site — его название)."""
    place_id: str
    file: str
    width: int
    author: str
    license: str
    source: str
    site: str = "Wikimedia Commons"
    bundled: bool = False

    @property
    def caption(self) -> str:
        author = self.author or "автор не указан"
        return f"Фото: {author} · {self.license} · {self.site}"


@dataclass
class Question:
    id: str
    category: str
    difficulty: int
    text: str
    options: list
    answer: str
    explanation: str = ""
    kind: str = KIND_CHOICE
    region_id: Optional[str] = None   # к какому региону относится вопрос
    object_id: Optional[str] = None
    image_path: Optional[str] = None  # для KIND_PHOTO
    tags: list = field(default_factory=list)
    # Другие ответы, которые тоже засчитываются: соседние регионы для объекта на их границе
    also_correct: tuple = ()

    def is_correct(self, value: str) -> bool:
        """Сравнивает ответ без учёта регистра и лишних пробелов."""
        return _norm(value) in {_norm(a) for a in (self.answer, *self.also_correct)}

    @property
    def category_label(self) -> str:
        return CATEGORY_NAMES.get(self.category, self.category)

    @property
    def kind_label(self) -> str:
        return KIND_NAMES.get(self.kind, self.kind)

    @property
    def points(self) -> int:
        """Баллы за верный ответ без бонуса за серию."""
        return POINTS_BY_DIFFICULTY.get(self.difficulty, 10)

    @property
    def stars(self) -> str:
        d = max(1, min(3, self.difficulty))
        return "★" * d + "☆" * (3 - d)

    @property
    def is_extended(self) -> bool:
        """Задание по расширенной базе мест (Wikidata)."""
        return self.id.startswith("wd_")

    def problems(self) -> list[str]:
        out, where = [], f"Вопрос {self.id}"
        if self.category not in CATEGORY_NAMES:
            out.append(f"{where}: неизвестная категория {self.category}")
        if self.kind not in KIND_NAMES:
            out.append(f"{where}: неизвестный вид задания {self.kind}")
        if self.difficulty not in POINTS_BY_DIFFICULTY:
            out.append(f"{where}: сложность должна быть 1, 2 или 3")
        if not self.text.strip():
            out.append(f"{where}: пустой текст вопроса")
        if self.kind == KIND_MAP:
            if not self.answer:
                out.append(f"{where}: не указан регион-ответ")
            return out
        if len(self.options) < 2:
            out.append(f"{where}: меньше двух вариантов")
        if self.answer not in self.options:
            out.append(f"{where}: ответ отсутствует среди вариантов")
        if len({_norm(o) for o in self.options}) != len(self.options):
            out.append(f"{where}: повторяющиеся варианты")
        return out


def _norm(value) -> str:
    return " ".join(str(value).split()).casefold()
