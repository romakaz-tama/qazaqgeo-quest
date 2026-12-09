"""Хранение данных в SQLite: игроки, сессии, ответы, просмотры, достижения, настройки.

Версия схемы хранится в самой базе (PRAGMA user_version). При запуске StatsStore
по очереди применяет недостающие шаги из MIGRATIONS — старая база обновляется,
а данные в ней сохраняются. Перед обновлением файла делается резервная копия.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, Union

from . import config
from .quiz_engine import SessionSummary

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    name        TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    avatar      TEXT NOT NULL DEFAULT '',
    group_name  TEXT NOT NULL DEFAULT '',
    last_seen   TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    played_at   TEXT    NOT NULL,
    mode        TEXT    NOT NULL,
    player      TEXT    NOT NULL,
    score       INTEGER NOT NULL,
    correct     INTEGER NOT NULL,
    total       INTEGER NOT NULL,
    best_streak INTEGER NOT NULL,
    duration    REAL    NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question_id TEXT    NOT NULL,
    category    TEXT    NOT NULL,
    region_id   TEXT,
    correct     INTEGER NOT NULL,
    kind        TEXT,
    difficulty  INTEGER
);
CREATE TABLE IF NOT EXISTS viewed_regions (
    player      TEXT NOT NULL DEFAULT '',
    region_id   TEXT NOT NULL,
    viewed_at   TEXT NOT NULL,
    PRIMARY KEY (player, region_id)
);
CREATE TABLE IF NOT EXISTS achievements (
    player      TEXT NOT NULL DEFAULT '',
    code        TEXT NOT NULL,
    unlocked_at TEXT NOT NULL,
    PRIMARY KEY (player, code)
);
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answers_region ON answers(region_id);
CREATE INDEX IF NOT EXISTS idx_sessions_player ON sessions(player);
"""

# Индексы, появившиеся в версии 1.8: ответы ищутся по сессии, история — по дате
INDEXES_V3 = """
CREATE INDEX IF NOT EXISTS idx_answers_session ON answers(session_id);
CREATE INDEX IF NOT EXISTS idx_sessions_played ON sessions(played_at);
"""

