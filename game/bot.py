"""Бот играч. Чиста логика, без Django.

choose_action() връща намерение във формата, която rooms.py изпълнява:
    {"action": "play", "card_id": .., "chosen_color": .., "target_id": .., "call_uno": bool}
    {"action": "draw"} / {"action": "pass"} / {"action": "challenge"}
Ботът вижда само собствената си ръка и публичната информация.
"""
from __future__ import annotations

import random
from collections import Counter
from typing import Optional

from .deck import COLORS, DRAW2, NUMBER, SKIP, WILD, WILD4, Card
from .engine import Game

EASY = "easy"
NORMAL = "normal"
LEVELS = (EASY, NORMAL)


def _legal_cards(game: Game, player_id: str) -> list[Card]:
    player = game.player(player_id)
    return [c for c in player.hand if game.is_playable(c, player)]


def _best_color(hand: list[Card], exclude: Optional[Card] = None, rng=None) -> str:
    counts = Counter(c.color for c in hand if c.color and c is not exclude)
    if not counts:
        return (rng or random).choice(COLORS)
    best = max(counts.values())
    # стабилен избор при равенство: първият по реда в COLORS
    return next(color for color in COLORS if counts.get(color) == best)


def _target(game: Game, player_id: str, rng, smart: bool) -> Optional[str]:
    others = [p for p in game.players if p.id != player_id]
    if not others:
        return None
    if smart:
        return min(others, key=lambda p: len(p.hand)).id
    return rng.choice(others).id


def choose_action(game: Game, player_id: str, level: str = NORMAL, rng=None) -> dict:
    rng = rng or random.Random()
    player = game.player(player_id)
    legal = _legal_cards(game, player_id)

    # Наказание за теглене чака: трупане, оспорване или теглене.
    if game.pending_draw > 0:
        if legal:
            return _play(game, player_id, legal[0], level, rng)
        if level == NORMAL and game.can_challenge(player_id) and rng.random() < 0.25:
            return {"action": "challenge"}
        return {"action": "draw"}

    if not legal:
        if game.drawn_card_id is not None:
            return {"action": "pass"}
        return {"action": "draw"}

    if level == EASY:
        return _play(game, player_id, legal[0], level, rng)

    # Нормален бот: не блъфира с +4.
    honest = [
        c for c in legal
        if c.kind != WILD4 or not game.has_color(player, game.color, exclude_id=c.id)
    ]
    if not honest:
        return {"action": "pass"} if game.drawn_card_id is not None else {"action": "draw"}

    next_player = game.players[game.next_index(game.current)]
    threatened = len(next_player.hand) <= 2
    color_counts = Counter(c.color for c in player.hand if c.color)

    def score(c: Card) -> tuple:
        is_wild = c.kind in (WILD, WILD4)
        attack = c.kind in (DRAW2, SKIP) and threatened
        return (
            0 if attack else 1,  # първо атака, ако следващият е близо до победа
            1 if is_wild else 0,  # картите за смяна на цвят - накрая
            -color_counts.get(c.color, 0),  # от цвета, от който има най-много
            -(c.points if c.kind == NUMBER else 10),  # изхвърля по-скъпите числа
        )

    choice = min(honest, key=score)
    return _play(game, player_id, choice, level, rng)


def _play(game: Game, player_id: str, card: Card, level: str, rng) -> dict:
    player = game.player(player_id)
    smart = level == NORMAL
    action = {"action": "play", "card_id": card.id, "chosen_color": None, "target_id": None}
    if card.is_wild:
        action["chosen_color"] = _best_color(player.hand, exclude=card, rng=rng) if smart else rng.choice(COLORS)
    if card.kind == NUMBER and card.value == 7 and game.rules.seven_zero:
        action["target_id"] = _target(game, player_id, rng, smart)
    # Нормалният бот винаги вика; лесният понякога забравя.
    action["call_uno"] = len(player.hand) == 2 and (smart or rng.random() < 0.5)
    return action


def should_catch(level: str, rng=None) -> bool:
    rng = rng or random.Random()
    return level == NORMAL or rng.random() < 0.3
