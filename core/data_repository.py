"""Загрузка и проверка учебных данных из JSON-файлов."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import config
from .models import PhotoCredit, Place, Question, Region


class DataError(Exception):
    """Ошибка в файлах данных (нет файла, неверный JSON, битые ссылки)."""


def _read_json(path: Path) -> dict:
    if not path.exists():
        raise DataError(f"Не найден файл данных: {path}")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise DataError(f"Ошибка JSON в {path.name}, строка {e.lineno}: {e.msg}") from e


class DataRepository:
    """Единая точка доступа к регионам, объектам и вопросам."""

    def __init__(self, data_dir: Path = config.DATA_DIR, images_dir: Path = config.IMAGES_DIR):
        self.data_dir = Path(data_dir)
        self.images_dir = Path(images_dir)
        self.regions: list[Region] = []
        self.places: list[Place] = []
        self.questions: list[Question] = []
        self._regions_by_id: dict[str, Region] = {}
        self._places_by_id: dict[str, Place] = {}
        self.photos: dict[str, PhotoCredit] = {}
        # Расширенная база мест из Wikidata (необязательный файл data/wikidata_places.json)
        self.extra: list[Place] = []
        self.extra_photos: dict[str, PhotoCredit] = {}
        self.extra_meta: dict = {}
        self._images_cache = (None, frozenset())

    # ---------- загрузка ----------
    def load(self) -> "DataRepository":
        self._load_regions()
        self._load_places()
        self._load_questions()
        self._load_photos()
        self._load_extra()
        problems = self.validate()
        if problems:
            raise DataError("Найдены ошибки в данных:\n- " + "\n- ".join(problems))
        return self

    def _load_regions(self):
        raw = _read_json(self.data_dir / "regions.json")
        for r in raw.get("regions", []):
            tile = list(r["tile"]) + [1, 1]
            region = Region(
                id=r["id"], name=r["name"], type=r["type"], center=r["center"],
                lat=float(r["lat"]), lon=float(r["lon"]), area=float(r["area"]),
                tile=tuple(tile[:4]), description=r["description"],
                nature=r.get("nature", ""), economy=r.get("economy", ""),
                geojson_names=tuple(r.get("geojson_names", [])),
                name_kk=r.get("name_kk", ""), center_kk=r.get("center_kk", ""),
            )
            self.regions.append(region)
        self._regions_by_id = {r.id: r for r in self.regions}

    def _load_places(self):
        raw = _read_json(self.data_dir / "objects.json")
        for o in raw.get("objects", []):
            self.places.append(Place(
                id=o["id"], name=o["name"], region_id=o["region_id"],
                category=o["category"], kind=o.get("kind", ""),
                lat=float(o["lat"]), lon=float(o["lon"]),
                description=o["description"], hint=o.get("hint", ""),
                unesco=bool(o.get("unesco", False)),
            ))
        self._places_by_id = {p.id: p for p in self.places}

    def _load_questions(self):
        raw = _read_json(self.data_dir / "questions.json")
        for q in raw.get("questions", []):
            self.questions.append(Question(
                id=q["id"], category=q["category"], difficulty=int(q.get("difficulty", 1)),
                text=q["question"], options=list(q["options"]), answer=q["answer"],
                explanation=q.get("explanation", ""), region_id=q.get("region_id"),
            ))

    def _load_photos(self):
        path = self.data_dir / "photos.json"
        if not path.exists():          # файл необязательный
            return
        raw = _read_json(path)
        for pid, ph in raw.get("photos", {}).items():
            self.photos[pid] = PhotoCredit(
                place_id=pid, file=ph["file"], width=int(ph.get("width", 0)),
                author=ph.get("author", ""), license=ph.get("license", ""),
                source=ph.get("source", ""))

    def _load_extra(self):
        path = self.data_dir / "wikidata_places.json"
        if not path.exists():
            return
        raw = _read_json(path)
        self.extra_meta = raw.get("_meta", {})
        for o in raw.get("places", []):
            self.extra.append(Place(
                id=o["id"], name=o["name"], region_id=o["region_id"], category=o["category"],
                kind=o.get("kind", ""), lat=float(o["lat"]), lon=float(o["lon"]),
                description=o.get("description", ""), hint="", source="wikidata",
                group=o.get("group", "notable"), qid=o.get("qid", ""), wiki=o.get("wiki", ""),
                name_kk=o.get("name_kk", ""), summary=o.get("summary", ""), facts=o.get("facts", {}),
            ))
        for pid, ph in raw.get("photos", {}).items():
            self.extra_photos[pid] = PhotoCredit(pid, ph["file"], int(ph.get("width", 0)), ph.get("author", ""),
                                                 ph.get("license", ""), ph.get("source", ""))
        self._places_by_id.update({p.id: p for p in self.extra})

    def extended(self, groups=("notable", "town")) -> list[Place]:
        """Места расширенной базы нужных групп (по умолчанию — без районов и сёл)."""
        return [p for p in self.extra if p.group in groups]

    @property
    def all_places(self) -> list[Place]:
        return self.places + self.extra

    # ---------- проверка целостности ----------
    def validate(self) -> list[str]:
        """Проверка всех данных. Правила для одной записи — в методах problems() моделей
        (core/models.py); здесь — то, что требует знать о других записях: повторы id,
        ссылки на несуществующие регионы и объекты."""
        problems = []
        ids = [r.id for r in self.regions] + [p.id for p in self.places]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            problems.append(f"Повторяющиеся id: {', '.join(sorted(dup))}")
        for r in self.regions:
            problems += r.problems()
        for p in self.places:
            problems += p.problems()
            if p.region_id not in self._regions_by_id:
                problems.append(f"Объект {p.id}: неизвестный регион {p.region_id}")
        q_ids = set()
        for q in self.questions:
            if q.id in q_ids:
                problems.append(f"Вопрос {q.id} повторяется")
            q_ids.add(q.id)
            problems += q.problems()
            if q.region_id and q.region_id not in self._regions_by_id:
                problems.append(f"Вопрос {q.id}: неизвестный регион {q.region_id}")
        for pid in self.photos:
            if pid not in self._places_by_id:
                problems.append(f"photos.json: нет объекта {pid}")
        main_ids = {p.id for p in self.places}
        for p in self.extra:
            if p.id in main_ids:
                problems.append(f"wikidata_places.json: id {p.id} уже есть в основной базе")
            if p.region_id not in self._regions_by_id:
                problems.append(f"wikidata_places.json: {p.id} — неизвестный регион {p.region_id}")
            problems += p.problems()
        return problems

    # ---------- доступ ----------
    def region(self, region_id: str) -> Optional[Region]:
        return self._regions_by_id.get(region_id)

    def place(self, place_id: str) -> Optional[Place]:
        return self._places_by_id.get(place_id)

    def places_in(self, region_id: str) -> list[Place]:
        return [p for p in self.places if p.region_id == region_id]

    def search(self, text: str = "", category: Optional[str] = None,
               region_id: Optional[str] = None, scope: str = "main") -> list[Place]:
        """Поиск по справочнику: по подстроке в названии/описании и фильтрам.
        scope: "main" — основная база, "all" — вместе с расширенной базой мест."""
        text = (text or "").strip().casefold().replace("ё", "е")
        source = self.places if scope == "main" else self.all_places
        result = []
        for p in source:
            if category and p.category != category:
                continue
            if region_id and p.region_id != region_id:
                continue
            if text and text not in p.name.casefold().replace("ё", "е") \
                    and text not in p.description.casefold().replace("ё", "е"):
                continue
            result.append(p)
        # основные объекты — первыми, дальше по алфавиту
        return sorted(result, key=lambda p: (not p.is_main, p.name))

    def credit_for(self, place_id: str) -> Optional[PhotoCredit]:
        return self.photos.get(place_id) or self.extra_photos.get(place_id)

    def _image_files(self) -> frozenset:
        """Список файлов в images/ (кэш до изменения папки) — быстрее, чем проверять каждый файл."""
        try:
            stamp = (self.images_dir.stat().st_mtime_ns, int(time.monotonic()))   # не дольше секунды
        except OSError:
            return frozenset()
        if self._images_cache[0] != stamp:
            self._images_cache = (stamp, frozenset(p.name for p in self.images_dir.iterdir()))
        return self._images_cache[1]

    def refresh_images(self):
        """Перечитать папку images/ (после загрузки фото). На Windows время изменения папки
        обновляется с задержкой, поэтому одного сравнения времени недостаточно."""
        self._images_cache = (None, frozenset())

    def photo_exists(self, place_id: str) -> bool:
        """Проверка прямо на диске, без кэша: для счётчика «загружено N из M» во время загрузки."""
        return any((self.images_dir / f"{place_id}{ext}").is_file() for ext in config.PHOTO_EXTENSIONS)

    def photo_for(self, place_id: str) -> Optional[Path]:
        """Путь к фото объекта, если оно положено в images/."""
        names = self._image_files()
        for ext in config.PHOTO_EXTENSIONS:
            if f"{place_id}{ext}" in names:
                return self.images_dir / f"{place_id}{ext}"
        return None
