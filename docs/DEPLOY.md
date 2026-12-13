# Git, GitHub и сервер

Как выложить QazaqGeo Quest в GitHub и запустить на сервере, чтобы тренажёр открывался по ссылке
на любом телефоне, планшете и компьютере.

| Где запускать | Подходит для | Статистика | Цена |
|---|---|---|---|
| Свой ноутбук, `run.bat` | Защита курсовой, урок в классе (режим класса по Wi‑Fi) | сохраняется | бесплатно |
| **Render.com** (вариант А) | Постоянная ссылка https для преподавателя и одногруппников | бесплатный план — пропадает при засыпании и обновлении | бесплатно / 7,25 $ в месяц с диском |
| **Свой VPS / сервер колледжа** (вариант Б) | Постоянная работа с сохранением статистики | сохраняется | от ~3 $ в месяц |

## 1. Git и GitHub

Проект уже лежит в Git-репозитории (папка `.git` внутри архива) с готовой историей.

1. Установите Git: <https://git-scm.com/download/win> (в VS Code он тоже нужен).
2. Зарегистрируйтесь на <https://github.com> и создайте **пустой** репозиторий: кнопка **New**,
   имя `qazaqgeo-quest`, без README и .gitignore (они уже есть в проекте).
3. Один раз укажите своё имя и почту для коммитов (почта — та же, что в GitHub):
   ```
   git config --global user.name "Roman ..."
   git config --global user.email "ваша@почта"
   ```
4. В папке проекта (VS Code → Терминал):
   ```
   git commit --amend --reset-author --no-edit     # записать первый коммит на ваше имя
   git remote add origin https://github.com/ВАШ_ЛОГИН/qazaqgeo-quest.git
   git push -u origin main
   ```
   Git попросит войти в GitHub — откроется окно браузера.

Дальше после каждого изменения:
```
git add .
git commit -m "Что изменил"
git push
```

### Что GitHub делает сам (вкладка Actions)

- **tests** — при каждом `git push`: автотесты на Windows и Linux × Python 3.11, 3.12, 3.13;
  проверка в Chromium, Firefox и Safari (WebKit) на компьютере, планшете и телефонах; проверка стиля кода;
  сборка Docker-образа, его запуск и проверка прав учителя. Зелёная галочка — всё в порядке.
- **release** — когда вы ставите метку версии:
  ```
  git tag v1.8
  git push origin v1.8
  ```
  GitHub соберёт программу для Windows и Linux (Python не нужен), проверит, что она запускается,
  и выложит архивы на страницу **Releases** — их можно скачать и показать на защите.

## 2. Режим сервера

На сервере программа запускается так:
```
python main.py --server
```
- слушает порт из переменной `PORT` (по умолчанию 8000), адрес `--host` (по умолчанию `0.0.0.0`);
- браузер не открывает, пишет журнал запросов в консоль (его видно в панели хостинга);
- данные (`stats.db`, фото) хранит в папке из переменной `QAZAQGEO_HOME`;
- корректно останавливается по сигналу SIGTERM (так останавливают Docker и хостинги);
- проверка «сервер жив»: `GET /healthz`.

