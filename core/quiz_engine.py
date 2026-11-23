"""Игровая сессия: очередь вопросов, проверка ответов, баллы, серии, таймер."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import config
from .models import KIND_MAP, Question


class InvalidAnswerError(ValueError):
    """Пустой или недопустимый ответ."""


class SessionFinishedError(RuntimeError):
    """Попытка ответить после окончания игры."""


@dataclass
class AnswerResult:
    question: Question
    player: str
    given: str
    correct: bool
    points: int
    correct_answer: str
    explanation: str
    base_points: int = 0        # баллы за сложность
    bonus: int = 0              # бонус за серию
    streak: int = 0             # серия после этого ответа


@dataclass
class PlayerScore:
    name: str
    score: int = 0
    correct: int = 0
    answered: int = 0
    streak: int = 0
    best_streak: int = 0

    @property
    def accuracy(self) -> float:
        return self.correct / self.answered if self.answered else 0.0


@dataclass
class SessionSummary:
    mode: str
    players: list
    duration: float
    results: list = field(default_factory=list)

    @property
    def winner(self) -> Optional[str]:
        """Имя победителя дуэли или None при ничьей / одном игроке."""
        if len(self.players) < 2:
            return None
        ranked = sorted(self.players, key=lambda p: p.score, reverse=True)
        return None if ranked[0].score == ranked[1].score else ranked[0].name

    @property
    def total_score(self) -> int:
        return sum(p.score for p in self.players)


class QuizSession:
    """Одна игра. Не знает об интерфейсе: UI вызывает submit() и читает состояние.

    answer_formatter — функция, превращающая служебный ответ (например, id
    региона в вопросах на карте) в понятный текст для пользователя.
    """

    def __init__(self, questions: list[Question], mode: str, players: Optional[list[str]] = None,
                 time_limit: Optional[float] = None, clock: Callable[[], float] = time.monotonic,
                 answer_formatter: Optional[Callable[[Question, str], str]] = None):
        if not questions:
            raise ValueError("Нет вопросов для игры")
        names = [n.strip() for n in (players or ["Игрок"])]
        if any(not n for n in names):
            raise InvalidAnswerError("Имя игрока не может быть пустым")
        if len(set(names)) != len(names):
            raise InvalidAnswerError("Имена игроков должны различаться")
        self.questions = list(questions)
        self.mode = mode
        self.players = [PlayerScore(n) for n in names]
        self.time_limit = time_limit
        self._clock = clock
        self._format = answer_formatter or (lambda q, a: a)
        self.started_at = clock()
        self.index = 0
        self.results: list[AnswerResult] = []
        self._stopped = False

    # ---------- состояние ----------
    @property
    def current_question(self) -> Optional[Question]:
        return None if self.finished else self.questions[self.index]

    @property
    def current_player(self) -> PlayerScore:
        return self.players[self.index % len(self.players)]

    @property
    def time_left(self) -> Optional[float]:
        if self.time_limit is None:
            return None
        return max(0.0, self.time_limit - (self._clock() - self.started_at))

    @property
    def finished(self) -> bool:
        if self._stopped or self.index >= len(self.questions):
            return True
        return self.time_left == 0.0

    @property
    def progress(self) -> tuple[int, int]:
        return self.index + 1, len(self.questions)

    # ---------- действия ----------
    def submit(self, answer) -> AnswerResult:
        if self.finished:
            raise SessionFinishedError("Игра уже завершена")
        if answer is None or not str(answer).strip():
            raise InvalidAnswerError("Выберите вариант ответа")
        q = self.questions[self.index]
        given = str(answer).strip()
        if q.kind != KIND_MAP and given not in q.options:
            raise InvalidAnswerError("Такого варианта нет среди ответов")

        player = self.current_player
        correct = q.is_correct(given)
        base = bonus = 0
        player.answered += 1
        if correct:
            player.correct += 1
            player.streak += 1
            player.best_streak = max(player.best_streak, player.streak)
            base = q.points
            bonus = self._streak_bonus(player.streak)
            player.score += base + bonus
        else:
            player.streak = 0

        result = AnswerResult(
            question=q, player=player.name, given=self._format(q, given), correct=correct,
            points=base + bonus, correct_answer=self._format(q, q.answer), explanation=q.explanation,
            base_points=base, bonus=bonus, streak=player.streak,
        )
        self.results.append(result)
        self.index += 1
        return result

    def skip(self) -> AnswerResult:
        """Пропуск засчитывается как ошибка, но без исключения."""
        if self.finished:
            raise SessionFinishedError("Игра уже завершена")
        q = self.questions[self.index]
        player = self.current_player
        player.answered += 1
        player.streak = 0
        result = AnswerResult(q, player.name, "—", False, 0, self._format(q, q.answer), q.explanation)
        self.results.append(result)
        self.index += 1
        return result

    @property
    def next_bonus(self) -> int:
        """Бонус, который получит текущий игрок, если ответит верно (для подсказки в игре)."""
        return 0 if self.finished else self._streak_bonus(self.current_player.streak + 1)

    def stop(self):
        self._stopped = True

    def summary(self) -> SessionSummary:
        return SessionSummary(mode=self.mode, players=self.players,
                              duration=round(self._clock() - self.started_at, 1),
                              results=list(self.results))

    @staticmethod
    def _streak_bonus(streak: int) -> int:
        if streak < config.STREAK_BONUS_FROM:
            return 0
        bonus = (streak - config.STREAK_BONUS_FROM + 1) * config.STREAK_BONUS
        return min(bonus, config.STREAK_BONUS_MAX)