SCHEMA_VERSION = 3          # 1 — базовая схема, 2 — вид и сложность ответа (1.5), 3 — профиль игрока (1.8)
MAX_NAME = 20
MAX_GROUP = 20
# Аватары профиля: только из этого списка (браузер не может прислать произвольный текст)
AVATARS = ("🦅", "🐎", "🐫", "🐆", "🦊", "🐺", "🦉", "🐻", "🏔️", "🌷", "🌍", "🚀", "⭐", "📚", "🎯", "🧭")
BACKUP_KEEP = 7             # сколько ежедневных копий базы хранить


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class StatsStore:
    """Все запросы, кроме общего рейтинга, относятся к текущему игроку."""

    def __init__(self, path: Union[str, Path] = ":memory:"):
        # check_same_thread=False: веб-сервер обрабатывает запросы в разных потоках,
        # но обращается к базе строго по очереди (под блокировкой в web/service.py)
        if str(path) != ":memory:":
            # папка данных может ещё не существовать (например, новая QAZAQGEO_HOME) — создаём её
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = None if str(path) == ":memory:" else Path(path)
        # timeout: если файл занят другой программой (антивирус, вторая копия), ждём до 5 секунд
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path is not None:
            # WAL — журнал записи: чтение не ждёт записи, а сбой питания не портит базу.
            # На сетевых дисках WAL не работает — тогда SQLite просто оставит обычный журнал.
            try:
                self.conn.execute("PRAGMA journal_mode = WAL")
                self.conn.execute("PRAGMA synchronous = NORMAL")
            except sqlite3.DatabaseError:
                pass
        self.migrated_from = self.schema_version()
        self.migrate()
        self.player = ""

    # ---------- версия схемы и миграции ----------
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _has_data(self) -> bool:
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return "players" in tables

    def migrate(self):
        """Доводит базу до SCHEMA_VERSION. Каждый шаг идёт в своей транзакции:
        если шаг не удался, база остаётся в прежнем, рабочем состоянии."""
        version = self.schema_version()
        if version >= SCHEMA_VERSION:
            return
        if self.path is not None and self._has_data():
            # старая база с данными учеников — сначала копия на всякий случай
            self.backup(self.path.with_name(f"{self.path.stem}.before-v{SCHEMA_VERSION}{self.path.suffix}"))
        steps = {1: self._migrate_v1, 2: self._migrate_v2, 3: self._migrate_v3}
        for target in range(version + 1, SCHEMA_VERSION + 1):
            steps[target]()
            self.conn.execute(f"PRAGMA user_version = {target}")

    def _migrate_v1(self):
        """Базовая схема. Базы из черновой версии хранили просмотры и достижения без игрока."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(viewed_regions)")}
        if cols and "player" not in cols:
            with self.conn:
                self.conn.execute("ALTER TABLE viewed_regions RENAME TO viewed_regions_old")
                self.conn.execute("ALTER TABLE achievements RENAME TO achievements_old")
                self.conn.executescript(SCHEMA)
                self.conn.execute("INSERT INTO viewed_regions SELECT '', region_id, viewed_at FROM viewed_regions_old")
                self.conn.execute("INSERT INTO achievements SELECT '', code, unlocked_at FROM achievements_old")
                self.conn.execute("DROP TABLE viewed_regions_old")
                self.conn.execute("DROP TABLE achievements_old")
        else:
            self.conn.executescript(SCHEMA)

    def _migrate_v2(self):
        """С версии 1.5 для нейросети храним вид задания и сложность каждого ответа."""
        self._add_columns("answers", {"kind": "TEXT", "difficulty": "INTEGER"})

    def _migrate_v3(self):
        """С версии 1.8 у игрока есть аватар, группа (класс) и время последнего входа."""
        self._add_columns("players", {"avatar": "TEXT NOT NULL DEFAULT ''", "group_name": "TEXT NOT NULL DEFAULT ''",
                                      "last_seen": "TEXT"})
        with self.conn:
            self.conn.executescript(INDEXES_V3)
            # время последнего входа для старых игроков — по их последней игре
            self.conn.execute("UPDATE players SET last_seen = (SELECT MAX(played_at) FROM sessions"
                              " WHERE sessions.player = players.name) WHERE last_seen IS NULL")

    def _add_columns(self, table: str, columns: dict):
        cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        with self.conn:
            for name, decl in columns.items():
                if name not in cols:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")

    # ---------- надёжность: проверка и резервные копии ----------
    def integrity(self) -> str:
        """«ok», если файл базы цел (быстрая проверка SQLite)."""
        try:
            return self.conn.execute("PRAGMA quick_check").fetchone()[0]
        except sqlite3.DatabaseError as e:
            return str(e)

    def backup(self, dest: Union[str, Path]) -> Path:
        """Копия базы средствами SQLite: безопасна даже во время работы программы."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        try:
            with target:
                self.conn.backup(target)
        finally:
            target.close()
        return dest

    def backup_dir(self) -> Optional[Path]:
        return None if self.path is None else self.path.parent / "backups"

    def backups(self) -> list[dict]:
        folder = self.backup_dir()
        if folder is None or not folder.is_dir():
            return []
        # ежедневные (stats-…) и сделанные вручную учителем (manual-…), новые — первыми
        files = sorted(folder.glob("*.db"), key=lambda f: f.stat().st_mtime, reverse=True)
        return [{"file": f.name, "size": f.stat().st_size} for f in files]

    def auto_backup(self, keep: int = BACKUP_KEEP, today: Optional[str] = None) -> Optional[Path]:
        """Одна копия в день (backups/stats-ГГГГ-ММ-ДД.db), хранятся последние keep копий.
        Возвращает путь новой копии или None, если сегодняшняя уже есть (или база в памяти)."""
        folder = self.backup_dir()
        if folder is None:
            return None
        today = today or dt.date.today().isoformat()
        dest = folder / f"stats-{today}.db"
        if dest.exists():
            return None
        self.backup(dest)
        for old in sorted(folder.glob("stats-*.db"), reverse=True)[keep:]:
            try:
                old.unlink()
            except OSError:
                pass
        return dest

    def db_info(self) -> dict:
        """Сведения о базе для панели учителя."""
        count = lambda table: self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        size = 0
        if self.path is not None:       # сам файл + журнал WAL (в нём последние, ещё не перенесённые записи)
            for f in (self.path, self.path.with_name(self.path.name + "-wal")):
                size += f.stat().st_size if f.exists() else 0
        return {"schema": self.schema_version(), "integrity": self.integrity(), "size": size,
                "players": count("players"), "sessions": count("sessions"), "answers": count("answers"),
                "backups": self.backups()}

    def close(self):
        self.conn.close()

    # ---------- игроки ----------
    @staticmethod
    def validate_name(name: str) -> str:
        """Возвращает очищенное имя или выбрасывает ValueError с понятным текстом."""
        name = " ".join((name or "").split())
        if not name:
            raise ValueError("Введите имя игрока")
        if len(name) > MAX_NAME:
            raise ValueError(f"Имя — не длиннее {MAX_NAME} символов")
        if any(ch in name for ch in "<>\"'\\/;"):
            raise ValueError("Имя содержит недопустимые символы")
        return name

    def add_player(self, name: str) -> str:
        name = self.validate_name(name)
        existing = {p.casefold(): p for p in self.players()}
        if name.casefold() in existing:
            return existing[name.casefold()]
        with self.conn:
            self.conn.execute("INSERT INTO players(name, created_at, last_seen) VALUES (?, ?, ?)", (name, _now(), _now()))
        return name

    def players(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM players ORDER BY name COLLATE NOCASE")]

    def set_player(self, name: str, remember: bool = True):
        """remember=False — для устройств в локальной сети: их вход не должен
        менять игрока, который открывается по умолчанию на основном компьютере."""
        self.player = self.add_player(name)
        self.touch()
        if remember:
            self.set_setting("last_player", self.player)

    def touch(self):
        """Запомнить время последнего входа текущего игрока."""
        if self.player:
            with self.conn:
                self.conn.execute("UPDATE players SET last_seen = ? WHERE name = ?", (_now(), self.player))

    def delete_player(self, name: str):
        with self.conn:
            self._delete_stats(name)
            self.conn.execute("DELETE FROM players WHERE name = ?", (name,))

    def _delete_stats(self, name: str):
        # ответы удаляются вместе с сессиями (ON DELETE CASCADE); явный DELETE — для старых баз,
        # где внешние ключи могли быть выключены
        self.conn.execute("DELETE FROM answers WHERE session_id IN (SELECT id FROM sessions WHERE player = ?)", (name,))
        self.conn.execute("DELETE FROM sessions WHERE player = ?", (name,))
        self.conn.execute("DELETE FROM viewed_regions WHERE player = ?", (name,))
        self.conn.execute("DELETE FROM achievements WHERE player = ?", (name,))

    def rename_player(self, old: str, new: str) -> str:
        """Переименовать игрока вместе со всей его историей. Возвращает новое имя."""
        new = self.validate_name(new)
        if old not in self.players():
            raise ValueError("Игрок не найден")
        if new == old:
            return old
        if new.casefold() != old.casefold() and new.casefold() in {p.casefold() for p in self.players()}:
            raise ValueError("Игрок с таким именем уже есть")
        with self.conn:
            self.conn.execute("UPDATE players SET name = ? WHERE name = ?", (new, old))
            for table in ("sessions", "viewed_regions", "achievements"):
                self.conn.execute(f"UPDATE {table} SET player = ? WHERE player = ?", (new, old))
        if self.get_setting("last_player") == old:
            self.set_setting("last_player", new)
        if self.player == old:
            self.player = new
        return new

    # ---------- профиль игрока ----------
    @staticmethod
    def validate_group(group: str) -> str:
        group = " ".join((group or "").split())
        if len(group) > MAX_GROUP:
            raise ValueError(f"Группа — не длиннее {MAX_GROUP} символов")
        if any(ch in group for ch in "<>\"'\\/;"):
            raise ValueError("Название группы содержит недопустимые символы")
        return group

    def update_profile(self, name: str, avatar: Optional[str] = None, group: Optional[str] = None):
        if avatar is not None and avatar != "" and avatar not in AVATARS:
            raise ValueError("Такого аватара нет")
        if group is not None:
            group = self.validate_group(group)
        with self.conn:
            if avatar is not None:
                self.conn.execute("UPDATE players SET avatar = ? WHERE name = ?", (avatar, name))
            if group is not None:
                self.conn.execute("UPDATE players SET group_name = ? WHERE name = ?", (group, name))

    def player_info(self, name: Optional[str] = None) -> Optional[dict]:
        row = self.conn.execute("SELECT name, created_at, avatar, group_name, last_seen FROM players WHERE name = ?",
                                (name if name is not None else self.player,)).fetchone()
        if row is None:
            return None
        return {"player": row["name"], "created_at": row["created_at"], "avatar": row["avatar"],
                "group": row["group_name"], "last_seen": row["last_seen"]}

    def avatars(self) -> dict[str, str]:
        """{имя: аватар} — для экрана входа и шапки."""
        return {r[0]: r[1] for r in self.conn.execute("SELECT name, avatar FROM players")}

    def groups(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT group_name FROM players WHERE group_name != '' ORDER BY group_name COLLATE NOCASE")]

    @contextmanager
    def as_player(self, name: str):
        """Временно читать статистику другого игрока (панель учителя). Вызывать под блокировкой сервиса."""
        saved, self.player = self.player, name
        try:
            yield
        finally:
            self.player = saved

    @staticmethod
    def level(xp: int) -> dict:
        """Уровень по сумме баллов: 1-й — с 0, 2-й — с 200, 3-й — с 800, n-й — с 200·(n−1)² баллов."""
        xp = max(0, int(xp))
        n = int(math.isqrt(xp // 200)) + 1
        low, high = 200 * (n - 1) ** 2, 200 * n ** 2
        return {"level": n, "xp": xp, "from": low, "to": high, "progress": round((xp - low) / (high - low), 3)}

    def play_days(self) -> dict:
        """Дни, когда игрок занимался: всего и текущая серия дней подряд (сегодня или вчера — серия жива)."""
        days = [dt.date.fromisoformat(r[0]) for r in self.conn.execute(
            "SELECT DISTINCT substr(played_at, 1, 10) FROM sessions WHERE player = ? ORDER BY 1 DESC",
            (self.player,))]
        streak = 0
        if days and (dt.date.today() - days[0]).days <= 1:
            streak = 1
            for a, b in zip(days, days[1:]):
                if (a - b).days != 1:
                    break
                streak += 1
        return {"days": len(days), "streak": streak}

    def favourite_mode(self) -> Optional[str]:
        row = self.conn.execute("SELECT mode, COUNT(*) AS n FROM sessions WHERE player = ?"
                                " GROUP BY mode ORDER BY n DESC, MAX(id) DESC LIMIT 1", (self.player,)).fetchone()
        return row["mode"] if row else None

    def class_overview(self) -> list[dict]:
        """Все игроки одной таблицей — для панели учителя (один запрос, без цикла по игрокам)."""
        rows = self.conn.execute(
            "SELECT p.name, p.avatar, p.group_name, p.created_at, p.last_seen,"
            " COUNT(s.id) AS games, COALESCE(SUM(s.score),0) AS xp, COALESCE(MAX(s.score),0) AS best_score,"
            " COALESCE(SUM(s.correct),0) AS correct, COALESCE(SUM(s.total),0) AS total, MAX(s.played_at) AS last_played,"
            " (SELECT COUNT(*) FROM achievements a WHERE a.player = p.name) AS achievements"
            " FROM players p LEFT JOIN sessions s ON s.player = p.name"
            " GROUP BY p.name ORDER BY p.name COLLATE NOCASE").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["player"] = d.pop("name")
            d["group"] = d.pop("group_name")
            d["accuracy"] = round(d["correct"] / d["total"], 3) if d["total"] else None
            d["level"] = self.level(d["xp"])["level"]
            out.append(d)
        return out

    # ---------- настройки ----------
    def get_setting(self, key: str, default=None):
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return config.DEFAULT_SETTINGS.get(key, default)
        return json.loads(row[0])

    def set_setting(self, key: str, value):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    # ---------- запись ----------
    def save_session(self, summary: SessionSummary) -> list[int]:
        """Сохраняет итоги: по одной строке sessions на каждого игрока."""
        ids = []
        with self.conn:
            for p in summary.players:
                cur = self.conn.execute(
                    "INSERT INTO sessions(played_at, mode, player, score, correct, total, best_streak, duration)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (_now(), summary.mode, p.name, p.score, p.correct, p.answered, p.best_streak, summary.duration))
                sid = cur.lastrowid
                ids.append(sid)
                self.conn.executemany(
                    "INSERT INTO answers(session_id, question_id, category, region_id, correct, kind, difficulty)"
                    " VALUES (?,?,?,?,?,?,?)",
                    [(sid, r.question.id, r.question.category, r.question.region_id, int(r.correct),
                      r.question.kind, r.question.difficulty)
                     for r in summary.results if r.player == p.name])
        return ids

    def mark_viewed(self, region_id: str):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO viewed_regions VALUES (?, ?, ?)",
                              (self.player, region_id, _now()))

    def unlock(self, code: str) -> bool:
        """True, если достижение получено впервые."""
        with self.conn:
            cur = self.conn.execute("INSERT OR IGNORE INTO achievements VALUES (?, ?, ?)",
                                    (self.player, code, _now()))
        return cur.rowcount == 1

    def reset(self):
        """Сбрасывает статистику текущего игрока (сам игрок остаётся)."""
        with self.conn:
            self._delete_stats(self.player)

    # ---------- чтение (текущий игрок) ----------
    def totals(self) -> dict:
        row = self.conn.execute(
            "SELECT COUNT(*) AS games, COALESCE(SUM(correct),0) AS correct, COALESCE(SUM(total),0) AS total,"
            " COALESCE(MAX(score),0) AS best_score, COALESCE(MAX(best_streak),0) AS best_streak,"
            " COALESCE(SUM(score),0) AS xp"
            " FROM sessions WHERE player = ?", (self.player,)).fetchone()
        d = dict(row)
        d["accuracy"] = d["correct"] / d["total"] if d["total"] else 0.0
        return d

    def best_score(self, mode: str, before_session: Optional[int] = None) -> int:
        sql = "SELECT MAX(score) FROM sessions WHERE mode = ? AND player = ?"
        args = [mode, self.player]
        if before_session is not None:
            sql += " AND id < ?"
            args.append(before_session)
        return self.conn.execute(sql, args).fetchone()[0] or 0

    def _answers(self, where: str = "", args=()):
        return self.conn.execute(
            "SELECT a.* FROM answers a JOIN sessions s ON s.id = a.session_id WHERE s.player = ?" + where,
            (self.player, *args)).fetchall()

    def region_error_rates(self, min_answers: int = 1) -> dict[str, float]:
        rows = self.conn.execute(
            "SELECT a.region_id, COUNT(*) AS n, SUM(1 - a.correct) AS wrong FROM answers a"
            " JOIN sessions s ON s.id = a.session_id"
            " WHERE s.player = ? AND a.region_id IS NOT NULL GROUP BY a.region_id HAVING n >= ?",
            (self.player, min_answers)).fetchall()
        return {r["region_id"]: r["wrong"] / r["n"] for r in rows}

    def category_accuracy(self) -> dict[str, tuple[int, int]]:
        rows = self.conn.execute(
            "SELECT a.category, SUM(a.correct) AS c, COUNT(*) AS n FROM answers a"
            " JOIN sessions s ON s.id = a.session_id WHERE s.player = ? GROUP BY a.category",
            (self.player,)).fetchall()
        return {r["category"]: (r["c"], r["n"]) for r in rows}

    def daily_progress(self, days: int = 14) -> list[tuple[str, float, int]]:
        """[(дата, точность, число ответов)] за последние дни — для графика прогресса."""
        rows = self.conn.execute(
            "SELECT substr(played_at, 1, 10) AS d, SUM(correct) AS c, SUM(total) AS n FROM sessions"
            " WHERE player = ? GROUP BY d ORDER BY d DESC LIMIT ?", (self.player, days)).fetchall()
        return [(r["d"], r["c"] / r["n"] if r["n"] else 0.0, r["n"]) for r in reversed(rows)]

    def recent_sessions(self, limit: int = 10) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM sessions WHERE player = ? ORDER BY id DESC LIMIT ?", (self.player, limit)).fetchall()
        return [dict(r) for r in rows]

    def viewed_regions(self) -> set[str]:
        return {r[0] for r in self.conn.execute(
            "SELECT region_id FROM viewed_regions WHERE player = ?", (self.player,))}

    def unlocked(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT code, unlocked_at FROM achievements WHERE player = ?", (self.player,))}

    def modes_played(self) -> set[str]:
        return {r[0] for r in self.conn.execute(
            "SELECT DISTINCT mode FROM sessions WHERE player = ?", (self.player,))}

    def categories_mastered(self, threshold: float = 0.8, min_answers: int = 5) -> set[str]:
        return {cat for cat, (c, n) in self.category_accuracy().items()
                if n >= min_answers and c / n >= threshold}

    # ---------- общие ----------
    def answer_rows(self, limit: int = 20000) -> list[tuple]:
        """Ответы всех игроков по порядку — материал для обучения нейросети.
        (игрок, вопрос, тема, вид, сложность, регион, верно); берутся последние limit ответов."""
        rows = self.conn.execute(
            "SELECT s.player, a.question_id, a.category, a.kind, a.difficulty, a.region_id, a.correct"
            " FROM answers a JOIN sessions s ON s.id = a.session_id ORDER BY a.id DESC LIMIT ?",
            (limit,)).fetchall()
        return [tuple(r) for r in reversed(rows)]

    def leaderboard(self, mode: Optional[str] = None, limit: int = 10) -> list[dict]:
        """Лучший результат каждого игрока (по режиму или по всем режимам)."""
        sql = ("SELECT player, MAX(score) AS score, COUNT(*) AS games, SUM(correct) AS correct, SUM(total) AS total"
               " FROM sessions")
        args = []
        if mode:
            sql += " WHERE mode = ?"
            args.append(mode)
        sql += " GROUP BY player ORDER BY score DESC, correct DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args)]

    def export_csv(self, path: Union[str, Path], all_players: bool = True) -> int:
        """Выгрузка истории игр для учителя (открывается в Excel). Возвращает число строк."""
        sql = "SELECT played_at, player, mode, score, correct, total, best_streak, duration FROM sessions"
        args = ()
        if not all_players:
            sql += " WHERE player = ?"
            args = (self.player,)
        rows = self.conn.execute(sql + " ORDER BY id", args).fetchall()
        # utf-8-sig и «;» — чтобы русский Excel открыл файл без настройки
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Дата", "Игрок", "Режим", "Баллы", "Верно", "Всего", "Точность, %", "Лучшая серия", "Время, с"])
            from .question_generator import MODE_NAMES
            for r in rows:
                acc = round(100 * r["correct"] / r["total"]) if r["total"] else 0
                w.writerow([r["played_at"].replace("T", " "), r["player"], MODE_NAMES.get(r["mode"], r["mode"]),
                            r["score"], r["correct"], r["total"], acc, r["best_streak"], r["duration"]])
        return len(rows)
