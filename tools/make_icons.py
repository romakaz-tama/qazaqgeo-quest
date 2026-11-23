"""Рисует значки приложения (PWA) в web/static/icons: тот же рисунок, что у значка вкладки —
голубая плашка, золотое солнце и горы Тянь-Шаня.

    python tools/make_icons.py        (нужна библиотека Pillow: pip install pillow)

Значки уже лежат в проекте; запускать нужно, только если хотите поменять рисунок.
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "web" / "static" / "icons"
SKY = (0, 163, 196)
GOLD = (242, 183, 5)
SKY_DARK = (0, 117, 141)
SNOW = (255, 255, 255)
# Горы в той же сетке 32×32, что и значок вкладки в index.html
MOUNTAINS_FAR = [(2, 26), (9, 17.5), (12.5, 21), (17, 15.5), (21.5, 20), (25, 17), (30, 26)]
MOUNTAINS_NEAR = [(2, 26), (7, 20.5), (10, 23), (15, 18), (19.5, 22.5), (23, 20), (30, 26), (30, 27.5), (2, 27.5)]


def draw(size: int, maskable: bool = False, rounded: bool = True) -> Image.Image:
    """Рисуем в 4 раза крупнее и уменьшаем — так края получаются гладкими."""
    k = 4
    big = size * k
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if maskable or not rounded:
        d.rectangle((0, 0, big, big), fill=SKY)          # Android сам обрежет до круга или «капли»
    else:
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 7 // 32, fill=SKY)
    # Рисунок задан в сетке 32×32, как у значка вкладки; для maskable сжимаем в безопасную зону (80 %)
    scale = big / 32 * (0.72 if maskable else 1.0)
    off = (big - 32 * scale) / 2

    def pt(x, y):
        return off + x * scale, off + y * scale

    # солнце (как на флаге) встаёт из-за гор
    cx, cy = pt(16, 13.5)
    r = 6.5 * scale
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GOLD)
    # дальний хребет — тёмно-голубой, ближний со снежными вершинами — белый
    d.polygon([pt(*xy) for xy in MOUNTAINS_FAR], fill=SKY_DARK)
    d.polygon([pt(*xy) for xy in MOUNTAINS_NEAR], fill=SNOW)
    return img.resize((size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    draw(192).save(OUT / "icon-192.png", optimize=True)
    draw(512).save(OUT / "icon-512.png", optimize=True)
    draw(512, maskable=True).save(OUT / "icon-maskable-512.png", optimize=True)
    # iPhone сам скругляет углы, прозрачность ему не нужна
    draw(180, rounded=False).convert("RGB").save(OUT / "apple-touch-icon.png", optimize=True)
    print("Значки сохранены в", OUT)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from core.config import safe_console
    safe_console()
    main()
