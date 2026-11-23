"""Геометрия карты: проекция координат в пиксели и чтение GeoJSON."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

# Границы Казахстана с небольшим запасом (градусы)
KZ_BBOX = (46.0, 40.3, 87.6, 55.6)  # lon_min, lat_min, lon_max, lat_max


class Projector:
    """Равнопромежуточная проекция с поправкой на широту.

    Для страны размером с Казахстан искажения невелики, а формула проста
    и понятна — её удобно объяснить на защите.
    """

    def __init__(self, width: int, height: int, bbox=KZ_BBOX, padding: int = 20,
                 zoom: float = 1.0, pan: tuple = (0.0, 0.0)):
        self.lon_min, self.lat_min, self.lon_max, self.lat_max = bbox
        mid_lat = math.radians((self.lat_min + self.lat_max) / 2)
        self.kx = math.cos(mid_lat)  # сжатие по долготе
        span_x = (self.lon_max - self.lon_min) * self.kx
        span_y = self.lat_max - self.lat_min
        self.scale = min((width - 2 * padding) / span_x, (height - 2 * padding) / span_y)
        self.ox = (width - span_x * self.scale) / 2
        self.oy = (height - span_y * self.scale) / 2
        # Масштаб относительно центра окна + сдвиг (перетаскивание мышью)
        self.zoom = zoom
        self.cx, self.cy = width / 2, height / 2
        self.pan_x, self.pan_y = pan

    def to_xy(self, lat: float, lon: float) -> tuple[float, float]:
        x = self.ox + (lon - self.lon_min) * self.kx * self.scale
        y = self.oy + (self.lat_max - lat) * self.scale
        return (self.cx + (x - self.cx) * self.zoom + self.pan_x,
                self.cy + (y - self.cy) * self.zoom + self.pan_y)

    def to_latlon(self, x: float, y: float) -> tuple[float, float]:
        """Обратное преобразование: пиксели → (широта, долгота)."""
        x = (x - self.pan_x - self.cx) / self.zoom + self.cx
        y = (y - self.pan_y - self.cy) / self.zoom + self.cy
        lon = (x - self.ox) / (self.kx * self.scale) + self.lon_min
        lat = self.lat_max - (y - self.oy) / self.scale
        return lat, lon


NAME_KEYS = ("id", "shapeName", "NAME_1", "name", "NAME", "name_en", "ADM1_EN")


def load_geojson_regions(path: Path, aliases: dict[str, str]) -> Optional[dict[str, list]]:
    """Читает GeoJSON с границами областей.

    aliases: {"Karaganda": "karaganda", ...} — сопоставление названий из файла с id.
    Возвращает {region_id: [кольцо, кольцо, ...]}, где кольцо — список (lon, lat).
    Если файла нет или он не читается — None (приложение покажет схематичную карту).
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    lookup = {k.casefold(): v for k, v in aliases.items()}
    result: dict[str, list] = {}
    for feat in data.get("features", []):
        props = feat.get("properties") or {}
        name = next((props[k] for k in NAME_KEYS if props.get(k)), None)
        region_id = props.get("id") if props.get("id") in aliases.values() else None
        if region_id is None and name:
            region_id = lookup.get(str(name).casefold())
        geom = feat.get("geometry") or {}
        if not region_id or not geom:
            continue
        polys = geom["coordinates"] if geom.get("type") == "MultiPolygon" else [geom.get("coordinates", [])]
        for poly in polys:
            if poly:
                result.setdefault(region_id, []).append([tuple(pt[:2]) for pt in poly[0]])
    return result or None


def polygon_area(ring: list) -> float:
    """Площадь по формуле Гаусса (шнурования) — для выбора места подписи."""
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def polygon_centroid(ring: list) -> tuple[float, float]:
    """Центр масс многоугольника — точка для подписи региона на карте."""
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a) < 1e-12:
        xs, ys = zip(*ring)
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return cx / (3 * a), cy / (3 * a)


def label_point(rings: list) -> tuple[float, float]:
    """(lon, lat) центра самой большой части региона."""
    return polygon_centroid(max(rings, key=polygon_area))


def point_in_polygon(x: float, y: float, ring: list) -> bool:
    """Алгоритм луча (ray casting): нечётное число пересечений — точка внутри."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside
