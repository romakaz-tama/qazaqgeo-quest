"""Нейросеть, которая предсказывает, ответит ли игрок верно на вопрос.

Зачем: тренажёр подбирает задания «по силам» — не слишком лёгкие (скучно)
и не слишком трудные (обидно). Сеть оценивает шанс верного ответа, а генератор
чаще даёт вопросы с шансом около 65 % и вопросы по слабым регионам.

Всё написано на чистом Python (без numpy), чтобы каждую строку можно было
объяснить на защите:

    признаки вопроса и игрока (18 чисел)
        → скрытый слой: 12 нейронов, функция активации tanh
        → выход: 1 нейрон, сигмоида → вероятность от 0 до 1

Обучение — градиентный спуск по ошибке «логистическая потеря» (log loss)
с обратным распространением ошибки. Примеры для обучения — ответы всех игроков
из базы SQLite. Важно: признаки для каждого ответа считаются только по тем
ответам, которые были ДО него (как будто мы угадываем будущее), иначе сеть
«подсматривала» бы правильный ответ и проверка точности была бы нечестной.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .models import CATEGORY_NAMES, KIND_CHOICE, KIND_MAP, KIND_PHOTO

CATEGORIES = list(CATEGORY_NAMES)                 # 6 тем
KINDS = [KIND_CHOICE, KIND_PHOTO, KIND_MAP]       # 3 вида заданий
FEATURE_NAMES = (
    [f"тема: {CATEGORY_NAMES[c]}" for c in CATEGORIES]
    + ["вид: выбор", "вид: фото", "вид: карта"]
    + ["сложность", "расширенная база",
       "точность игрока", "опыт игрока",
       "точность по региону", "опыт по региону",
       "точность по теме",
       "уже видел вопрос", "прошлый ответ на вопрос",
       "лёгкость вопроса для всех"]
)
N_FEATURES = len(FEATURE_NAMES)                   # 18
HIDDEN = 12
MIN_TRAINED = 30          # раньше этого числа ответов прогнозу доверять рано
TARGET_CHANCE = 0.65      # «зона ближайшего развития»: чаще всего даём такие вопросы


def sigmoid(z: float) -> float:
    if z < -35:           # защита от переполнения math.exp
        return 0.0
    if z > 35:
        return 1.0
    return 1.0 / (1.0 + math.exp(-z))


def _rate(correct: int, total: int) -> float:
    """Сглаженная доля верных (правило Лапласа): без данных — 0.5, а не 0 или 1.
    Переводим в диапазон от −1 до 1, чтобы сети было удобнее учиться."""
    return ((correct + 1) / (total + 2) - 0.5) * 2


def _exp(total: int) -> float:
    """Опыт: 0 ответов → 0, 10 → 0.6, 100 → 1 (логарифм, чтобы большие числа не «перевешивали»)."""
    return min(1.0, math.log1p(total) / math.log1p(100))


# ---------------------------------------------------------------- память игрока
@dataclass
class Counter:
    correct: int = 0
    total: int = 0
    last: int = 0           # +1 — последний ответ верный, −1 — неверный, 0 — не отвечал

    def add(self, ok: bool):
        self.total += 1
        self.correct += int(ok)
        self.last = 1 if ok else -1


@dataclass
class Profile:
    """Что известно об одном игроке: сколько раз и как он отвечал."""
    overall: Counter = field(default_factory=Counter)
    region: dict = field(default_factory=dict)
    category: dict = field(default_factory=dict)
    question: dict = field(default_factory=dict)

    @staticmethod
    def _get(d: dict, key) -> Counter:
        if key not in d:
            d[key] = Counter()
        return d[key]

    def add(self, question_id: str, category: str, region_id: Optional[str], ok: bool):
        self.overall.add(ok)
        self._get(self.category, category).add(ok)
        self._get(self.question, question_id).add(ok)
        if region_id:
            self._get(self.region, region_id).add(ok)


@dataclass
class Memory:
    """Профили всех игроков + насколько каждый вопрос лёгок для всех вместе."""
    players: dict = field(default_factory=dict)
    question_all: dict = field(default_factory=dict)

    def profile(self, player: str) -> Profile:
        if player not in self.players:
            self.players[player] = Profile()
        return self.players[player]

    def add(self, player: str, question_id: str, category: str, region_id: Optional[str], ok: bool):
        self.profile(player).add(question_id, category, region_id, ok)
        Profile._get(self.question_all, question_id).add(ok)


@dataclass(frozen=True)
class Item:
    """Описание задания, достаточное для сети (подходит и вопрос, и строка из базы)."""
    id: str
    category: str
    kind: str
    difficulty: int
    region_id: Optional[str]

    @classmethod
    def of(cls, q) -> "Item":
        return cls(q.id, q.category, q.kind, q.difficulty, q.region_id)


def features(item: Item, profile: Profile, memory: Memory) -> list[float]:
    """Превращает «вопрос + игрок» в 18 чисел. Порядок совпадает с FEATURE_NAMES."""
    x = [1.0 if item.category == c else 0.0 for c in CATEGORIES]
    x += [1.0 if item.kind == k else 0.0 for k in KINDS]
    x.append((max(1, min(3, item.difficulty)) - 2) / 1.0)
    x.append(1.0 if item.id.startswith("wd_") else 0.0)
    o = profile.overall
    x += [_rate(o.correct, o.total), _exp(o.total)]
    r = profile.region.get(item.region_id) or Counter()
    x += [_rate(r.correct, r.total), _exp(r.total)]
    c = profile.category.get(item.category) or Counter()
    x.append(_rate(c.correct, c.total))
    q = profile.question.get(item.id) or Counter()
    x += [_exp(q.total), float(q.last)]
    a = memory.question_all.get(item.id) or Counter()
    x.append(_rate(a.correct, a.total))
    return x


# ---------------------------------------------------------------- сама сеть
class NeuralNet:
    """Двухслойная сеть: N_FEATURES → HIDDEN (tanh) → 1 (сигмоида)."""

    def __init__(self, n_in: int = N_FEATURES, hidden: int = HIDDEN, seed: int = 42):
        rnd = random.Random(seed)
        # Начальные веса — небольшие случайные числа (инициализация Ксавье)
        lim1, lim2 = math.sqrt(6 / (n_in + hidden)), math.sqrt(6 / (hidden + 1))
        self.w1 = [[rnd.uniform(-lim1, lim1) for _ in range(n_in)] for _ in range(hidden)]
        self.b1 = [0.0] * hidden
        self.w2 = [rnd.uniform(-lim2, lim2) for _ in range(hidden)]
        self.b2 = math.log(0.6 / 0.4)      # без опыта сеть предполагает ~60 % верных ответов

    # прямой проход: считаем ответ сети
    def _hidden(self, x: list[float]) -> list[float]:
        return [math.tanh(sum(w * xi for w, xi in zip(row, x)) + b) for row, b in zip(self.w1, self.b1)]

    def predict(self, x: list[float]) -> float:
        h = self._hidden(x)
        return sigmoid(sum(w * hi for w, hi in zip(self.w2, h)) + self.b2)

    # обратный проход: подправляем веса так, чтобы ошибка стала меньше
    def train_one(self, x: list[float], y: float, lr: float = 0.05, l2: float = 1e-4) -> float:
        h = self._hidden(x)
        p = sigmoid(sum(w * hi for w, hi in zip(self.w2, h)) + self.b2)
        d_out = p - y                           # производная log loss по входу сигмоиды
        for j, hj in enumerate(h):
            d_h = d_out * self.w2[j] * (1 - hj * hj)       # производная tanh: 1 − tanh²
            self.w2[j] -= lr * (d_out * hj + l2 * self.w2[j])
            row = self.w1[j]
            for i, xi in enumerate(x):
                if xi:
                    row[i] -= lr * (d_h * xi + l2 * row[i])
            self.b1[j] -= lr * d_h
        self.b2 -= lr * d_out
        p = min(max(p, 1e-7), 1 - 1e-7)
        return -(y * math.log(p) + (1 - y) * math.log(1 - p))

    def to_dict(self) -> dict:
        return {"w1": self.w1, "b1": self.b1, "w2": self.w2, "b2": self.b2}

    @classmethod
    def from_dict(cls, d: dict) -> "NeuralNet":
        net = cls(n_in=len(d["w1"][0]), hidden=len(d["w1"]))
        net.w1, net.b1, net.w2, net.b2 = d["w1"], d["b1"], d["w2"], d["b2"]
        return net


# ---------------------------------------------------------------- обучение и проверка
def replay(rows: Iterable[tuple]) -> tuple[list, Memory]:
    """rows — ответы по порядку: (игрок, id вопроса, тема, вид, сложность, регион, верно).
    Возвращает примеры (признаки, ответ) и память после всех ответов."""
    memory, samples = Memory(), []
    for player, qid, cat, kind, diff, region, ok in rows:
        item = Item(qid, cat, kind or KIND_CHOICE, diff or 2, region)
        samples.append((features(item, memory.profile(player), memory), float(ok)))
        memory.add(player, qid, cat, region, bool(ok))       # только ПОСЛЕ расчёта признаков
    return samples, memory


def evaluate(net: NeuralNet, samples: list) -> dict:
    """Точность прогноза и сравнение с простым правилом «всегда отвечают как в среднем»."""
    if not samples:
        return {"samples": 0}
    loss = hits = 0.0
    mean = sum(y for _, y in samples) / len(samples)
    base_loss = base_hits = 0.0
    for x, y in samples:
        p = min(max(net.predict(x), 1e-7), 1 - 1e-7)
        loss -= y * math.log(p) + (1 - y) * math.log(1 - p)
        hits += (p >= 0.5) == (y == 1)
        m = min(max(mean, 1e-7), 1 - 1e-7)
        base_loss -= y * math.log(m) + (1 - y) * math.log(1 - m)
        base_hits += (m >= 0.5) == (y == 1)
    n = len(samples)
    return {"samples": n, "accuracy": round(hits / n, 3), "loss": round(loss / n, 4),
            "baseline_accuracy": round(base_hits / n, 3), "baseline_loss": round(base_loss / n, 4)}


def train(net: NeuralNet, samples: list, epochs: int = 12, lr: float = 0.05, seed: int = 1) -> float:
    """Несколько проходов по примерам в случайном порядке. Возвращает среднюю ошибку последнего прохода."""
    rnd = random.Random(seed)
    order = list(range(len(samples)))
    loss = 0.0
    for epoch in range(epochs):
        rnd.shuffle(order)
        step = lr / (1 + epoch * 0.15)          # шаг обучения постепенно уменьшается
        loss = sum(net.train_one(*samples[i], lr=step) for i in order) / max(1, len(order))
    return loss


# ---------------------------------------------------------------- для программы
class KnowledgeModel:
    """Нейросеть + память игроков: то, чем пользуется остальная программа."""

    VERSION = 1

    def __init__(self, net: Optional[NeuralNet] = None, trained_on: int = 0, metrics: Optional[dict] = None):
        self.net = net or NeuralNet()
        self.trained_on = trained_on           # на скольких ответах училась сеть
        self.metrics = metrics or {}
        self.memory = Memory()

    @property
    def ready(self) -> bool:
        return self.trained_on >= MIN_TRAINED

    def chance(self, player: str, question) -> float:
        return self.net.predict(features(Item.of(question), self.memory.profile(player), self.memory))

    def observe(self, player: str, question, ok: bool, learn: bool = True):
        """Игрок ответил: сеть сразу чуть-чуть учится на этом ответе, память обновляется."""
        item = Item.of(question)
        if learn:
            self.net.train_one(features(item, self.memory.profile(player), self.memory), float(ok), lr=0.03)
            self.trained_on += 1
        self.memory.add(player, item.id, item.category, item.region_id, ok)

    def remember(self, rows: Iterable[tuple]):
        """Загрузить в память прошлые ответы без обучения (быстро, при запуске программы)."""
        self.memory = Memory()
        for player, qid, cat, _kind, _diff, region, ok in rows:
            self.memory.add(player, qid, cat, region, bool(ok))

    def fit(self, rows: list, epochs: int = 12) -> dict:
        """Обучение с нуля на всех ответах. Последние 20 % ответов не участвуют в обучении,
        на них проверяем точность (проверочная выборка), затем доучиваем на всех."""
        samples, memory = replay(rows)
        self.memory = memory
        if len(samples) < 10:
            self.metrics = {"samples": len(samples)}
            return self.metrics
        cut = int(len(samples) * 0.8)
        probe = NeuralNet()
        train(probe, samples[:cut], epochs)
        self.metrics = evaluate(probe, samples[cut:])
        self.net = NeuralNet()
        train(self.net, samples, epochs)
        self.trained_on = len(samples)
        return self.metrics

    def weights_for(self, player: str, questions: list) -> list[float]:
        """Вес вопроса при выборе: максимален при шансе около TARGET_CHANCE."""
        out = []
        for q in questions:
            p = self.chance(player, q)
            out.append(0.2 + math.exp(-((p - TARGET_CHANCE) / 0.22) ** 2))
        return out

    def importance(self) -> list[tuple[str, float]]:
        """Насколько сильно каждый признак влияет на ответ сети (сумма |весов| через скрытый слой)."""
        scores = []
        for i, name in enumerate(FEATURE_NAMES):
            scores.append((name, sum(abs(row[i] * w) for row, w in zip(self.net.w1, self.net.w2))))
        total = sum(s for _, s in scores) or 1.0
        return sorted(((n, round(s / total, 3)) for n, s in scores), key=lambda t: -t[1])

    def to_dict(self) -> dict:
        return {"version": self.VERSION, "net": self.net.to_dict(), "trained_on": self.trained_on,
                "metrics": self.metrics}

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "KnowledgeModel":
        try:
            if not d or d.get("version") != cls.VERSION:
                return cls()
            net = NeuralNet.from_dict(d["net"])
            if len(net.w1[0]) != N_FEATURES:
                return cls()
            return cls(net, int(d.get("trained_on", 0)), d.get("metrics") or {})
        except (KeyError, IndexError, TypeError, ValueError):
            return cls()                       # испорченные веса — начинаем заново
