# Ресурсы проекта

## Сведения о регионах и объектах

| Ресурс | Для чего |
|---|---|
| Бюро национальной статистики — https://stat.gov.kz/ | Площадь, население, административное деление |
| Официальный туристский портал — https://kazakhstan.travel/ | Описания достопримечательностей, фото (с разрешения) |
| Сайты акиматов областей (gov.kz → «Местные исполнительные органы») — https://www.gov.kz/ | Проверка центров и сведений о регионах |
| Список всемирного наследия ЮНЕСКО по Казахстану — https://whc.unesco.org/en/statesparties/kz | Объекты ЮНЕСКО, даты включения |
| Wikidata — https://www.wikidata.org/ | Точные координаты объектов (свойство P625); расширенная база мест — 9 516 объектов (лицензия CC0, можно использовать без ограничений) |
| Русская Википедия — https://ru.wikipedia.org/ | Первые предложения статей для карточек расширенной базы (CC BY-SA 4.0: в карточке указана ссылка на статью и лицензия) |
| Wikidata Query Service — https://query.wikidata.org/ | Запросы SPARQL для выгрузки мест (`core/wikidata.py`) |
| Комитет лесного хозяйства и животного мира МЭПР РК | Заповедники и национальные парки |
| Учебники «География Казахстана» (8–9 кл.) и «История Казахстана» | Ссылки в главе 1, формулировки вопросов |

## Границы областей (уже в проекте)

Файл `data/kazakhstan_regions.geojson` содержит границы всех 17 областей и 3 городов по делению 2022 года.

| Что | Как получено |
|---|---|
| Источник | OpenStreetMap, отношения `admin_level=4` с кодами ISO 3166-2 `KZ-*` (найдены через Overpass API) |
| Геометрия | Nominatim `lookup` с `polygon_threshold` 0,01° для областей и 0,002° для городов (≈1 км и ≈200 м) |
| Формат | GeoJSON, свойство `id` = id региона из `regions.json`; ~5 300 точек, 75 КБ |
| Лицензия | ODbL 1.0 — подпись «© OpenStreetMap contributors» выводится на карте |
| Проверка | `tools/validate_data.py` и тест `test_objects_inside_their_region`: все объекты лежат в своих регионах |

Особенность данных: у областей нет «дырок» под города (Астана внутри Акмолинской и т. п.), поэтому города
рисуются поверх областей, а при поиске региона по точке города проверяются первыми.
Если файл удалить, программа покажет запасную схематичную карту по полю `tile` из `regions.json`.

Другие источники границ: geoBoundaries (ADM1, **до 2022 г. — 16 единиц, без Абай, Жетісу, Ұлытау**),
GADM (некоммерческая лицензия), упрощение полигонов — mapshaper.org.

## Фотографии (уже в проекте)

`data/photos.json` — 93 фото с Wikimedia Commons: имя файла, автор, лицензия (CC0, CC BY, CC BY-SA,
общественное достояние), ссылка на страницу. Фото подобраны по статьям Википедии и поиску Commons,
каждая ссылка проверена 15.11.2026. Скачиваются программой через `Special:FilePath?width=960`.

Сейчас (13.12.2026) фото есть у всех 104 объектов: 98 с Wikimedia Commons и 6 с Google Maps.

**Фото с Google Maps** (Тенгиз, Карачаганак, Жанажол, мавзолей Кобланды-батыра, музей в Аркалыке, комплекс «Ғалам»).
Свободных фото этих мест не нашлось ни на Commons, ни на Flickr/Openverse. По решению автора проекта взяты фото,
которые пользователи выложили на Google Maps; права на них принадлежат авторам (в `photos.json`: `"license": "© автор"`,
`"site": "Google Maps"`, ссылка на место). Это не свободная лицензия: если автор попросит, фото нужно убрать.
Файлы уменьшены до 600 пикселей и лежат в `data/photos/` (`"bundled": true`), программа копирует их в `images/`
при запуске без интернета (`core/photos.py`, `install_bundled`).

| Объект | Автор фото |
|---|---|
| Месторождение Тенгиз | Айболат Омаров |
| Карачаганак (перерабатывающий комплекс) | yuriy gordok |
| Жанажол (газоперерабатывающий комплекс) | Erken Bekeev |
| Мавзолей Кобланды-батыра | Мейрамбек Амангелдіұлы |
| Музей в Аркалыке (спускаемый аппарат у музея) | Askar kelbatyrov |
| Комплекс «Ғалам», Астана | Gerhard Hellinger |

## Техническая документация

| Ресурс | Ссылка |
|---|---|
| Python | https://docs.python.org/3/ |
| http.server | https://docs.python.org/3/library/http.server.html |
| MDN: SVG, fetch, CSS | https://developer.mozilla.org/ |
| Playwright для Python (проверка в браузере) | https://playwright.dev/python/ |
| sqlite3 | https://docs.python.org/3/library/sqlite3.html |
| SQLite | https://www.sqlite.org/docs.html |
| unittest | https://docs.python.org/3/library/unittest.html |
| Pillow (только для картинок-заглушек в проверке) | https://pillow.readthedocs.io/ |
| PyInstaller (сборка .exe) | https://pyinstaller.org/ |
| GeoJSON (RFC 7946) | https://datatracker.ietf.org/doc/html/rfc7946 |

Сборка .exe перед защитой:
```
pip install pyinstaller
pyinstaller --noconsole --onedir --add-data "data;data" --add-data "images;images" --name QazaqGeo main.py
```
(на macOS/Linux вместо `;` используется `:`). Статистика `stats.db` создаётся рядом с программой.

## Для главы 1.3 (геймификация)

- Kapp K. M. *The Gamification of Learning and Instruction* (2012) — классическая книга о геймификации.
- Работы по интервальному повторению (кривая забывания Эббингауза) — обоснование режима «Работа над ошибками».
- Аналоги для сравнения: Seterra (seterra.com), GeoGuessr, Kahoot!, Quizlet.

## Оформление списка источников

По ГОСТ 7.1 / 7.0.100 (уточните у руководителя). Пример для сайта:
`Бюро национальной статистики Агентства по стратегическому планированию и реформам РК [Электронный ресурс]. — URL: https://stat.gov.kz/ (дата обращения: 15.01.2027).`

## Развёртывание и кроссплатформенность (v1.6)

| Ресурс | Для чего |
|---|---|
| Git — https://git-scm.com/book/ru/v2 | Книга Pro Git на русском: коммиты, ветки, GitHub |
| GitHub Actions — https://docs.github.com/actions | Автоматические проверки и сборка по push и меткам версий |
| Docker — https://docs.docker.com/get-started/ | Контейнер: одинаковый запуск на любом сервере |
| Render — https://render.com/docs/blueprint-spec | Описание `render.yaml` (Blueprint) |
| MDN: Progressive Web Apps — https://developer.mozilla.org/ru/docs/Web/Progressive_web_apps | Manifest, service worker, установка на телефон |
| Let's Encrypt / Certbot — https://certbot.eff.org/ | Бесплатный сертификат https для своего домена |
| Python `hmac.compare_digest` — https://docs.python.org/3/library/hmac.html | Безопасное сравнение ключа учителя |
