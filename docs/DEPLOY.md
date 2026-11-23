# Git, GitHub и сервер

Как выложить QazaqGeo Quest в GitHub и запустить на сервере, чтобы тренажёр открывался по ссылке
на любом телефоне, планшете и компьютере.

| Где запускать | Подходит для | Статистика | Цена |
|---|---|---|---|
| Свой ноутбук, `run.bat` | Защита курсовой, урок в классе (режим класса по Wi‑Fi) | сохраняется | бесплатно |
| **Render.com** (вариант А) | Постоянная ссылка для преподавателя и одногруппников | бесплатный план — пропадает при засыпании | бесплатно / от 7 $ в месяц с диском |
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

- **tests** — при каждом `git push`: автотесты на Windows, macOS, Linux × Python 3.11, 3.12, 3.13;
  проверка в Chromium, Firefox и Safari (WebKit) на компьютере, планшете и телефонах; проверка стиля кода;
  сборка Docker-образа, его запуск и проверка прав учителя. Зелёная галочка — всё в порядке.
- **release** — когда вы ставите метку версии:
  ```
  git tag v1.6
  git push origin v1.6
  ```
  GitHub соберёт программу для Windows, macOS и Linux (Python не нужен), проверит, что она запускается,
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

## 3. Вариант А: Render.com (бесплатно, проще всего)

1. Выложите проект в GitHub (раздел 1).
2. Зарегистрируйтесь на <https://render.com> через аккаунт GitHub.
3. **New → Blueprint** → выберите репозиторий `qazaqgeo-quest` → **Apply**.
   Render прочитает `render.yaml`, соберёт образ из `Dockerfile` и через 3–5 минут даст адрес вида
   `https://qazaqgeo-quest.onrender.com`.
4. Ключ учителя Render придумал сам: **Dashboard → qazaqgeo-quest → Environment → QAZAQGEO_ADMIN_KEY**
   (кнопка с глазом показывает значение).
5. Каждый `git push` в ветку `main` обновляет сайт автоматически.

Ограничения бесплатного плана: сервис **засыпает через 15 минут** без посетителей (первое открытие потом
~1 минута) и **диск временный** — статистика пропадает при засыпании и обновлении. Перед показом откройте
сайт заранее. Чтобы статистика сохранялась, выберите план Starter и раскомментируйте блок `disk` в `render.yaml`.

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
