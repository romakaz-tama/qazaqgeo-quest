"""Достижения (геймификация). Проверяются после каждой игры и просмотра карты."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .models import CATEGORY_NAMES, KIND_MAP
from .question_generator import MODE_DAILY, MODE_DUEL, MODE_NAMES, MODE_TIMED, MODE_TRAVEL
from .quiz_engine import SessionSummary
from .stats_store import StatsStore


@dataclass(frozen=True)
class Achievement:
    code: str
    title: str
    description: str
    icon: str
    check: Callable[[Optional[SessionSummary], StatsStore, int], bool]


def _main(s: Optional[SessionSummary]):
    return s.players[0] if s and s.players else None


ACHIEVEMENTS = [
    Achievement("first_game", "Первый шаг", "Завершить первую игру", "🏁",
                lambda s, st, n: st.totals()["games"] >= 1),
    Achievement("perfect", "Без единой ошибки", "Ответить верно на все вопросы игры (от 10 вопросов)", "💎",
                lambda s, st, n: bool(s) and len(s.results) >= 10 and all(r.correct for r in s.results)),
    Achievement("streak5", "Серия ×5", "5 верных ответов подряд", "🔥",
                lambda s, st, n: bool(_main(s)) and max(p.best_streak for p in s.players) >= 5),
    Achievement("streak10", "Серия ×10", "10 верных ответов подряд", "⚡",
                lambda s, st, n: bool(_main(s)) and max(p.best_streak for p in s.players) >= 10),
    Achievement("speedster", "Молния", "15 верных ответов в режиме «На время»", "⏱",
                lambda s, st, n: bool(s) and s.mode == MODE_TIMED and _main(s).correct >= 15),
    Achievement("explorer", "Путешественник", "Открыть карточки всех регионов на карте", "🧭",
                lambda s, st, n: len(st.viewed_regions()) >= n),
    Achievement("duelist", "Дуэлянт", "Сыграть дуэль", "⚔",
                lambda s, st, n: bool(s) and s.mode == MODE_DUEL),
    Achievement("daily", "Каждый день", "Пройти ежедневный челлендж", "📅",
                lambda s, st, n: bool(s) and s.mode == MODE_DAILY),
    Achievement("navigator", "Штурман", "Пройти путешествие и верно найти на карте все остановки", "🗺",
                lambda s, st, n: bool(s) and s.mode == MODE_TRAVEL
                and len([r for r in s.results if r.question.kind == KIND_MAP]) >= 5
                and all(r.correct for r in s.results if r.question.kind == KIND_MAP)),
    Achievement("all_modes", "Универсал", "Сыграть во всех режимах", "🎓",
                lambda s, st, n: len(st.modes_played()) >= len(MODE_NAMES)),
    Achievement("master", "Знаток Казахстана", "80% верных ответов во всех темах (от 5 ответов в каждой)", "🏆",
                lambda s, st, n: st.categories_mastered() >= set(CATEGORY_NAMES)),
]


def check_achievements(stats: StatsStore, region_count: int,
                       summary: Optional[SessionSummary] = None) -> list[Achievement]:
    """Возвращает только НОВЫЕ достижения, полученные сейчас."""
    new = []
    for a in ACHIEVEMENTS:
        if a.code in stats.unlocked():
            continue
        if a.check(summary, stats, region_count) and stats.unlock(a.code):
            new.append(a)
    return new
