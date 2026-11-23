"""Создаёт data/wikidata_places.json — расширенную базу мест Казахстана.

    python tools/import_wikidata.py                 # скачать всё заново (несколько минут, нужен интернет)
    python tools/import_wikidata.py --save raw.json # ... и сохранить «сырые» ответы
    python tools/import_wikidata.py --raw raw.json  # собрать базу из сохранённых ответов, без интернета

Источники и лицензии: Wikidata — CC0, тексты русской Википедии — CC BY-SA 4.0,
фотографии — Wikimedia Commons (автор и лицензия каждой хранятся в базе).
Регион места определяется по нашим границам (data/kazakhstan_regions.geojson).
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config, wikidata  # noqa: E402
from core.data_repository import DataRepository  # noqa: E402
from core.geo import load_geojson_regions  # noqa: E402


def unpack(packed: dict) -> dict:
    """Компактный вид {vars, rows} (так данные переносились из браузера) → обычный ответ SPARQL."""
    out = {}
    for name, block in packed.items():
        bindings = []
        for row in block["rows"]:
            b = {}
            for var, value in zip(block["vars"], row):
                if value is None:
                    continue
                if var in ("item", "c"):
                    value = "http://www.wikidata.org/entity/" + value
                b[var] = {"value": value}
            bindings.append(b)
        out[name] = {"results": {"bindings": bindings}}
    return out


def merge_raw(sparql_packed: dict, extracts: list, imageinfo: list) -> dict:
    raw = {"sparql": unpack(sparql_packed), "extracts": {}, "imageinfo": {}}
    for part in extracts:
        raw["extracts"].update(wikidata.parse_extracts(part))
    for part in imageinfo:
        raw["imageinfo"].update(wikidata.parse_imageinfo(part))
    return raw


def build(raw: dict) -> dict:
    repo = DataRepository(config.DATA_DIR).load()
    shapes = load_geojson_regions(config.GEOJSON_FILE, {r.id: r.id for r in repo.regions})
    data = wikidata.build_dataset(raw, repo.regions, shapes, repo.places)
    groups = {}
    for p in data["places"]:
        groups[p["group"]] = groups.get(p["group"], 0) + 1
    data["stats"]["by_group"] = groups
    data["_meta"] = {
        "created": datetime.date.today().isoformat(),
        "sources": {
            "Wikidata": "https://www.wikidata.org (CC0 1.0)",
            "Википедия": "https://ru.wikipedia.org (тексты CC BY-SA 4.0, первые предложения статей)",
            "Wikimedia Commons": "https://commons.wikimedia.org (лицензия у каждого фото своя)",
        },
        "stats": data.pop("stats"),
    }
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", help="собрать из сохранённых ответов (JSON)")
    ap.add_argument("--save", help="сохранить скачанные ответы в файл")
    ap.add_argument("--out", default=str(config.DATA_DIR / "wikidata_places.json"))
    args = ap.parse_args()
    if args.raw:
        raw = json.loads(Path(args.raw).read_text(encoding="utf-8"))
    else:
        raw = wikidata.fetch_raw(progress=lambda s: print("  ", s, flush=True))
        if args.save:
            Path(args.save).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    data = build(raw)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=0, separators=(",", ":")),
                              encoding="utf-8")
    s = data["_meta"]["stats"]
    print(f"Готово: {s['places']} мест, {s['photos']} фото → {args.out}")
    print("По группам:", s["by_group"])
    print(f"Пропущено: вне границ {s['outside']}, уже в основной базе {s['duplicates']}, "
          f"без статьи и фото {s['no_details']}")


if __name__ == "__main__":
    config.safe_console()
    main()
