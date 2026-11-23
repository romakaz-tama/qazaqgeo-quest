"""Проверка данных перед сдачей: python tools/validate_data.py

Показывает ошибки в JSON, статистику контента и объекты без фотографий.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.data_repository import DataError, DataRepository  # noqa: E402
from core.models import CATEGORY_NAMES  # noqa: E402
from core.question_generator import QuestionGenerator  # noqa: E402
from core import config  # noqa: E402
from core.geo import load_geojson_regions, point_in_polygon  # noqa: E402

# Объекты у границы Алматы: упрощённая граница OSM не совпадает с привычной
# привязкой (Медеу и Шымбулак — Медеуский район города; Большое Алматинское
# озеро обычно относят к Иле-Алатаускому нацпарку Алматинской области;
# древний Сайрам относят к Туркестанской области, хотя по упрощённым границам OSM
# точка попадает в расширенные в 2010-х годах границы Шымкента).
BORDER_EXCEPTIONS = {"medeu", "shymbulak", "big_almaty_lake", "sayram"}


def region_at(shapes, lat, lon, regions):
    # города проверяем первыми: в данных OSM области не имеют «дырок» под города
    for r in sorted(regions, key=lambda r: not r.is_city):
        if any(point_in_polygon(lon, lat, ring) for ring in shapes.get(r.id, [])):
            return r.id
    return None


def main():
    try:
        repo = DataRepository().load()
    except DataError as e:
        print("ОШИБКА:", e)
        return 1
    gen = QuestionGenerator(repo)
    print(f"Регионов: {len(repo.regions)}  Объектов: {len(repo.places)}  Ручных вопросов: {len(repo.questions)}")
    auto = (len(gen.region_center_questions()) + len(gen.place_region_questions())
            + len(gen.description_questions()) + len(gen.photo_questions()) + len(gen.map_questions()))
    print(f"Автоматических заданий: {auto}")
    print("\nВопросы по темам:")
    for cat, n in Counter(q.category for q in repo.questions).most_common():
        print(f"  {CATEGORY_NAMES[cat]:<16} {n}")
    print("\nОбъекты по регионам:")
    per_region = Counter(p.region_id for p in repo.places)
    for r in repo.regions:
        print(f"  {r.name:<34} {per_region.get(r.id, 0)}")
    shapes = load_geojson_regions(config.GEOJSON_FILE, {r.id: r.id for r in repo.regions})
    if shapes:
        print(f"\nГраницы: {len(shapes)} регионов из {config.GEOJSON_FILE.name}")
        bad = [p for p in repo.places if p.id not in BORDER_EXCEPTIONS
               and region_at(shapes, p.lat, p.lon, repo.regions) != p.region_id]
        for p in bad:
            print(f"  ! {p.id}: координаты попадают в {region_at(shapes, p.lat, p.lon, repo.regions)}, "
                  f"а указан {p.region_id}")
        if not bad:
            print("  Все объекты лежат внутри своих регионов ✓")
    else:
        print("\nФайл границ не найден — будет схематичная карта")
    print(f"\nФото в photos.json: {len(repo.photos)} из {len(repo.places)} объектов")
    missing = [p.id for p in repo.places if repo.photo_for(p.id) is None]
    print(f"Скачано в images/: {len(repo.places) - len(missing)} (остальные: «Настройки → Загрузить фото»)")
    print("\nДанные корректны ✓")
    return 0


if __name__ == "__main__":
    config.safe_console()
    sys.exit(main())
