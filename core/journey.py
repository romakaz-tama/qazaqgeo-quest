"""Режим «Путешествие по Казахстану»: маршрут из 5 остановок.

Как устроено:
1. build_route() выбирает 5 достопримечательностей из РАЗНЫХ регионов и
   выстраивает их в маршрут: каждая следующая остановка — одна из трёх
   ближайших к предыдущей, но не ближе 250 км (поэтому путь похож на
   настоящую поездку, а не на прыжки через всю страну или круги по одному городу).
2. journey_questions() на каждой остановке задаёт 3 задания:
   - «Что это за место?» — по фото, если оно есть, иначе по описанию;
   - «Укажите на карте регион» — щелчок по карте;
   - вопрос о самом регионе (ручной вопрос с этим region_id или
     «центр области»).
   5 остановок × 3 задания = 15 — ровно минимальная длина игры.
3. Браузер рисует на карте линию маршрута через пройденные остановки.

Задания берутся из обычного генератора (QuestionGenerator), поэтому все
исправления точности автоматических вопросов действуют и здесь.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from .data_repository import DataRepository
from .models import KIND_MAP, Place, Question

STOPS = 5               # остановок в маршруте
PER_STOP = 3            # заданий на каждой остановке
NEAREST = 3             # следующую остановку выбираем из стольких ближайших
MIN_HOP = 250           # км: не ближе, чтобы маршрут не топтался вокруг Алматы


def distance_km(a: Place, b: Place) -> float:
    """Расстояние по поверхности Земли (формула гаверсинусов), км."""
    r = 6371.0
    la1, la2 = math.radians(a.lat), math.radians(b.lat)
    dla, dlo = la2 - la1, math.radians(b.lon - a.lon)
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


@dataclass(frozen=True)
class Stop:
    place: Place
    number: int          # 1..STOPS


def build_route(repo: DataRepository, rng: random.Random, stops: int = STOPS) -> list[Stop]:
    """Маршрут из `stops` мест в разных регионах (ближайшие соседи с долей случайности)."""
    places = [p for p in repo.places if getattr(p, "quiz", True)]
    if len({p.region_id for p in places}) < stops:
        return []
    current = rng.choice(places)
    route, used = [current], {current.region_id}
    while len(route) < stops:
        rest = [p for p in places if p.region_id not in used]
        rest.sort(key=lambda p: distance_km(current, p))
        far = [p for p in rest if distance_km(current, p) >= MIN_HOP]
        rest = far if len(far) >= NEAREST else rest
        current = rng.choice(rest[:NEAREST])
        route.append(current)
        used.add(current.region_id)
    return [Stop(p, i + 1) for i, p in enumerate(route)]


def route_length_km(route: list[Stop]) -> int:
    return round(sum(distance_km(a.place, b.place) for a, b in zip(route, route[1:])))


def _mentions(q: Question, p: Place) -> bool:
    """Вопрос о регионе не должен подсказывать ответ про остановку (и наоборот):
    «В каком парке Поющий бархан?» не подходит к остановке «Поющий бархан (Алтын-Эмель)»."""
    text = (q.text + " " + q.answer + " " + " ".join(q.options)).lower()
    words = [w for w in p.name.replace("(", " ").replace(")", " ").replace("«", " ").replace("»", " ").split()
             if len(w) >= 5]
    return any(w[:5].lower() in text for w in words)


def journey_questions(gen, route: list[Stop]) -> list[tuple[int, Question]]:
    """[(номер остановки, вопрос), ...] — по PER_STOP заданий на остановку, в порядке маршрута.
    gen — QuestionGenerator (его пулы уже содержат проверенные автоматические задания)."""
    rng: random.Random = gen.rng
    by_object: dict[str, dict[str, Question]] = {}
    for q in gen.photo_questions() + gen.description_questions() + gen.map_questions():
        if q.object_id:
            by_object.setdefault(q.object_id, {})[q.id.split(q.object_id)[0]] = q
    manual_by_region: dict[str, list[Question]] = {}
    for q in gen.repo.questions:
        if q.region_id:
            manual_by_region.setdefault(q.region_id, []).append(q)
    centers = {q.region_id: q for q in gen.region_center_questions()}

    out: list[tuple[int, Question]] = []
    for stop in route:
        p, n = stop.place, stop.number
        own = by_object.get(p.id, {})
        prefix = f"Остановка {n} из {len(route)}. "
        # 1) что это за место: фото → описание → (крайний случай) «где находится»
        what = own.get("auto_photo_") or own.get("auto_hint_")
        if what is None:
            what = next((q for q in gen.place_region_questions() if q.object_id == p.id), None)
        # 2) регион на карте
        where = own.get("auto_map_place_")
        # 3) вопрос о регионе
        region_qs = manual_by_region.get(p.region_id, [])
        pool = [q for q in region_qs if not _mentions(q, p)]
        about = rng.choice(pool) if pool else centers.get(p.region_id) or (rng.choice(region_qs) if region_qs else None)
        for q in (what, where, about):
            if q is None:
                continue
            text = q.text
            if q.kind == KIND_MAP:
                text = f"Укажите на карте регион, где находится «{p.name}»"
            out.append((n, replace(gen._shuffled(q), text=prefix + text)))
    return out


def route_json(route: list[Stop], projector) -> list[dict]:
    """Остановки для браузера: координаты уже в системе SVG-карты."""
    out = []
    for s in route:
        x, y = projector.to_xy(s.place.lat, s.place.lon)
        out.append({"number": s.number, "id": s.place.id, "name": s.place.name,
                    "region_id": s.place.region_id, "x": round(x, 1), "y": round(y, 1)})
    return out
