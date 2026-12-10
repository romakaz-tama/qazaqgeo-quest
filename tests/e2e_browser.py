"""Сквозная проверка в настоящем браузере (Chromium) с сохранением скриншотов.

Нужен Playwright (только для разработчика, программе он не нужен):
    pip install playwright && python -m playwright install chromium
Запуск:
    python tests/e2e_browser.py            # скриншоты в docs/screenshots

Скрипт запускает сервер во временной папке (своя база, фото-заглушки вместо
настоящих, чтобы не нужен был интернет) и проходит все разделы как пользователь.
"""
import io
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from core import config  # noqa: E402

WORK = Path(tempfile.mkdtemp())
config.IMAGES_DIR = WORK / "images"
config.DB_PATH = WORK / "stats.db"
config.IMAGES_DIR.mkdir()

from core.data_repository import DataRepository  # noqa: E402
from core.photos import PhotoDownloader  # noqa: E402
from core.stats_store import StatsStore  # noqa: E402
from web.server import serve_in_background  # noqa: E402
from web.service import Service  # noqa: E402


def fake_fetch(url):
    """Картинка-заглушка вместо загрузки из интернета."""
    time.sleep(0.02)
    im = Image.new("RGB", (960, 600), (120, 170, 190))
    d = ImageDraw.Draw(im)
    for i in range(0, 960, 40):
        d.line([(i, 600), (i + 300, 250)], fill=(200, 215, 170), width=18)
    d.ellipse([700, 60, 820, 180], fill=(242, 183, 5))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


repo = DataRepository(config.DATA_DIR, config.IMAGES_DIR).load()
service = Service(repo, StatsStore(config.DB_PATH), config.IMAGES_DIR,
                  downloader_factory=lambda c, f: PhotoDownloader(c, f, fetch=fake_fetch))
