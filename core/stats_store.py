"""Хранение данных в SQLite: игроки, сессии, ответы, просмотры, достижения, настройки."""
from __future__ import annotations

import csv
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Optional, Union

from . import config
from .quiz_engine import SessionSummary

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    name        TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL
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

MAX_NAME = 20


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
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate_v0()
        self.conn.executescript(SCHEMA)
        self._migrate_v15()
        self.player = ""

    def _migrate_v0(self):
        """Базы из черновой версии хранили просмотры и достижения без игрока."""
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

    def _migrate_v15(self):
        """С версии 1.5 для нейросети храним вид задания и сложность каждого ответа."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(answers)")}
        with self.conn:
            if "kind" not in cols:
                self.conn.execute("ALTER TABLE answers ADD COLUMN kind TEXT")
            if "difficulty" not in cols:
                self.conn.execute("ALTER TABLE answers ADD COLUMN difficulty INTEGER")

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
            self.conn.execute("INSERT INTO players VALUES (?, ?)", (name, _now()))
        return name

    def players(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM players ORDER BY name COLLATE NOCASE")]

    def set_player(self, name: str, remember: bool = True):
        """remember=False — для устройств в локальной сети: их вход не должен
        менять игрока, который открывается по умолчанию на основном компьютере."""
        self.player = self.add_player(name)
        if remember:
            self.set_setting("last_player", self.player)

    def delete_player(self, name: str):
        with self.conn:
            ids = [r[0] for r in self.conn.execute("SELECT id FROM sessions WHERE player = ?", (name,))]
            self.conn.executemany("DELETE FROM answers WHERE session_id = ?", [(i,) for i in ids])
            self.conn.execute("DELETE FROM sessions WHERE player = ?", (name,))
            self.conn.execute("DELETE FROM viewed_regions WHERE player = ?", (name,))
            self.conn.execute("DELETE FROM achievements WHERE player = ?", (name,))
            self.conn.execute("DELETE FROM players WHERE name = ?", (name,))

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
            ids = [r[0] for r in self.conn.execute("SELECT id FROM sessions WHERE player = ?", (self.player,))]
            self.conn.executemany("DELETE FROM answers WHERE session_id = ?", [(i,) for i in ids])
            self.conn.execute("DELETE FROM sessions WHERE player = ?", (self.player,))
            self.conn.execute("DELETE FROM viewed_regions WHERE player = ?", (self.player,))
            self.conn.execute("DELETE FROM achievements WHERE player = ?", (self.player,))

    # ---------- чтение (текущий игрок) ----------
    def totals(self) -> dict:
        row = self.conn.execute(
            "SELECT COUNT(*) AS games, COALESCE(SUM(correct),0) AS correct, COALESCE(SUM(total),0) AS total,"
            " COALESCE(MAX(score),0) AS best_score, COALESCE(MAX(best_streak),0) AS best_streak"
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
