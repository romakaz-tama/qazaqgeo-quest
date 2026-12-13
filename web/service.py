"""Прикладной слой: всё, что умеет программа, в виде методов, возвращающих словари.

HTTP-сервер (server.py) только принимает запросы и вызывает эти методы.
Поэтому весь сценарий игры можно проверить тестами без браузера.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
import urllib.parse
from typing import Optional

from core import config
from core.achievements import ACHIEVEMENTS, check_achievements
from core.data_repository import DataRepository
from core.map_svg import build_map, project_places
from core.models import CATEGORY_NAMES, KIND_MAP, Question
from core.neural import MIN_TRAINED, KnowledgeModel
from core.photos import PhotoDownloader, download_url, install_bundled
from core.geo import Projector
from core.journey import build_route, journey_questions, route_json, route_length_km
from core.map_svg import VIEW_H, VIEW_W
from core.question_generator import (MODE_CATEGORY, MODE_DAILY, MODE_DUEL, MODE_NAMES, MODE_REVIEW,
                                     MODE_TIMED, MODE_TRAVEL, QuestionGenerator)
from core.quiz_engine import InvalidAnswerError, QuizSession, SessionFinishedError
from core.stats_store import AVATARS, StatsStore


class ApiError(Exception):
    """Ошибка, которую нужно показать пользователю (HTTP 400)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Service:
    def __init__(self, repo: DataRepository, stats: StatsStore, images_dir=config.IMAGES_DIR,
                 downloader_factory=PhotoDownloader):
        self.repo = repo
        self.stats = stats
        self.images_dir = images_dir
        self.generator = QuestionGenerator(repo)
        self._id_salt = secrets.token_hex(8)      # для непрозрачных id вопросов (см. _question_dict)
        self._quiz_photos: dict[str, str] = {}    # ссылка на фото в викторине → id места
        self.games: dict[str, dict] = {}
        self.lock = threading.RLock()          # сервер может обрабатывать запросы параллельно
        self.downloader_factory = downloader_factory
        self.photo_job = {"running": False, "done": 0, "total": 0, "current": "", "report": None}
        if install_bundled(repo.photos, images_dir):     # фото из data/photos/ — сразу, без «Загрузить фото»
            repo.refresh_images()
        self._map = build_map(repo)
        # Режим класса (--lan): к программе подключаются телефоны и другие компьютеры
        self.lan = False
        self.lan_urls: list[str] = []
        self.client_local = True               # запрос от «хозяина» программы (учителя)?
        # Режим сервера (--server): программа в интернете или на сервере колледжа.
        # Все запросы приходят через прокси, поэтому «свой компьютер» по адресу не определить:
        # права учителя даёт только ключ QAZAQGEO_ADMIN_KEY (заголовок X-Admin-Key).
        self.server = False
        self.admin_key = ""
        self.public_url = ""
        last = stats.get_setting("last_player")
        if last and last in stats.players():
            stats.set_player(last)
        # Нейросеть: веса — в настройках базы, память об ответах — из таблицы answers
        self.brain = KnowledgeModel.from_dict(stats.get_setting("neural_model"))
        self.brain.remember(stats.answer_rows())
        self.ai_job = {"running": False, "fitted_on": self.brain.trained_on}
        self.ai_idle = threading.Event()        # «сеть сейчас не обучается»
        self.ai_idle.set()
        if not self.brain.ready and len(self.brain.memory.question_all) and \
                sum(c.total for c in self.brain.memory.question_all.values()) >= MIN_TRAINED:
            self.retrain(background=True)       # ответы есть, а сеть ещё не обучена

    # ---------- кто прислал запрос ----------
    def begin_request(self, player: str, local: bool, admin_key: str = ""):
        """Вызывается сервером перед каждым запросом (под блокировкой).

        Каждое устройство само помнит своего игрока и присылает имя в заголовке
        X-Player, поэтому на разных телефонах можно играть за разных людей.
        Без заголовка (первое открытие) на основном компьютере выбирается
        последний игрок, а в сети — никто: устройство покажет экран входа.
        """
        if self.server:
            # compare_digest сравнивает за одинаковое время — ключ нельзя подобрать по скорости ответа
            self.client_local = bool(self.admin_key) and hmac.compare_digest(
                admin_key.encode("utf-8"), self.admin_key.encode("utf-8"))
        else:
            self.client_local = local
        player = (player or "").strip()
        if player:
            self.stats.player = player if player in self.stats.players() else ""
        elif local and not self.lan:
            last = self.stats.get_setting("last_player")
            self.stats.player = last if last in self.stats.players() else ""
        else:
            self.stats.player = ""

    def require_host(self):
        if self.lan and not self.client_local:
            if self.server:
                raise ApiError("Это действие доступно только учителю: введите ключ учителя в «Настройках»", 403)
            raise ApiError("Это действие доступно только на компьютере, где запущена программа", 403)

    MAX_PLAYERS = 500           # защита сервера от бесконечного создания профилей
    MAX_GAMES = 300
    GAME_TTL = 6 * 3600         # незавершённая игра хранится 6 часов

    # ---------- общие сведения ----------
    def photo_url(self, place_id: str) -> Optional[str]:
        path = self.repo.photo_for(place_id)
        return f"/images/{path.name}" if path else None

    def quiz_photo_url(self, place_id: str) -> Optional[str]:
        if self.repo.photo_for(place_id) is None:
            return None
        token = hashlib.sha256((self._id_salt + "photo:" + place_id).encode()).hexdigest()[:16]
        with self.lock:
            self._quiz_photos[token] = place_id
        return f"/api/qphoto?t={token}"

    def quiz_photo_path(self, token: str):
        """Файл фото по ссылке из вопроса викторины (или None)."""
        place_id = self._quiz_photos.get(str(token))
        return self.repo.photo_for(place_id) if place_id else None

    def bootstrap(self) -> dict:
        hide = self.server and not self.client_local
        me = self.stats.player_info() if self.stats.player else None
        return {
            "app": {"name": config.APP_NAME, "version": config.APP_VERSION},
            "player": self.stats.player,
            "avatar": me["avatar"] if me else "",
            # аватары для экрана входа (на сервере — только учителю, как и список имён)
            "avatars": {} if hide else self.stats.avatars(),
            # на сервере в интернете список имён видит только учитель (имена учеников — личные данные)
            "players": [] if self.server and not self.client_local else self.stats.players(),
            "host": {"lan": self.lan, "server": self.server, "admin": bool(self.admin_key),
                     "is_host": self.client_local or not self.lan, "urls": self.lan_urls,
                     "public_url": self.public_url},
            "categories": CATEGORY_NAMES,
            "modes": MODE_NAMES,
            "settings": self.settings(),
            "regions": [self.region_dict(r.id, short=True) for r in self.repo.regions],
            "places": [self.place_dict(p.id, short=True) for p in self.repo.places],
            "counts": {"regions": len(self.repo.regions), "places": len(self.repo.places),
                       "questions": len(self.repo.questions), "photos": len(self.repo.photos),
                       # расширенная база мест (Wikidata): достопримечательности, города, районы, сёла
                       "extra": len(self.repo.extended()), "all": len(self.repo.all_places),
                       "extra_photos": len(self.repo.extra_photos),
                       "extra_by_group": {g: len(self.repo.extended((g,)))
                                          for g in ("notable", "town", "district", "village")}},
            "extra_meta": self.repo.extra_meta,
        }

    def map_data(self) -> dict:
        if self._map is None:
            raise ApiError("Файл границ data/kazakhstan_regions.geojson не найден", 404)
        return self._map

    def region_dict(self, region_id: str, short: bool = False) -> dict:
        r = self.repo.region(region_id)
        if r is None:
            raise ApiError("Регион не найден", 404)
        d = {"id": r.id, "name": r.name, "name_kk": r.name_kk, "type": r.type_label, "city": r.is_city,
             "center": r.center, "center_kk": r.center_kk}
        if not short:
            extra = [p for p in self.repo.extra if p.region_id == r.id]
            kinds = {}
            for p in extra:
                kinds[p.kind] = kinds.get(p.kind, 0) + 1
            d.update(area=r.area, description=r.description, nature=r.nature, economy=r.economy,
                     places=[self.place_dict(p.id, short=True) for p in self.repo.places_in(r.id)],
                     extra_total=len(extra),
                     extra_kinds=sorted(kinds.items(), key=lambda kv: -kv[1])[:12])
        return d

    def place_dict(self, place_id: str, short: bool = False) -> dict:
        p = self.repo.place(place_id)
        if p is None:
            raise ApiError("Объект не найден", 404)
        d = {"id": p.id, "name": p.name, "region_id": p.region_id, "category": p.category,
             "category_label": p.category_label, "kind": p.kind, "source": p.source, "group": p.group,
             "has_photo": self.repo.photo_for(p.id) is not None}
        if not short:
            if not p.is_main:
                d.update(name_kk=p.name_kk, summary=p.summary, facts=p.facts, qid=p.qid,
                         wikidata_url=f"https://www.wikidata.org/wiki/{p.qid}" if p.qid else None,
                         wiki_url=("https://ru.wikipedia.org/wiki/" + urllib.parse.quote(p.wiki.replace(" ", "_")))
                         if p.wiki else None)
            credit = self.repo.credit_for(p.id)
            region = self.repo.region(p.region_id)
            d.update(description=p.description, lat=p.lat, lon=p.lon, unesco=p.unesco,
                     region_name=region.name, photo=self.photo_url(p.id),
                     # Пока фото не скачано, браузер может показать его прямо с Commons (если есть интернет)
                     photo_remote=None if credit is None or credit.bundled else download_url(credit),
                     credit=None if credit is None else {"author": credit.author, "license": credit.license,
                                                         "source": credit.source, "site": credit.site})
        return d

    def credits(self) -> list:
        return sorted(({"name": self.repo.place(pid).name, "author": c.author, "license": c.license,
                        "source": c.source, "site": c.site} for pid, c in self.repo.photos.items()), key=lambda d: d["name"])

    SEARCH_LIMIT = 300

    def search(self, text: str = "", category: Optional[str] = None, region_id: Optional[str] = None,
               scope: str = "main") -> dict:
        """Возвращает {"items": [...], "total": N}; в списке не больше SEARCH_LIMIT мест."""
        text = (text or "")[:60]
        if category and category not in CATEGORY_NAMES:
            raise ApiError("Неизвестная тема")
        if region_id and self.repo.region(region_id) is None:
            raise ApiError("Неизвестный регион")
        if scope not in ("main", "all"):
            raise ApiError("Неизвестный раздел базы")
        found = self.repo.search(text, category, region_id, scope)
        return {"items": [self.place_dict(p.id, short=True) for p in found[:self.SEARCH_LIMIT]],
                "total": len(found)}

    LAYERS = ("main", "extra", "towns", "districts", "villages")

    def map_layer(self, layer: str, category: Optional[str] = None) -> list:
        """Точки для карты: [id, x, y, тема, название, регион]. Координаты считает Python."""
        if layer not in self.LAYERS:
            raise ApiError("Неизвестный слой карты")
        if category and category not in CATEGORY_NAMES:
            raise ApiError("Неизвестная тема")
        places = {"main": self.repo.places, "extra": self.repo.extended(("notable",)),
                  "towns": self.repo.extended(("town",)), "districts": self.repo.extended(("district",)),
                  "villages": self.repo.extended(("village",))}[layer]
        if category:
            places = [p for p in places if p.category == category]
        return project_places(places)

    # ---------- игроки и настройки ----------
    def require_player(self):
        if not self.stats.player:
            raise ApiError("Сначала войдите или создайте профиль", 401)

    def login(self, name: str) -> dict:
        if self.server and name.strip() not in self.stats.players() and \
                len(self.stats.players()) >= self.MAX_PLAYERS:
            raise ApiError("На сервере слишком много профилей. Попросите учителя удалить лишние", 403)
        try:
            self.stats.set_player(name, remember=self.client_local)
        except ValueError as e:
            raise ApiError(str(e))
        return {"player": self.stats.player,
                "players": [] if self.server and not self.client_local else self.stats.players()}

    def logout(self) -> dict:
        self.stats.player = ""
        if self.client_local:
            self.stats.set_setting("last_player", "")
        return {"player": ""}

    def delete_player(self) -> dict:
        self.require_player()
        if self.server:
            self.require_host()     # без паролей кто угодно мог бы удалить чужой профиль
        self.stats.delete_player(self.stats.player)
        self.brain.remember(self.stats.answer_rows())
        return self.logout()

    SETTING_RULES = {"quiz_length": config.QUIZ_LENGTH_CHOICES, "time_limit": config.TIME_LIMIT_CHOICES,
                     "timed_seconds": config.TIMED_CHOICES}

    def _choice(self, key: str, value=None) -> int:
        """Значение настройки из списка допустимых. Старые значения (например, 5 вопросов
        из прошлых версий) заменяются ближайшим допустимым — не меньше минимума."""
        allowed = self.SETTING_RULES[key]
        if value is None:
            value = self.stats.get_setting(key)
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = config.DEFAULT_SETTINGS[key]
        if value in allowed:
            return value
        return min(allowed, key=lambda a: (abs(a - value), -a))

    def settings(self) -> dict:
        data = {k: self._choice(k) for k in self.SETTING_RULES}
        data.update({k: bool(self.stats.get_setting(k)) for k in ("sound", "show_labels")})
        data["choices"] = {k: list(v) for k, v in self.SETTING_RULES.items()}
        data["min_questions"] = config.MIN_QUESTIONS
        return data

    def _validated(self, key: str, raw) -> int:
        allowed = self.SETTING_RULES[key]
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ApiError("Некорректное значение настройки")
        if value not in allowed:
            raise ApiError(f"Допустимые значения: {', '.join(map(str, allowed))}")
        return value

    def save_settings(self, data: dict) -> dict:
        self.require_host()
        for key in self.SETTING_RULES:
            if key in data:
                self.stats.set_setting(key, self._validated(key, data[key]))
        for key in ("sound", "show_labels"):
            if key in data:
                self.stats.set_setting(key, bool(data[key]))
        return self.settings()

    def region_viewed(self, region_id: str) -> dict:
        self.require_player()
        self.region_dict(region_id, short=True)          # проверка существования
        self.stats.mark_viewed(region_id)
        new = check_achievements(self.stats, len(self.repo.regions))
        return {"viewed": len(self.stats.viewed_regions()), "achievements": [self._ach(a) for a in new]}

    @staticmethod
    def _ach(a) -> dict:
        return {"code": a.code, "title": a.title, "description": a.description, "icon": a.icon}

    # ---------- игра ----------
    def _answer_text(self, question: Question, value: str) -> str:
        if question.kind == KIND_MAP:
            region = self.repo.region(value)
            return region.name if region else value
        return value

    def start_game(self, mode: str, category: Optional[str] = None, players: Optional[list] = None,
                   count=None, minutes=None, seconds=None, extended=False) -> dict:
        """count — число вопросов (не меньше 15), minutes — ограничение времени на игру
        (0 — без ограничения), seconds — длительность режима «На время».
        Если параметр не передан, берётся значение из «Настроек»."""
        self.require_player()
        if mode not in MODE_NAMES:
            raise ApiError("Неизвестный режим")
        if mode == MODE_CATEGORY and category not in CATEGORY_NAMES:
            raise ApiError("Выберите тему викторины")
        if mode == MODE_DUEL:
            if not isinstance(players, list) or len(players) != 2:
                raise ApiError("Для дуэли нужны имена двух игроков")
            try:
                players = [self.stats.validate_name(n) for n in players]
            except ValueError as e:
                raise ApiError(str(e))
            if players[0].casefold() == players[1].casefold():
                raise ApiError("Имена игроков должны различаться")
            for n in players:
                self.stats.add_player(n)
        else:
            players = [self.stats.player]

        length = self._choice("quiz_length") if count is None else self._validated("quiz_length", count)
        limit_min = self._choice("time_limit") if minutes is None else self._validated("time_limit", minutes)
        timed_sec = self._choice("timed_seconds") if seconds is None else self._validated("timed_seconds", seconds)

        rates = self.stats.region_error_rates()
        extended = bool(extended) and bool(self.repo.extra)   # задания по всем местам Казахстана
        me = self.stats.player
        advisor = (lambda qs: self.brain.weights_for(me, qs)) if self.brain.ready else None
        time_limit = limit_min * 60 or None
        travel = None
        if mode == MODE_TRAVEL:                      # 5 остановок × 3 задания, линия маршрута на карте
            route = build_route(self.repo, self.generator.rng)
            pairs = journey_questions(self.generator, route)
            questions = [q for _, q in pairs]
            travel = {"route": route_json(route, Projector(VIEW_W, VIEW_H, padding=12)),
                      "stops": [n for n, _ in pairs], "km": route_length_km(route)}
        elif mode == MODE_DAILY:                       # одинаковый для всех: 15 вопросов, без таймера
            questions, time_limit = self.generator.daily(), None
        elif mode == MODE_TIMED:                     # вопросов столько, сколько успеете
            questions, time_limit = self.generator.build(mode, 400, region_error_rates=rates,
                                                         extended=extended, advisor=advisor), timed_sec
        elif mode == MODE_DUEL:                      # поровну каждому игроку
            questions = self.generator.build(mode, length + length % 2, region_error_rates=rates,
                                             extended=extended)       # в дуэли — без подстройки под одного
        else:
            questions = self.generator.build(mode, length, category=category, region_error_rates=rates,
                                             extended=extended, advisor=advisor)
        if not questions:
            if mode == MODE_REVIEW:
                raise ApiError("Пока нет ошибок для повторения — сыграйте любую викторину.")
            raise ApiError("Для этого режима пока нет вопросов.")

        session = QuizSession(questions, mode, players=players, time_limit=time_limit,
                              answer_formatter=self._answer_text)
        game_id = secrets.token_hex(8)
        with self.lock:
            self.games = {gid: g for gid, g in self.games.items() if not g["session"].finished}
            self._prune_games()
            self.games[game_id] = {"created": time.monotonic(), "session": session, "category": category,
                                   "saved": None, "travel": travel,
                                   "owner": self.stats.player}
        return self.game_state(game_id)

    def _game(self, game_id: str) -> dict:
        game = self.games.get(game_id)
        if game is None:
            raise ApiError("Игра не найдена — начните заново", 404)
        if game.get("owner") and game["owner"] != self.stats.player:
            # чужую игру (с другого устройства) нельзя продолжить или сохранить
            raise ApiError("Это игра другого игрока", 403)
        return game

    def _question_dict(self, q: Question, player: str = "") -> dict:
        # Внутренний id вида «auto_hint_balkhash» содержит ответ — браузеру отдаём только его отпечаток
        public_id = hashlib.sha256((self._id_salt + q.id).encode()).hexdigest()[:12]
        d = {"id": public_id, "kind": q.kind, "text": q.text, "category": q.category,
             "category_label": q.category_label, "difficulty": q.difficulty,
             "ai": self.ai_hint(player, q)}
        if q.kind != KIND_MAP:
            d["options"] = q.options          # правильный ответ клиенту не передаётся
        if q.image_path and q.object_id:
            # Имя файла фото — это id места («/images/tengiz.jpg» подсказывает ответ),
            # поэтому в викторине фото отдаётся по непрозрачной ссылке
            d["image"] = self.quiz_photo_url(q.object_id)
            credit = self.repo.credit_for(q.object_id)
            if credit:
                d["credit"] = credit.caption
        return d

    def game_state(self, game_id: str) -> dict:
        game = self._game(game_id)
        s: QuizSession = game["session"]
        num, total = s.progress
        state = {
            "game_id": game_id, "mode": s.mode, "mode_name": MODE_NAMES[s.mode],
            "finished": s.finished, "number": min(num, total), "total": total,
            "time_left": None if s.time_left is None else round(s.time_left, 1),
            "time_limit": s.time_limit,
            "players": [{"name": p.name, "score": p.score, "correct": p.correct, "answered": p.answered,
                         "streak": p.streak, "bonus_next": QuizSession._streak_bonus(p.streak + 1)}
                        for p in s.players],
            "turn": None if s.finished else s.current_player.name,
            "question": None if s.finished else self._question_dict(s.current_question, s.current_player.name),
            "bonus_next": 0 if s.finished else s.next_bonus,
        }
        if s.mode == MODE_TIMED:
            state["total"] = None
        if game.get("travel"):
            # Названия и координаты будущих остановок браузеру не отдаём: это ответы на задания
            t = game["travel"]
            stop = t["stops"][min(s.index, len(t["stops"]) - 1)]
            visited = t["route"] if s.finished else t["route"][:stop - 1]
            state["travel"] = {"stop": stop, "total": len(t["route"]), "visited": visited,
                               "km": t["km"] if s.finished else None}
        return state

    def answer(self, game_id: str, value) -> dict:
        with self.lock:
            game = self._game(game_id)
            s: QuizSession = game["session"]
            expected = self.brain.chance(s.current_player.name, s.current_question) \
                if self.brain.ready and not s.finished else None
            try:
                result = s.submit(value)
            except InvalidAnswerError as e:
                raise ApiError(str(e))
            except SessionFinishedError:
                raise ApiError("Время вышло или игра уже завершена", 409)
            self.brain.observe(result.player, result.question, result.correct)   # сеть учится сразу
        return {
            "correct": result.correct, "points": result.points, "base_points": result.base_points,
            "bonus": result.bonus, "streak": result.streak,
            "expected": None if expected is None else round(expected, 2),
            "answer": result.question.answer,                 # для подсветки (id региона на карте)
            "answer_text": result.correct_answer, "given_text": result.given,
            "explanation": result.explanation, "state": self.game_state(game_id),
        }

    def finish(self, game_id: str) -> dict:
        """Завершает игру (досрочно или после последнего вопроса) и сохраняет результат один раз."""
        with self.lock:
            game = self._game(game_id)
            s: QuizSession = game["session"]
            if game["saved"] is None:
                previous_best = self.stats.best_score(s.mode)
                s.stop()
                summary = s.summary()
                if summary.results:
                    self.stats.save_session(summary)
                    self._save_brain()
                    self.daily_backup()
                # Пустая игра (сразу «Завершить») не даёт достижений
                new = check_achievements(self.stats, len(self.repo.regions), summary) if summary.results else []
                main = summary.players[0]
                game["saved"] = {
                    "mode": s.mode, "mode_name": MODE_NAMES[s.mode], "category": game["category"],
                    "duration": summary.duration, "winner": summary.winner,
                    "players": [{"name": p.name, "score": p.score, "correct": p.correct, "answered": p.answered,
                                 "accuracy": round(p.accuracy, 3), "best_streak": p.best_streak}
                                for p in summary.players],
                    "record": s.mode != MODE_DUEL and bool(summary.results) and main.score > previous_best,
                    "previous_best": previous_best,
                    "mistakes": [{"player": r.player, "question": r.question.text, "given": r.given,
                                  "answer": r.correct_answer, "explanation": r.explanation}
                                 for r in summary.results if not r.correct],
                    "achievements": [self._ach(a) for a in new],
                }
                if game.get("travel"):
                    game["saved"]["travel"] = {"route": game["travel"]["route"], "km": game["travel"]["km"]}
            return game["saved"]

    # ---------- статистика ----------
    def statistics(self) -> dict:
        self.require_player()
        st = self.stats
        unlocked = st.unlocked()
        weak = sorted(((rid, rate) for rid, rate in st.region_error_rates(min_answers=2).items() if rate > 0),
                      key=lambda kv: kv[1], reverse=True)[:8]
        return {
            "player": st.player,
            "totals": st.totals(),
            "viewed": len(st.viewed_regions()), "regions_total": len(self.repo.regions),
            "categories": {code: {"label": label, "correct": st.category_accuracy().get(code, (0, 0))[0],
                                  "total": st.category_accuracy().get(code, (0, 0))[1]}
                           for code, label in CATEGORY_NAMES.items()},
            "progress": [{"day": d, "accuracy": round(a, 3), "answers": n} for d, a, n in st.daily_progress(14)],
            "weak": [{"id": rid, "name": self.repo.region(rid).name, "error_rate": round(rate, 3)}
                     for rid, rate in weak if self.repo.region(rid)],
            "achievements": [dict(self._ach(a), unlocked=unlocked.get(a.code)) for a in ACHIEVEMENTS],
            "history": [dict(s, mode_name=MODE_NAMES.get(s["mode"], s["mode"])) for s in st.recent_sessions(30)],
            "ai": dict(self.ai_status(), knowledge=self.knowledge_map(st.player)),
        }

    def _prune_games(self):
        """Забыть старые игры: брошенные вкладки не должны занимать память сервера вечно."""
        now = time.monotonic()
        for gid in [g for g, v in self.games.items() if now - v.get("created", now) > self.GAME_TTL]:
            del self.games[gid]
        while len(self.games) >= self.MAX_GAMES:
            del self.games[next(iter(self.games))]      # словарь помнит порядок: удаляем самую старую

    def health(self) -> dict:
        return {"ok": True, "app": config.APP_NAME, "version": config.APP_VERSION,
                "players": len(self.stats.players()), "games": len(self.games),
                # "temporary" — папка из QAZAQGEO_HOME недоступна для записи, данные во временной папке
                "storage": "temporary" if config.STORAGE_FALLBACK else "ok"}

    # ---------- нейросеть ----------
    def ai_hint(self, player: str, q: Question) -> dict:
        """Что показать в игре: шанс верного ответа или «сеть ещё учится»."""
        if not self.brain.ready:
            return {"ready": False, "learned": self.brain.trained_on, "need": MIN_TRAINED}
        return {"ready": True, "chance": round(self.brain.chance(player, q), 2)}

    def _save_brain(self):
        self.stats.set_setting("neural_model", self.brain.to_dict())
        # каждые 150 новых ответов — полное переобучение в фоне (точнее, чем шаги во время игры)
        # и сразу, как только сеть набрала первые MIN_TRAINED ответов: до этого её веса почти случайные
        first = self.brain.ready and "accuracy" not in self.brain.metrics
        if first or self.brain.trained_on - self.ai_job["fitted_on"] >= 150:
            self.retrain(background=True)

    def retrain(self, background: bool = False) -> dict:
        """Обучить сеть заново на всех ответах из базы (последние 20 % — для проверки точности).

        background=False (тесты, обучение «здесь и сейчас») сначала дожидается обучения, которое уже идёт
        в фоне, — иначе вернулось бы состояние без результата. Вызывать без self.lock в руках."""
        if not background:
            self.ai_idle.wait()
        with self.lock:
            if self.ai_job["running"]:
                return self.ai_status()
            self.ai_job["running"] = True
            self.ai_idle.clear()
            rows = self.stats.answer_rows()

        def work():
            model = KnowledgeModel()
            try:
                model.fit(rows)
            finally:
                with self.lock:
                    if model.trained_on:
                        self.brain = model
                        self.ai_job["fitted_on"] = model.trained_on
                        self.stats.set_setting("neural_model", model.to_dict())
                    self.ai_job["running"] = False
                    self.ai_idle.set()

        if background:
            threading.Thread(target=work, daemon=True, name="neural-fit").start()
        else:
            work()
        return self.ai_status()

    def retrain_request(self) -> dict:
        self.require_host()
        return self.retrain(background=True)

    def ai_status(self) -> dict:
        b = self.brain
        return {"ready": b.ready, "running": self.ai_job["running"], "trained_on": b.trained_on,
                "need": MIN_TRAINED, "metrics": b.metrics,
                "importance": b.importance()[:6] if b.ready else []}

    def knowledge_map(self, player: str) -> dict:
        """Прогноз нейросети по каждому региону: средний шанс верно ответить на его вопросы."""
        if not self.brain.ready:
            return {}
        by_region: dict[str, list] = {}
        for q in self.generator.pool("mixed") + self.generator.map_questions():
            if q.region_id:
                by_region.setdefault(q.region_id, []).append(q)
        out = {}
        for rid, qs in by_region.items():
            qs = sorted(qs, key=lambda q: q.id)[:15]
            out[rid] = round(sum(self.brain.chance(player, q) for q in qs) / len(qs), 3)
        return out

    def leaderboard(self, mode: Optional[str] = None) -> list:
        if mode and mode not in MODE_NAMES:
            raise ApiError("Неизвестный режим")
        return [dict(r, me=r["player"] == self.stats.player) for r in self.stats.leaderboard(mode or None)]

    def reset_stats(self) -> dict:
        self.require_player()
        if self.server:
            self.require_host()
        self.stats.reset()
        self.brain.remember(self.stats.answer_rows())    # память сети без ответов этого игрока
        return {"ok": True}

    def export_csv(self, all_players: bool, path) -> int:
        if all_players:
            self.require_host()
        else:
            self.require_player()
        return self.stats.export_csv(path, all_players=all_players)

    # ---------- профиль ученика ----------
    def daily_backup(self):
        """Ежедневная копия базы. Ошибка копирования (нет места, нет прав) не должна мешать игре."""
        try:
            self.stats.auto_backup()
        except (OSError, sqlite3.Error) as e:
            print(f"Не удалось сделать резервную копию базы: {e}")

    def _profile_of(self, name: str) -> dict:
        """Сводка по одному игроку: и для его профиля, и для панели учителя. Вызывать под self.lock."""
        st = self.stats
        info = st.player_info(name)
        if info is None:
            raise ApiError("Игрок не найден", 404)
        with st.as_player(name):
            tot = st.totals()
            cats = st.category_accuracy()
            topics = [{"code": code, "label": label, "correct": cats.get(code, (0, 0))[0],
                       "total": cats.get(code, (0, 0))[1]} for code, label in CATEGORY_NAMES.items()]
            rated = [t for t in topics if t["total"] >= 3]
            best = max(rated, key=lambda t: t["correct"] / t["total"], default=None)
            worst = min(rated, key=lambda t: t["correct"] / t["total"], default=None)
            fav = st.favourite_mode()
            weak = sorted(((rid, r) for rid, r in st.region_error_rates(min_answers=2).items() if r > 0),
                          key=lambda kv: kv[1], reverse=True)[:5]
            board = st.leaderboard(limit=10 ** 6)
            rank = next((i + 1 for i, r in enumerate(board) if r["player"] == name), None)
            return dict(info, totals=tot, level=st.level(tot["xp"]), days=st.play_days(),
                        favourite_mode=MODE_NAMES.get(fav) if fav else None,
                        strong_topic=best["label"] if best else None,
                        weak_topic=worst["label"] if worst and worst is not best else None,
                        topics=topics, rank=rank, players_total=len(board),
                        viewed=len(st.viewed_regions()), regions_total=len(self.repo.regions),
                        achievements=len(st.unlocked()), achievements_total=len(ACHIEVEMENTS),
                        weak_regions=[{"id": rid, "name": self.repo.region(rid).name, "error_rate": round(r, 3)}
                                      for rid, r in weak if self.repo.region(rid)],
                        history=[dict(x, mode_name=MODE_NAMES.get(x["mode"], x["mode"]))
                                 for x in st.recent_sessions(10)])

    def profile(self) -> dict:
        self.require_player()
        with self.lock:
            data = self._profile_of(self.stats.player)
        data["avatars"] = list(AVATARS)
        return data

    def save_profile(self, data: dict) -> dict:
        """Аватар, группа (класс) и имя текущего игрока."""
        self.require_player()
        with self.lock:
            me = self.stats.player
            try:
                self.stats.update_profile(me, avatar=data.get("avatar"), group=data.get("group"))
                new = data.get("name")
                if isinstance(new, str) and new.strip() and new.strip() != me:
                    self._rename(me, new)
            except ValueError as e:
                raise ApiError(str(e))
            return self.profile()

    def _rename(self, old: str, new: str) -> str:
        if self.server and new.strip() not in self.stats.players() and \
                len(self.stats.players()) > self.MAX_PLAYERS:
            raise ApiError("На сервере слишком много профилей. Попросите учителя удалить лишние", 403)
        new = self.stats.rename_player(old, new)
        for game in self.games.values():            # незаконченная игра остаётся за игроком
            if game.get("owner") == old:
                game["owner"] = new
        self.brain.remember(self.stats.answer_rows())    # память нейросети — по новому имени
        return new

    # ---------- панель учителя ----------
    def admin_overview(self) -> dict:
        """Весь класс: таблица учеников, группы, сводка и состояние базы."""
        self.require_host()
        with self.lock:
            rows = self.stats.class_overview()
            info = self.stats.db_info()
        active = [r for r in rows if r["games"]]
        total = sum(r["total"] for r in rows)
        return {"players": rows, "groups": self.stats.groups(), "db": info,
                "summary": {"players": len(rows), "active": len(active),
                            "games": sum(r["games"] for r in rows),
                            "accuracy": round(sum(r["correct"] for r in rows) / total, 3) if total else None}}

    def admin_player(self, name: str) -> dict:
        self.require_host()
        with self.lock:
            return self._profile_of(name)

    ADMIN_ACTIONS = ("group", "rename", "reset", "delete")

    def admin_action(self, name: str, action: str, value=None) -> dict:
        """Действия учителя с профилем ученика. Меняют чужие данные — только через require_host()."""
        self.require_host()
        if action not in self.ADMIN_ACTIONS:
            raise ApiError("Неизвестное действие")
        with self.lock:
            if name not in self.stats.players():
                raise ApiError("Игрок не найден", 404)
            try:
                if action == "group":
                    self.stats.update_profile(name, group=str(value or ""))
                elif action == "rename":
                    name = self._rename(name, str(value or ""))
                elif action == "reset":
                    with self.stats.as_player(name):
                        self.stats.reset()
                    self.brain.remember(self.stats.answer_rows())
                elif action == "delete":
                    self.stats.delete_player(name)
                    if self.stats.player == name:
                        self.stats.player = ""
                    self.brain.remember(self.stats.answer_rows())
                    return {"ok": True, "player": None}
            except ValueError as e:
                raise ApiError(str(e))
            return {"ok": True, "player": name}

    def admin_backup(self) -> dict:
        """Сделать копию базы прямо сейчас (в папку backups рядом с базой)."""
        self.require_host()
        with self.lock:
            folder = self.stats.backup_dir()
            if folder is None:
                raise ApiError("База хранится в памяти — копировать нечего")
            stamp = time.strftime("%Y-%m-%d_%H%M%S")
            try:
                self.stats.backup(folder / f"manual-{stamp}.db")
            except (OSError, sqlite3.Error):
                raise ApiError("Не удалось сохранить копию базы")
            return self.stats.db_info()

    def export_db(self, path):
        """Копия всей базы для скачивания учителем (файл можно открыть в DB Browser for SQLite)."""
        self.require_host()
        with self.lock:
            self.stats.backup(path)

    # ---------- фото ----------
    def photos_status(self) -> dict:
        # Считаем прямо по файлам: загрузка идёт в другом потоке, а кэш списка папки может отстать
        # (на Windows время изменения папки обновляется с задержкой)
        on_disk = self.repo.photo_ids_on_disk()
        have = len(on_disk.intersection(self.repo.photos))
        extra_have = len(on_disk.intersection(self.repo.extra_photos))
        job = self.photo_job
        report = job["report"]
        return {"have": have, "total": len(self.repo.photos), "running": job["running"],
                "extra_have": extra_have, "extra_total": len(self.repo.extra_photos),
                "done": job["done"], "todo": job["total"], "current": job["current"],
                "report": None if report is None else {"downloaded": len(report.downloaded),
                                                       "failed": list(report.failed)}}

    def start_photo_download(self, extended: bool = False) -> dict:
        """extended=True — ещё и фото расширенной базы мест (около тысячи, ~100 МБ)."""
        self.require_host()
        return self.download_photos(extended)

    def download_photos(self, extended: bool = False) -> dict:
        """Скачать недостающие фото в фоне. Без проверки прав: так программа сама
        докачивает фото при запуске на сервере (main.py --server), где диск может быть временным."""
        with self.lock:
            if self.photo_job["running"]:
                return self.photos_status()
            credits = dict(self.repo.photos)
            if extended:
                credits.update(self.repo.extra_photos)
            dl = self.downloader_factory(credits, self.images_dir)
            self.photo_job.update(running=True, done=0, total=len(dl.missing()), current="", report=None)

        def progress(i, n, pid):
            self.photo_job.update(done=i, total=n, current=self.repo.place(pid).name)

        def done(report):
            with self.lock:                     # тот же замок, что у запросов: никто не прочтёт «полусостояние»
                self.repo.refresh_images()      # карточки сразу увидят новые фото
                self.photo_job.update(running=False, report=report, current="")

        dl.run_in_thread(progress, done)
        return self.photos_status()
