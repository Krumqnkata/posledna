"""Тесте от 108 карти: създаване, разбъркване, теглене.

Модулът е чиста логика, без нищо от Django.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Optional

COLORS = ("red", "yellow", "green", "blue")
COLOR_NAMES = {
    "red": "червено",
    "yellow": "жълто",
    "green": "зелено",
    "blue": "синьо",
}

NUMBER = "number"
SKIP = "skip"
REVERSE = "reverse"
DRAW2 = "draw2"
WILD = "wild"
WILD4 = "wild4"

ACTION_KINDS = (SKIP, REVERSE, DRAW2)
WILD_KINDS = (WILD, WILD4)

KIND_NAMES = {
    SKIP: "Пропусни",
    REVERSE: "Обърни",
    DRAW2: "+2",
    WILD: "Смяна на цвят",
    WILD4: "+4 и смяна на цвят",
}


@dataclass(frozen=True)
class Card:
    id: int
    kind: str
    color: Optional[str] = None  # None за картите за смяна на цвят
    value: Optional[int] = None  # само за числата

    @property
    def is_wild(self) -> bool:
        return self.kind in WILD_KINDS

    @property
    def points(self) -> int:
        if self.kind == NUMBER:
            return int(self.value)
        if self.kind in ACTION_KINDS:
            return 20
        return 50

    def same_face(self, other: "Card") -> bool:
        """Идентична карта (за скачане извън ред): същият цвят и същият символ/число."""
        return (
            not self.is_wild
            and self.kind == other.kind
            and self.color == other.color
            and self.value == other.value
        )

    def label(self) -> str:
        if self.kind == NUMBER:
            name = str(self.value)
        else:
            name = KIND_NAMES[self.kind]
        if self.color:
            return f"{name} ({COLOR_NAMES[self.color]})"
        return name

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "color": self.color, "value": self.value}


def build_deck() -> list[Card]:
    """Връща всички 108 карти в подреден вид с уникални id."""
    cards: list[Card] = []
    next_id = 0

    def add(kind: str, color: Optional[str] = None, value: Optional[int] = None) -> None:
        nonlocal next_id
        cards.append(Card(id=next_id, kind=kind, color=color, value=value))
        next_id += 1

    for color in COLORS:
        add(NUMBER, color, 0)
        for value in range(1, 10):
            add(NUMBER, color, value)
            add(NUMBER, color, value)
        for kind in ACTION_KINDS:
            add(kind, color)
            add(kind, color)
    for _ in range(4):
        add(WILD)
    for _ in range(4):
        add(WILD4)
    return cards


class Deck:
    """Тесте за теглене и купчина с изиграни карти."""

    def __init__(self, rng: Optional[random.Random] = None, cards: Optional[list[Card]] = None):
        self.rng = rng or random.Random()
        self.draw_pile: list[Card] = list(cards) if cards is not None else build_deck()
        self.discard: list[Card] = []
        if cards is None:
            self.shuffle()

    def shuffle(self) -> None:
        self.rng.shuffle(self.draw_pile)

    @property
    def top(self) -> Optional[Card]:
        return self.discard[-1] if self.discard else None

    def put_on_discard(self, card: Card) -> None:
        self.discard.append(card)

    def recycle(self) -> bool:
        """Купчината без горната карта се разбърква и става ново тесте."""
        if len(self.discard) <= 1:
            return False
        top = self.discard.pop()
        self.draw_pile = self.discard + self.draw_pile
        self.discard = [top]
        self.shuffle()
        return True

    def draw_one(self) -> tuple[Optional[Card], bool]:
        """Тегли една карта. Връща (карта или None, дали тестето е разбъркано наново)."""
        recycled = False
        if not self.draw_pile:
            recycled = self.recycle()
        if not self.draw_pile:
            return None, recycled
        return self.draw_pile.pop(), recycled

    def draw(self, n: int) -> tuple[list[Card], bool]:
        drawn: list[Card] = []
        recycled_any = False
        for _ in range(n):
            card, recycled = self.draw_one()
            recycled_any = recycled_any or recycled
            if card is None:
                break
            drawn.append(card)
        return drawn, recycled_any

    def __len__(self) -> int:
        return len(self.draw_pile)