**Ключ учителя.** Сервер стоит за прокси, поэтому «компьютер учителя» по адресу не определить.
Права учителя — менять настройки, загружать фото, выгружать CSV всего класса, удалять профили — даёт
только ключ из переменной `QAZAQGEO_ADMIN_KEY`. Его вводят в «Настройках» → «Ключ учителя»; браузер
запоминает его и отправляет в заголовке `X-Admin-Key` (не в адресе страницы). Без переменной права учителя
недоступны никому. Придумать надёжный ключ:
```
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

**Профили без паролей.** На сервере ученики не видят список имён (вводят своё), удалить профиль или сбросить
статистику может только учитель, профилей не больше 500. Попросите учеников входить под никами — имена
видны в рейтинге.

## 3. Вариант А: Render.com (облачный сайт по ссылке https)

Сайт проекта уже работает: **https://qazaqgeo-quest.onrender.com** (бесплатный план, с 13.12.2026,
UptimeRobot проверяет `/healthz` каждые 5 минут). Ниже — как он был создан.

### Первый запуск (один раз, ~10 минут)

1. Зайдите на <https://render.com> → **Get Started** → **GitHub** (войти через аккаунт GitHub `romakaz-tama`).
2. Render попросит доступ к репозиториям: выберите **Only select repositories** → `qazaqgeo-quest` → **Install**.
   Репозиторий приватный — без этого шага Render его не увидит.
3. В панели Render: **New +** → **Blueprint** → репозиторий `qazaqgeo-quest` → имя, например `qazaqgeo`
   → **Apply** (Deploy Blueprint). Render прочитает `render.yaml` и соберёт образ из `Dockerfile`.
4. Через 3–5 минут в **Events** появится *Deploy live*, а вверху страницы сервиса — адрес вида
   `https://qazaqgeo-quest.onrender.com` (если имя занято, Render добавит буквы). Это и есть сайт.
5. Ключ учителя Render придумал сам: сервис → **Environment** → `QAZAQGEO_ADMIN_KEY` → значок глаза.
   Скопируйте его и введите на сайте: **Настройки → Ключ учителя**. Ключ никому не показывайте.
6. Проверка: откройте `https://…onrender.com/healthz` — должно быть `"ok": true` и `"storage": "ok"`.
   В **Logs** при первом запуске видно «Скачиваю недостающие фото в фоне: 96» — через 1–2 минуты
   у карточек и в «Угадай по фото» появятся фотографии.

Дальше каждый `git push` в ветку `main` (и каждый влитый PR) сам обновляет сайт: Render пересобирает образ,
а старая версия работает, пока новая не пройдёт проверку `/healthz`.

### Бесплатный план и сохранение статистики

| План | Цена | Засыпает | Статистика и профили |
|---|---|---|---|
| **Free** (по умолчанию в `render.yaml`) | 0 $ | через 15 минут без посетителей, просыпается ~1 минуту | пропадают при засыпании, перезапуске и каждом обновлении |
| **Starter** (`0.5c-512mb`) + диск 1 ГБ | 7 $ + 0,25 $ в месяц | никогда | сохраняются |

Фото на бесплатном плане тоже стираются, но программа сама скачивает их заново при каждом запуске.

**Чтобы статистика сохранялась** (нужна банковская карта в Render, оплата по дням — можно отключить
после защиты):
1. Сервис → **Settings** → **Instance Type** → **Starter** (512 МБ) → **Save**.
2. Сервис → **Disks** → **Add Disk**: Name `qazaqgeo-data`, Mount Path `/data`, Size `1` GB → **Save**.
3. После перезапуска проверьте `/healthz`: `"storage": "ok"`. Если там `"temporary"` — программа не может
   писать на диск (в **Logs** будет «ВНИМАНИЕ: в папку /data нельзя записывать»): напишите об этом в проект.
4. Чтобы Blueprint не вернул бесплатный план, в `render.yaml` замените `plan: free` на `plan: 0.5c-512mb`
   и раскомментируйте блок `disk`.

**Бесплатно, но чтобы сайт не засыпал:** зарегистрируйтесь на <https://uptimerobot.com> → **New monitor** →
HTTP(s), URL `https://…onrender.com/healthz`, интервал 5 минут. Сайт будет всегда открываться сразу,
а статистика проживёт до следующего обновления (push в `main`) или перезапуска Render. 750 бесплатных часов
в месяц хватает на один круглосуточный сервис.

**Перед защитой** в любом случае откройте сайт за 2–3 минуты до начала и не вливайте изменения в `main`
в день защиты: обновление на бесплатном плане сотрёт статистику.

### Переменные окружения (сервис → Environment)

| Переменная | Что делает |
|---|---|
| `QAZAQGEO_ADMIN_KEY` | ключ учителя (Render создаёт сам) |
| `QAZAQGEO_HOME` | папка данных, `/data` |
| `QAZAQGEO_AUTO_PHOTOS` | `1` (по умолчанию) — докачивать 96 основных фото при запуске; `all` — ещё ~900 фото расширенной базы (дольше); `0` — не качать |
| `QAZAQGEO_PUBLIC_URL` | не нужна: адрес Render программа узнаёт сама (`RENDER_EXTERNAL_URL`) |

