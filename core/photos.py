"""Загрузка фотографий объектов с Wikimedia Commons в папку images/.

Фото не входят в архив проекта (у каждого своя лицензия и они «тяжёлые»),
поэтому программа скачивает их один раз по списку из data/photos.json.
Используется только стандартная библиотека (urllib), в отдельном потоке,
чтобы окно не «зависало».
"""
from __future__ import annotations

import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import config
from .models import PhotoCredit

MAX_BYTES = 8 * 1024 * 1024        # защита от неожиданно огромных файлов
IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8")


def download_url(credit: PhotoCredit, width: int = config.PHOTO_WIDTH) -> str:
    """Special:FilePath сам перенаправляет на превью нужной ширины."""
    name = urllib.parse.quote(credit.file.replace(" ", "_"))
    url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{name}"
    if credit.width and credit.width > width:
        url += f"?width={width}"
    return url


def bundled_path(credit: PhotoCredit) -> Path:
    """Файл фото, которое входит в проект (data/photos/), а не скачивается с Commons."""
    return config.BUNDLED_PHOTOS_DIR / Path(credit.file).name


def install_bundled(credits: dict, images_dir: Path) -> list:
    """Копирует фото из data/photos/ в images/, если их там ещё нет. Без интернета и за доли
    секунды, поэтому вызывается при каждом запуске. Возвращает id скопированных мест."""
    images_dir = Path(images_dir)
    copied = []
    for c in credits.values():
        src = bundled_path(c) if c.bundled else None
        if src is None or not src.is_file():
            continue
        if any((images_dir / f"{c.place_id}{e}").exists() for e in config.PHOTO_EXTENSIONS):
            continue
        try:
            images_dir.mkdir(parents=True, exist_ok=True)
            target_path(images_dir, c).write_bytes(src.read_bytes())
            copied.append(c.place_id)
        except OSError:          # папка только для чтения — фото просто не покажется
            pass
    return copied


def target_path(images_dir: Path, credit: PhotoCredit) -> Path:
    ext = Path(credit.file).suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    return Path(images_dir) / f"{credit.place_id}{ext if ext in config.PHOTO_EXTENSIONS else '.jpg'}"


def _default_fetch(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": config.HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("файл слишком большой")
    return data


@dataclass
class DownloadReport:
    downloaded: list = field(default_factory=list)
    skipped: list = field(default_factory=list)     # уже были на диске
    failed: dict = field(default_factory=dict)      # id -> текст ошибки

    @property
    def summary(self) -> str:
        text = f"Загружено: {len(self.downloaded)}, уже были: {len(self.skipped)}"
        if self.failed:
            text += f", не удалось: {len(self.failed)}"
        return text


class PhotoDownloader:
    """fetch можно подменить в тестах, чтобы не ходить в интернет."""

    def __init__(self, credits: dict, images_dir: Path = config.IMAGES_DIR,
                 fetch: Callable[[str], bytes] = _default_fetch):
        self.credits = credits
        self.images_dir = Path(images_dir)
        self.fetch = fetch
        self.cancelled = False

    def missing(self) -> list:
        return [c for c in self.credits.values()
                if not any((self.images_dir / f"{c.place_id}{e}").exists() for e in config.PHOTO_EXTENSIONS)]

    def run(self, progress: Optional[Callable[[int, int, str], None]] = None,
            only_missing: bool = True) -> DownloadReport:
        self.images_dir.mkdir(parents=True, exist_ok=True)
        report = DownloadReport()
        todo = self.missing() if only_missing else list(self.credits.values())
        report.skipped = [pid for pid in self.credits if pid not in {c.place_id for c in todo}]
        for i, credit in enumerate(todo, 1):
            if self.cancelled:
                break
            if progress:
                progress(i, len(todo), credit.place_id)
            try:
                data = (bundled_path(credit).read_bytes() if credit.bundled   # уже в проекте
                        else self.fetch(download_url(credit)))
                if not data.startswith(IMAGE_SIGNATURES):
                    raise ValueError("ответ не похож на изображение")
                path = target_path(self.images_dir, credit)
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_bytes(data)
                tmp.replace(path)          # атомарно: не остаётся «битых» файлов
                report.downloaded.append(credit.place_id)
            except Exception as e:         # сеть, 404, таймаут — идём дальше
                report.failed[credit.place_id] = str(e)[:120]
        return report

    def run_in_thread(self, progress, done) -> threading.Thread:
        """progress и done вызываются из фонового потока — UI должен
        передать их в главный поток через after()."""
        def work():
            done(self.run(progress))
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t
