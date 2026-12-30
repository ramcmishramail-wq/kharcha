"""Choosing a category: first the person's rules, then what past choices suggest."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from typing import Protocol

from kharcha.merchants import words_of
from kharcha.models import Rule

MIN_CONFIDENCE = 0.8
SMOOTHING = 0.01


class Categorisable(Protocol):
    """What a rule or the classifier needs to know. Both stored and previewed rows fit."""

    @property
    def description(self) -> str: ...
    @property
    def merchant(self) -> str: ...
    @property
    def amount_paise(self) -> int: ...


@dataclass(frozen=True)
class Line:
    description: str
    merchant: str
    amount_paise: int


@dataclass(frozen=True)
class Choice:
    category_id: int
    source: str
    confidence: float | None = None


@dataclass(frozen=True)
class PlainRule:
    match: str
    pattern: str
    direction: str
    min_paise: int | None
    max_paise: int | None
    category_id: int


def _plain(rule: Rule) -> PlainRule:
    return PlainRule(**{f.name: getattr(rule, f.name) for f in fields(PlainRule)})


def rule_matches(rule: Rule | PlainRule, item: Categorisable) -> bool:
    if rule.direction == "out" and item.amount_paise >= 0:
        return False
    if rule.direction == "in" and item.amount_paise <= 0:
        return False
    size = abs(item.amount_paise)
    if rule.min_paise is not None and size < rule.min_paise:
        return False
    if rule.max_paise is not None and size > rule.max_paise:
        return False
    if rule.match == "merchant":
        return rule.pattern.casefold() == item.merchant.casefold()
    if rule.match == "regex":
        return re.search(rule.pattern, item.description, re.IGNORECASE) is not None
    return contains_word(item.description, rule.pattern)


def contains_word(text: str, pattern: str) -> bool:
    """Whether the pattern appears at the start of a word, so JIO is not found inside AJIO.

    The end is left open, because banks run words together: AMAZON should find AMAZONPAY.
    """
    where, wanted = text.casefold(), pattern.casefold()
    at = where.find(wanted)
    while at >= 0:
        if at == 0 or not (where[at - 1].isalpha() and wanted[:1].isalpha()):
            return True
        at = where.find(wanted, at + 1)
    return False


class Learner:
    """A naive Bayes classifier over the words in a narration and the direction of the money.

    It only speaks when it has seen at least one of the words before. Without that check the most
    common category would win every unfamiliar narration, with a confident looking score.
    """

    def __init__(self, examples: Iterable[tuple[Categorisable, int]]) -> None:
        self._docs: Counter[int] = Counter()
        self._words: defaultdict[int, Counter[str]] = defaultdict(Counter)
        self._vocabulary: set[str] = set()
        seen: set[tuple[str, int]] = set()
        for item, category in examples:
            # Thirty identical orders teach no more about the words than one does.
            key = (item.merchant, category)
            if key in seen:
                continue
            seen.add(key)
            self._docs[category] += 1
            for word in self._features(item):
                self._words[category][word] += 1
                self._vocabulary.add(word)

    @staticmethod
    def _features(item: Categorisable) -> set[str]:
        return words_of(item.description) | {"<in>" if item.amount_paise > 0 else "<out>"}

    def predict(self, item: Categorisable) -> tuple[int, float] | None:
        known = self._features(item) & self._vocabulary
        if not known - {"<in>", "<out>"} or len(self._docs) < 2:
            return None
        total = sum(self._docs.values())
        scores: dict[int, float] = {}
        for category, count in self._docs.items():
            # The chance that a merchant in this category carries the word. The smoothing is light
            # because one telling word, such as COFFEE, should be able to settle it.
            scores[category] = math.log(count / total) + sum(
                math.log((self._words[category][word] + SMOOTHING) / (count + 2 * SMOOTHING))
                for word in known
            )
        top = max(scores.values())
        weights = {category: math.exp(score - top) for category, score in scores.items()}
        best = max(weights, key=lambda category: weights[category])
        return best, weights[best] / sum(weights.values())


class Categoriser:
    def __init__(self, rules: Sequence[Rule], learner: Learner) -> None:
        ordered = sorted(rules, key=lambda rule: (rule.position, rule.id))
        # Reading a database object is slow, and this happens for every rule on every transaction.
        self._rules = [_plain(rule) for rule in ordered]
        self._learner = learner

    def choose(self, item: Categorisable) -> Choice | None:
        for rule in self._rules:
            if rule_matches(rule, item):
                return Choice(rule.category_id, "rule")
        guess = self._learner.predict(item)
        if guess and guess[1] >= MIN_CONFIDENCE:
            return Choice(guess[0], "learned", round(guess[1], 3))
        return None
