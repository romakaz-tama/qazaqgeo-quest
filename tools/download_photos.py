"""Скачать фото объектов из Wikimedia Commons без запуска программы:

    python tools/download_photos.py

То же самое делает кнопка «Настройки → Загрузить фото».
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config  # noqa: E402
from core.data_repository import DataRepository  # noqa: E402
from core.photos import PhotoDownloader  # noqa: E402


def main():
    repo = DataRepository().load()
    dl = PhotoDownloader(repo.photos, config.IMAGES_DIR)
    report = dl.run(lambda i, n, pid: print(f"[{i}/{n}] {repo.place(pid).name}"))
    print(report.summary)
    for pid, err in report.failed.items():
        print(f"  ✗ {pid}: {err}")
    return 0 if not report.failed else 1


if __name__ == "__main__":
    config.safe_console()
    sys.exit(main())
