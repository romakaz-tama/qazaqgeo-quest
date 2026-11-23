"""Подготовка карты для браузера: Python проецирует границы в координаты SVG.

Браузер получает готовые контуры (атрибут d тега <path>) и только рисует их.
Вся геометрия — проекция, центр подписи, расположение точек — считается здесь.
"""
from __future__ import annotations

from typing import Optional

from . import config
from .data_repository import DataRepository
from .geo import Projector, label_point, load_geojson_regions

VIEW_W, VIEW_H = 1000, 620


def _path(ring, proj: Projector) -> str:
    pts = [proj.to_xy(lat, lon) for lon, lat in ring]
    head = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    return head + "".join(f"L{x:.1f},{y:.1f}" for x, y in pts[1:]) + "Z"


def project_places(places) -> list:
    """[id, x, y, тема, название, регион] — компактно, чтобы тысячи точек быстро доходили до браузера."""
    proj = Projector(VIEW_W, VIEW_H, padding=12)
    out = []
    for p in places:
        x, y = proj.to_xy(p.lat, p.lon)
        out.append([p.id, round(x, 1), round(y, 1), p.category, p.name, p.region_id])
    return out


def build_map(repo: DataRepository) -> Optional[dict]:
    """Возвращает словарь для JSON или None, если файла границ нет."""
    shapes = load_geojson_regions(config.GEOJSON_FILE, {r.id: r.id for r in repo.regions})
    if not shapes or not all(r.id in shapes for r in repo.regions):
        return None
    proj = Projector(VIEW_W, VIEW_H, padding=12)
    regions = []
    # Области не имеют «дырок» под города — поэтому города идут последними (рисуются сверху)
    for r in sorted(repo.regions, key=lambda r: r.is_city):
        lon, lat = (r.lon, r.lat) if r.is_city else label_point(shapes[r.id])
        lx, ly = proj.to_xy(lat, lon)
        cx, cy = proj.to_xy(r.lat, r.lon)
        regions.append({
            "id": r.id, "name": r.name, "short": r.name.replace(" область", "").replace("Область ", ""),
            "city": r.is_city, "d": "".join(_path(ring, proj) for ring in shapes[r.id]),
            "label": [round(lx, 1), round(ly, 1)], "center": [round(cx, 1), round(cy, 1)],
        })
    places = []
    for p in repo.places:
        x, y = proj.to_xy(p.lat, p.lon)
        places.append({"id": p.id, "x": round(x, 1), "y": round(y, 1), "category": p.category})
    return {"width": VIEW_W, "height": VIEW_H, "regions": regions, "places": places,
            "attribution": "© OpenStreetMap contributors (ODbL)"}