https Render включает сам (сертификат бесплатный), адрес `http://` перенаправляется на `https://`.
Программа видит заголовок `X-Forwarded-Proto: https` и просит браузер открывать сайт только по https (HSTS).

## 4. Вариант Б: свой сервер (VPS, сервер колледжа)

Подойдёт любой Linux-сервер (Ubuntu 22.04/24.04) с 512 МБ памяти. Нужен домен или хотя бы IP-адрес.

### Б1. С Docker (рекомендуется)

```
sudo apt install -y docker.io docker-compose-v2 git
git clone https://github.com/ВАШ_ЛОГИН/qazaqgeo-quest.git
cd qazaqgeo-quest
cp deploy/.env.example .env
nano .env                         # впишите QAZAQGEO_ADMIN_KEY и адрес
sudo docker compose up -d --build
curl http://127.0.0.1:8000/healthz
```
Готово: `http://IP-сервера:8000`. Статистика хранится в томе Docker `qazaqgeo-data` и переживает обновления.
Обновить: `git pull && sudo docker compose up -d --build`.
Резервная копия: `sudo docker cp qazaqgeo:/data/stats.db ./stats-backup.db`.

### Б2. Без Docker (systemd)

```
sudo apt install -y python3 git nginx
sudo useradd --system --home /opt/qazaqgeo qazaqgeo
sudo git clone https://github.com/ВАШ_ЛОГИН/qazaqgeo-quest.git /opt/qazaqgeo
sudo chown -R qazaqgeo: /opt/qazaqgeo
sudo cp /opt/qazaqgeo/deploy/.env.example /etc/qazaqgeo.env && sudo nano /etc/qazaqgeo.env
sudo chmod 600 /etc/qazaqgeo.env
sudo cp /opt/qazaqgeo/deploy/qazaqgeo.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now qazaqgeo
systemctl status qazaqgeo
```
Обновить: `sudo sh /opt/qazaqgeo/deploy/update.sh`. Данные — в `/var/lib/qazaqgeo`.

### https через nginx (для обоих вариантов)

Без https телефоны не дадут установить тренажёр как приложение. Нужен домен, указывающий на сервер.
```
sudo apt install -y nginx certbot python3-certbot-nginx
sudo cp deploy/nginx.conf /etc/nginx/sites-available/qazaqgeo    # замените geo.example.kz на свой домен
sudo ln -s /etc/nginx/sites-available/qazaqgeo /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d ваш.домен
```
С Docker поставьте в `.env` `QAZAQGEO_BIND=127.0.0.1:8000`, чтобы порт 8000 был закрыт снаружи.

## 5. Установка на телефон и компьютер (PWA)

Когда тренажёр открыт по **https** (Render, свой домен) или на этом же компьютере (`127.0.0.1`),
браузер позволяет установить его как приложение — со значком на рабочем столе и без адресной строки:

- **Android (Chrome)** и **Windows / macOS / ChromeOS (Chrome, Edge)**: кнопка «📲 Установить приложение»
  в главном меню или в «Настройках» (или значок установки в адресной строке).
- **iPhone / iPad (Safari)**: «Поделиться» → «На экран „Домой“» (в программе есть кнопка-подсказка).

В режиме класса по Wi‑Fi (`http://192.168…`) установка недоступна — так браузеры защищают
пользователей: просто откройте адрес в браузере.

## 6. Проверка у себя (без сервера)

```
set QAZAQGEO_ADMIN_KEY=проверка          (macOS/Linux: export QAZAQGEO_ADMIN_KEY=проверка)
python main.py --server --port 8000
```
и откройте <http://127.0.0.1:8000> — программа ведёт себя так же, как на сервере.
С Docker Desktop: `docker compose up --build` (после `copy deploy\.env.example .env`).
