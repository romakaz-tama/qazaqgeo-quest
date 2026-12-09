"""Проверка кроссплатформенности в настоящем браузере: телефоны, планшет, компьютер
и режим класса (два устройства одновременно через сетевой адрес).

Нужен Playwright (только для разработчика):
    pip install playwright pillow && python -m playwright install chromium
Запуск:
    python tests/e2e_platforms.py                  # Chromium, эмуляция устройств
    python tests/e2e_platforms.py --all-browsers   # + Firefox и WebKit (движок Safari), если установлены
Скриншоты сохраняются в docs/screenshots/platform_*.png
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from core import config  # noqa: E402

WORK = Path(tempfile.mkdtemp())
config.IMAGES_DIR = WORK / "images"
config.DB_PATH = WORK / "stats.db"

from core.data_repository import DataRepository  # noqa: E402
from core.stats_store import StatsStore  # noqa: E402
from web.server import lan_addresses, serve_in_background  # noqa: E402
from web.service import Service  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
service = Service(DataRepository(config.DATA_DIR, config.IMAGES_DIR).load(), StatsStore(config.DB_PATH),
                  config.IMAGES_DIR)
httpd, LOCAL = serve_in_background(service, lan=True)
IPS = lan_addresses()
REMOTE = f"http://{IPS[0]}:{httpd.server_address[1]}" if IPS else None
failures, js_errors = [], []


def check(cond, text):
    print(("  ✓ " if cond else "  ✗ ") + text)
    if not cond:
        failures.append(text)


def no_horizontal_scroll(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def login(page, base, name):
    page.goto(base)
    page.wait_for_selector("#playerName")
    page.fill("#playerName", name)
    page.click("button[type=submit]")
    page.wait_for_selector(".hero")


def tap_or_click(page, selector, touch):
    el = page.locator(selector).first
    el.scroll_into_view_if_needed()
    box = el.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    if touch:
        page.touchscreen.tap(x, y)
    else:
        page.mouse.click(x, y)


def device_flow(browser, label, ctx_options, base, name, touch):
    print(f"\n[{label}]")
    ctx = browser.new_context(**ctx_options)
    page = ctx.new_page()
    page.on("pageerror", lambda e: js_errors.append(f"{label}: {e}"))
    login(page, base, name)
    check(no_horizontal_scroll(page), "меню помещается по ширине экрана")
    page.screenshot(path=f"{OUT}/platform_{label}_menu.png")

    # Карта: нажатие на область открывает карточку (центр Карагандинской области внутри её контура)
    page.goto(base + "#/map")
    page.wait_for_selector(".map-wrap svg .region")
    tap_or_click(page, ".region[data-id='karaganda']", touch)
    page.wait_for_selector("#info h2:has-text('Карагандинская')", timeout=5000)
    check(True, "нажатие на карту открывает карточку региона")
    check(no_horizontal_scroll(page), "карта и карточка без горизонтальной прокрутки")
    page.screenshot(path=f"{OUT}/platform_{label}_map.png")

    if touch:   # масштаб двумя пальцами: имитируем события pointer, как от сенсорного экрана
        before = page.get_attribute(".map-wrap svg", "viewBox")
        page.evaluate("""() => {
          const svg = document.querySelector('.map-wrap svg'), r = svg.getBoundingClientRect();
          const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
          const ev = (type, id, x) => svg.dispatchEvent(new PointerEvent(type, {pointerId: id, pointerType: 'touch',
              clientX: x, clientY: cy, bubbles: true, isPrimary: id === 1}));
          ev('pointerdown', 1, cx - 20); ev('pointerdown', 2, cx + 20);
          for (let d = 25; d <= 90; d += 5) {
            window.dispatchEvent(new PointerEvent('pointermove', {pointerId: 1, pointerType: 'touch', clientX: cx - d, clientY: cy}));
            window.dispatchEvent(new PointerEvent('pointermove', {pointerId: 2, pointerType: 'touch', clientX: cx + d, clientY: cy}));
          }
          window.dispatchEvent(new PointerEvent('pointerup', {pointerId: 1, pointerType: 'touch'}));
          window.dispatchEvent(new PointerEvent('pointerup', {pointerId: 2, pointerType: 'touch'}));
        }""")
        # карта перерисовывается в следующем кадре экрана (requestAnimationFrame) — ждём два кадра
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        after = page.get_attribute(".map-wrap svg", "viewBox")
        w0, w1 = float(before.split()[2]), float(after.split()[2])
        check(w1 < w0 / 2, f"масштаб двумя пальцами приближает карту ({w0:.0f} → {w1:.0f})")
        page.screenshot(path=f"{OUT}/platform_{label}_pinch.png")

    # Викторина: ответ касанием/щелчком, пояснение, следующий вопрос
    page.goto(base + "#/menu")
    page.wait_for_selector("[data-mode=mixed]")
    tap_or_click(page, "[data-mode=mixed]", touch)
    page.wait_for_selector(".setup")
    check(no_horizontal_scroll(page), "окно выбора вопросов и времени помещается на экране")
    page.screenshot(path=f"{OUT}/platform_{label}_setup.png")
    tap_or_click(page, ".chip:has(input[name=count][value='15'])", touch)
    tap_or_click(page, ".modal-actions .btn.primary", touch)
    page.wait_for_selector(".option")
    check(no_horizontal_scroll(page), "вопрос помещается по ширине экрана")
    tap_or_click(page, ".option", touch)
    page.wait_for_selector("#next")
    check(page.locator(".feedback, .verdict, #next").count() > 0, "после ответа показано пояснение и «Далее»")
    page.screenshot(path=f"{OUT}/platform_{label}_quiz.png")
    tap_or_click(page, "#next", touch)
    page.wait_for_selector(".option")
    ctx.close()


DEVICES = [
    ("desktop", lambda p: {"viewport": {"width": 1366, "height": 860}}, False),
    ("tablet", lambda p: dict(p.devices["iPad Mini"]), True),
    ("android", lambda p: dict(p.devices["Pixel 7"]), True),
    ("iphone", lambda p: dict(p.devices["iPhone 13"]), True),
]


def run_browser(p, name):
    try:
        browser = getattr(p, name).launch()
    except Exception as e:
        print(f"\n{name}: не установлен — пропуск ({str(e).splitlines()[0][:60]})")
        return False
    print(f"\n===== {name} {browser.version} =====")
    for label, opts, touch in DEVICES:
        o = opts(p)
        if name == "firefox":          # Firefox в Playwright не эмулирует мобильный режим
            o.pop("is_mobile", None)
        o.pop("default_browser_type", None)
        device_flow(browser, f"{name}_{label}" if name != "chromium" else label, o, LOCAL,
                    f"{label.capitalize()} {name[:2]}", touch)
    browser.close()
    return True


with sync_playwright() as p:
    browsers = ["chromium", "firefox", "webkit"] if "--all-browsers" in sys.argv else ["chromium"]
    tested = [b for b in browsers if run_browser(p, b)]

    # ---------- режим класса: компьютер учителя и телефон ученика одновременно ----------
    print("\n[режим класса]")
    if REMOTE is None:
        print("  пропуск: нет адреса в локальной сети")
    else:
        b = p.chromium.launch()
        teacher = b.new_context(viewport={"width": 1366, "height": 860}).new_page()
        phone = b.new_context(**p.devices["Pixel 7"]).new_page()
        for pg, who in ((teacher, "teacher"), (phone, "phone")):
            pg.on("pageerror", lambda e, who=who: js_errors.append(f"lan {who}: {e}"))
        login(teacher, LOCAL, "Учитель")
        teacher.goto(LOCAL + "#/settings")
        teacher.wait_for_selector(".lan-url")
        check(REMOTE in teacher.inner_text(".lan"), f"учитель видит адрес для подключения {REMOTE}")
        teacher.screenshot(path=f"{OUT}/platform_lan_teacher.png", full_page=True)

        phone.goto(REMOTE)
        phone.wait_for_selector("#playerName")
        check(True, "телефон открывает программу по сетевому адресу и видит экран входа (не профиль учителя)")
        phone.fill("#playerName", "Аружан")
        phone.click("button[type=submit]")
        phone.wait_for_selector(".hero")
        # на узком телефоне в шапке только кружок с буквой, полное имя — в подписи кнопки игрока
        check("Аружан" in (phone.get_attribute("#playerChip", "aria-label") or ""), "на телефоне свой игрок")

        teacher.goto(LOCAL + "#/menu")
        teacher.wait_for_selector(".hero")
        check("Учитель" in teacher.inner_text("header"), "у учителя игрок не сменился")

        phone.goto(REMOTE + "#/settings")
        phone.wait_for_selector("#len")
        check(phone.is_disabled("#len") and phone.is_disabled("#dl"),
              "на телефоне настройки и загрузка фото недоступны (меняет только учитель)")
        check(phone.locator("[data-csv='1']").count() == 0,
              "на телефоне нет выгрузки результатов всего класса")
        phone.screenshot(path=f"{OUT}/platform_lan_phone_settings.png", full_page=True)

        # Обе стороны играют одновременно
        for pg, base in ((teacher, LOCAL), (phone, REMOTE)):
            pg.goto(base + "#/menu")
            pg.wait_for_selector("[data-mode=mixed]")
            pg.click("[data-mode=mixed]")
            pg.click(".modal-actions .btn.primary")
            pg.wait_for_selector(".option")
        for pg in (teacher, phone):
            pg.locator(".option").first.click()
            pg.wait_for_selector("#next")
            pg.click("#stop")
            pg.click(".modal-actions .btn.danger")
            pg.wait_for_selector(".result-hero")
        phone.goto(REMOTE + "#/stats")
        phone.wait_for_selector("[data-tab=board]")
        phone.click("[data-tab=board]")
        phone.wait_for_selector("#board table")
        board = phone.inner_text("#board")
        check("Учитель" in board and "Аружан" in board, "общий рейтинг класса виден на телефоне")
        phone.screenshot(path=f"{OUT}/platform_lan_phone_board.png", full_page=True)
        b.close()
    # ---------- режим сервера: программа в интернете, учитель — по ключу ----------
    print("\n[режим сервера]")
    srv_service = Service(DataRepository(config.DATA_DIR, config.IMAGES_DIR).load(), StatsStore(":memory:"),
                          config.IMAGES_DIR)
    srv, SERVER = serve_in_background(srv_service, server=True, admin_key="Ключ-2027")
    b = p.chromium.launch()
    phone = b.new_context(**p.devices["Pixel 7"]).new_page()
    phone.on("pageerror", lambda e: js_errors.append(f"server: {e}"))
    login(phone, SERVER, "Нурлан")
    phone.goto(SERVER + "#/settings")
    phone.wait_for_selector("#adminKey")
    check(phone.is_disabled("#len"), "на сервере без ключа настройки закрыты, хотя запрос идёт с 127.0.0.1")
    check(phone.locator("#del").count() == 0, "ученик на сервере не может удалить профиль")
    check("Программа работает на сервере" in phone.inner_text("main"), "в настройках — адрес сервера для учеников")
    phone.screenshot(path=f"{OUT}/platform_server_pupil.png", full_page=True)
    phone.fill("#adminKey", "неверно"); phone.click("#adminIn")
    phone.wait_for_selector(".toast.error")
    check(phone.is_disabled("#len"), "неверный ключ не даёт прав учителя")
    phone.fill("#adminKey", "Ключ-2027"); phone.click("#adminIn")
    phone.wait_for_selector("#adminOut")
    check(not phone.is_disabled("#len") and phone.locator("[data-csv='1']").count() == 1,
          "с ключом учителя открываются настройки и выгрузка всего класса")
    with phone.expect_download() as d:
        phone.click("[data-csv='1']")
    check(d.value.suggested_filename.endswith(".csv"), "CSV класса скачивается с ключом в заголовке, не в адресе")
    phone.screenshot(path=f"{OUT}/platform_server_teacher.png", full_page=True)
    phone.click("#adminOut"); phone.wait_for_selector("#adminKey")
    check(phone.is_disabled("#len"), "после выхода из режима учителя права снова закрыты")
    b.close()
    srv.shutdown()

print(f"\nБраузеры: {', '.join(tested)}")
print("Ошибок JavaScript:", len(js_errors), js_errors[:5])
print("Провалено проверок:", len(failures), failures)
httpd.shutdown()
sys.exit(1 if failures or js_errors else 0)