httpd, BASE = serve_in_background(service)
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
errors = []


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png")


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1366, "height": 860})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.goto(BASE); page.wait_for_selector("#playerName")
    page.click("button[type=submit]"); page.wait_for_selector("#loginError:has-text('Введите')")
    shot(page, "01_login_error")
    page.fill("#playerName", "Аружан"); page.click("button[type=submit]")
    page.wait_for_selector(".hero"); shot(page, "02_menu")
    # фото
    page.click("a.btn[href='#/settings']"); page.wait_for_selector("#dl")
    page.click("#dl"); page.wait_for_selector("#dl:has-text('Все фото загружены')", timeout=20000)
    shot(page, "03_settings")
    # карта
    page.click(".topnav a[href='#/map']"); page.wait_for_selector(".map-wrap svg")
    page.click(".region[data-id='mangystau']", position={"x": 60, "y": 60}); page.wait_for_selector("#info h2:has-text('Мангистауская')")
    shot(page, "04_map_region")
    # рядом точка ясеневой рощи, поэтому событие отправляем точно на маркер каньона
    page.locator(".place-dot[data-place='charyn']").dispatch_event("click"); page.wait_for_selector("#info h2:has-text('Чарынский')")
    shot(page, "05_map_place")
    box = page.locator(".map-wrap svg").bounding_box()
    page.mouse.move(box["x"] + box["width"] * .75, box["y"] + box["height"] * .8)
    for _ in range(4): page.mouse.wheel(0, -300); time.sleep(.1)
    shot(page, "06_map_zoom")
    page.select_option("#layer", "main:history"); n = page.locator(".place-dot").count()
    assert n == page.evaluate("state.boot.places.filter(p=>p.category==='history').length") and n > 5, n
    # расширенная база: тысячи сёл на карте, карточка места из Wikidata
    page.select_option("#layer", "villages:")
    page.wait_for_function("document.querySelectorAll('.place-dot').length > 5000", timeout=20000)
    assert page.locator(".map-wrap.dense").count() == 1
    shot(page, "06b_map_villages")
    page.select_option("#layer", "extra:nature")
    page.wait_for_function("document.querySelectorAll('.place-dot').length > 300", timeout=20000)
    page.locator(".place-dot[data-place^='wd_']").first.dispatch_event("click")
    page.wait_for_selector("#info .source-note")
    page.select_option("#layer", "none:"); assert page.locator(".place-dot").count() == 0
    # справочник
    page.click(".topnav a[href='#/reference']"); page.fill("#q", "озеро"); time.sleep(.5)
    page.locator(".ref-item").first.click(); page.wait_for_selector("#info h2")
    shot(page, "07_reference")
    page.fill("#q", "qwerty"); page.wait_for_selector(".empty")
    # справочник по всем местам: «Пик Пржевальского» есть только в расширенной базе
    page.fill("#q", "Пржевальского"); page.select_option("#scope", "all")
    page.wait_for_selector(".ref-item:has-text('Пик Пржевальского')")
    page.locator(".ref-item:has-text('Пик Пржевальского')").first.click(); page.wait_for_selector("#info .facts")
    shot(page, "07c_reference_all")
    page.select_option("#scope", "main")
    # викторина: всё вперемешку
    def play(start, name, answer_map=None):
        start()
        page.wait_for_selector(".question")
        first = True
        while True:
            if page.locator(".options").count():
                page.keyboard.press("1") if first else page.locator(".option").nth(1).click()
            else:
                page.wait_for_selector(".map-wrap .region")
                page.locator(".map-wrap .region").nth(5).click(force=True)
            page.wait_for_selector("#next")
            if first: shot(page, f"{name}_feedback"); first = False
            label = page.inner_text("#next")
            page.keyboard.press("Enter")
            if "Результаты" in label: break
            page.wait_for_selector(".question")
        page.wait_for_selector(".result-hero"); shot(page, f"{name}_results")
    def begin(mode, **chips):
        """Открыть игру из меню: в окне настройки выбрать варианты и нажать «Начать»."""
        page.goto(BASE + "#/menu"); page.wait_for_selector(f"[data-mode={mode}]"); page.click(f"[data-mode={mode}]")
        page.wait_for_selector(".setup")
        for name, value in chips.items():
            page.click(f".chip:has(input[name={name}][value='{value}'])")
    # перед игрой — выбор числа вопросов и времени
    begin("mixed", count=20, min=5, ext=1); shot(page, "07b_game_setup")
    page.click(".modal-actions .btn.primary"); page.wait_for_selector(".question")
    assert "/20" in page.inner_text(".hud-count"), "выбрано 20 вопросов"
    assert page.locator(".hud-track i").count() == 20, "в полосе прогресса — по отрезку на вопрос"
    assert page.locator("#timer").count() == 1, "выбрано ограничение 5 минут — виден таймер"
    assert page.locator(".ai-chip").count() == 1, "подсказка нейросети в карточке вопроса"
    shot(page, "08_quiz_question")
    # ответ: отрезок прогресса окрашивается, баллы и серия обновляются в HUD
    page.locator(".option").first.click(); page.wait_for_selector(".feedback")
    assert page.locator(".hud-track i.ok, .hud-track i.bad").count() == 1
    shot(page, "08b_quiz_feedback")
    page.click("#stop"); page.click(".modal-actions .btn.danger"); page.wait_for_selector(".result-hero")
    play(lambda: (begin("map", ext=1), page.click(".modal-actions .btn.primary")), "09_map_quiz")
    play(lambda: (begin("photo"), page.click(".modal-actions .btn.primary")), "10_photo_quiz")
    # путешествие: 5 остановок × 3 задания, на карте — линия пройденного маршрута
    page.goto(BASE + "#/menu"); page.wait_for_selector("[data-mode=travel]"); page.click("[data-mode=travel]")
    page.wait_for_selector(".travel-bar"); shot(page, "10a_travel_question")
    assert "/15" in page.inner_text(".hud-count"), "в путешествии 15 заданий"
    route_shot = False
    while True:
        page.wait_for_selector(".question")
        if page.locator(".options").count():
            page.locator(".option").first.click()
        else:
            page.wait_for_selector(".map-wrap .region")
            if not route_shot and page.locator(".route-stop").count() >= 2:
                shot(page, "10b_travel_map"); route_shot = True
            page.locator(".map-wrap .region").nth(3).click(force=True)
        page.wait_for_selector("#next")
        label = page.inner_text("#next")
        page.keyboard.press("Enter")
        if "Результаты" in label: break
    page.wait_for_selector("#routeMap .route-stop")
    assert page.locator("#routeMap .route-stop").count() == 5, "на итоговой карте 5 остановок"
    page.locator("#routeMap").scroll_into_view_if_needed(); shot(page, "10c_travel_results")
    assert route_shot, "на карте во время игры видна линия маршрута"
    # ежедневный челлендж без ошибок → кнопка «Получить грамоту» (ответы подсказывает сам сервер теста)
    page.goto(BASE + "#/menu"); page.wait_for_selector("[data-mode=daily]"); page.click("[data-mode=daily]")
    while True:
        page.wait_for_selector(".question .options")
        live = next(g for g in service.games.values() if not g["session"].finished)
        answer = live["session"].current_question.answer
        page.evaluate("a => [...document.querySelectorAll('.option')].find(b => b.dataset.value === a).click()", answer)
        page.wait_for_selector("#next")
        label = page.inner_text("#next")
        page.keyboard.press("Enter")
        if "Результаты" in label: break
    page.wait_for_selector("#cert"); page.click("#cert"); page.wait_for_selector(".cert-img")
    time.sleep(0.3); shot(page, "10d_certificate")
    page.keyboard.press("Escape")
    # тема
    begin("category", cat="history"); page.click(".modal-actions .btn.primary")
    page.wait_for_selector(".question .meta:has-text('История')"); shot(page, "11_category")
    # дуэль: ошибка, затем игра
    begin("duel")
    page.fill("#p2", "аружан"); page.click(".modal-actions .btn.primary"); page.wait_for_selector(".modal .error-text:has-text('различаться')")
    shot(page, "12_duel_error"); page.click(".modal-actions .btn"); page.wait_for_selector("#p2")
    page.fill("#p2", "Нурлан"); page.click(".modal-actions .btn.primary")
    page.wait_for_selector(".hud-player.turn"); shot(page, "13_duel")
    page.click("#stop"); page.click(".modal-actions .btn.danger"); page.wait_for_selector(".result-hero")
    # на время: минимальная длительность — 1 минута
    begin("timed", sec=60); page.click(".modal-actions .btn.primary"); page.wait_for_selector("#timer")
    page.locator(".option").first.click(); time.sleep(1.3); shot(page, "14_timed")
    page.wait_for_selector(".result-hero", timeout=80000); shot(page, "15_timed_results")
    # статистика
    page.goto(BASE + "#/stats"); page.wait_for_selector(".kpis"); shot(page, "16_stats")
    # нейросеть: после нескольких игр (больше 30 ответов) — карта знаний и точность прогноза
    page.click("[data-tab=ai]"); page.wait_for_selector("#kmap svg .region[style*='fill']", timeout=15000)
    assert page.locator(".bar-row").count() >= 3, "видно, на что сеть обращает внимание"
    shot(page, "16b_ai_knowledge")
    page.click("[data-tab=board]"); page.wait_for_selector("#board table"); shot(page, "17_leaderboard")
    page.click("[data-tab=history]"); page.wait_for_selector(".table")
    # смена игрока
    page.goto(BASE + "#/login"); page.wait_for_selector(".profile-btn"); shot(page, "18_profiles")
    page.keyboard.press("F1"); page.wait_for_selector(".modal:not([hidden])"); shot(page, "19_help"); page.keyboard.press("Escape")
    # узкий экран
    # PWA: на localhost браузер регистрирует service worker — программу можно установить как приложение
    reg = page.evaluate("""async () => { const r = await navigator.serviceWorker.ready;
      const m = await (await fetch(document.querySelector('link[rel=manifest]').href)).json();
      return { scope: r.scope, name: m.short_name, icons: m.icons.length }; }""")
    assert reg["scope"].endswith("/") and reg["name"] == "QazaqGeo" and reg["icons"] >= 3, reg
    m = b.new_page(viewport={"width": 390, "height": 844}); m.goto(BASE + "#/menu"); m.wait_for_selector(".hero"); m.screenshot(path=f"{OUT}/20_mobile.png")
    # HUD на телефоне: компактная панель, кнопка «✕» вместо «Завершить»
    m.click("[data-mode=mixed]"); m.wait_for_selector(".setup"); m.click(".modal-actions .btn.primary"); m.wait_for_selector(".hud")
    assert m.locator(".hud-stop .icon-only").is_visible() and not m.locator(".hud-stop .mouse-wide").is_visible()
    hud = m.locator(".hud").bounding_box(); assert hud["width"] >= 380, hud
    m.locator(".option").first.click(); m.wait_for_selector(".feedback"); m.screenshot(path=f"{OUT}/21_mobile_hud.png")
    # Казахский язык интерфейса: кнопка «ҚАЗ» в шапке переводит все экраны, выбор запоминается
    k = b.new_page(viewport={"width": 1366, "height": 860})
    k.on("pageerror", lambda e: errors.append(str(e)))
    k.goto(BASE + "#/menu"); k.wait_for_selector(".hero")
    k.click("#langBtn"); k.wait_for_selector(".menu-section h2:has-text('Викториналар')")
    assert k.evaluate("document.documentElement.lang") == "kk"
    assert k.locator(".topnav a[href='#/settings']").inner_text() == "Баптаулар"
    assert k.locator("#langBtn").inner_text() == "РУС"
    shot(k, "22_kk_menu")
    k.click("[data-mode=category]"); k.wait_for_selector("#modalTitle:has-text('Тақырып бойынша')")
    assert "Табиғат" in k.locator(".setup").inner_text()          # темы перевёл Python (заголовок X-Lang)
    k.click(".modal-actions .btn.primary"); k.wait_for_selector(".hud-label:has-text('Ұпай')")
    k.locator(".option").first.click(); k.wait_for_selector(".feedback")
    assert any(w in k.locator(".feedback").inner_text() for w in ("Дұрыс!", "Қате.")), "ответ проверил Python"
    shot(k, "23_kk_quiz")
    k.goto(BASE + "#/map"); k.wait_for_selector(".map-wrap svg")
    k.click(".region[data-id='mangystau']", position={"x": 60, "y": 60}); k.wait_for_selector("#info .facts:has-text('Орталығы')")
    shot(k, "24_kk_map")
    k.goto(BASE + "#/settings"); k.wait_for_selector("h1:has-text('Баптаулар')"); shot(k, "25_kk_settings")
    k.reload(); k.wait_for_selector("h1:has-text('Баптаулар')")            # язык сохранился после перезагрузки
    k.click(".lang-switch input[value=ru] + span"); k.wait_for_selector("h1:has-text('Настройки')")
    assert k.locator("#langBtn").inner_text() == "ҚАЗ"
    k.close()
    # Профиль ученика (v1.8): аватар, группа, уровень; чип в шапке ведёт в профиль
    page.goto(BASE + "#/menu"); page.wait_for_selector(".hero")
    page.click("#playerChip"); page.wait_for_selector(".profile-hero")
    page.click(".ava-pick:nth-child(3) span"); page.fill("#profGroup", "П24-3Г"); page.click("#profForm button[type=submit]")
    page.wait_for_selector(".profile-hero .ava.big.emoji"); page.wait_for_selector(".profile-hero:has-text('П24-3Г')")
    assert page.locator("#playerChip .ava.emoji").count() == 1, "аватар в шапке"
    shot(page, "26_profile")
    # Панель учителя: весь класс, карточка ученика, база данных
    assert page.locator("#teacherLink").is_visible()
    page.click("#teacherLink"); page.wait_for_selector("#admTable tbody tr")
    assert page.locator(".db-card:has-text('v3')").count() == 1
    shot(page, "27_teacher")
    page.locator("[data-open]").first.click(); page.wait_for_selector(".modal:not([hidden]) .student-head")
    shot(page, "28_teacher_student"); page.keyboard.press("Escape")
    page.click("#backupNow"); page.wait_for_selector(".toast")
    # Тёмная тема: выбирается в настройках и запоминается
    page.goto(BASE + "#/settings"); page.wait_for_selector(".theme-choice")
    page.click(".theme-choice input[value=dark] + span")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    shot(page, "29_dark_settings")
    page.goto(BASE + "#/map"); page.wait_for_selector(".map-wrap svg")
    page.click(".region[data-id='almaty_region']", position={"x": 60, "y": 60}); page.wait_for_selector("#info h2")
    shot(page, "30_dark_map")
    page.goto(BASE + "#/menu"); page.reload(); page.wait_for_selector(".hero"); shot(page, "31_dark_menu")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.goto(BASE + "#/settings"); page.wait_for_selector(".theme-choice")
    page.click(".theme-choice input[value=light] + span")
    # CSV
    with page.expect_download() as d:
        page.goto(BASE + "#/settings"); page.wait_for_selector("[data-csv='1']"); page.click("[data-csv='1']")
    csv = open(d.value.path(), encoding="utf-8-sig").read().splitlines()
    print("CSV:", len(csv) - 1, "игр;", csv[0])
    b.close()

# Два ответа 400 ожидаемы: намеренно пустое имя и одинаковые имена в дуэли
bad = [e for e in errors if "400" not in e]
print("Ошибок JavaScript:", len(bad), bad)
httpd.shutdown()
sys.exit(1 if bad else 0)
