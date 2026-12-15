"""Лични настройки на играча: стойности по подразбиране и валидация.

Гостите пазят настройките си в localStorage, регистрираните - в Profile.prefs.
"""
from __future__ import annotations

from .engine import TIMER_CHOICES

CHOICES = {
    "theme": ("dark", "light", "auto"),
    "card_size": ("s", "m", "l"),
    "card_back": ("classic", "waves", "stars", "mono"),
    "table": ("teal", "night", "plum", "wine"),
    "animations": ("normal", "fast", "off"),
    "sort_hand": ("none", "color", "number"),
}
BOOLS = ("high_contrast", "sound_play", "sound_turn", "sound_chat", "confirm_play", "auto_shout")

DEFAULT_PREFS = {
    "theme": "dark",
    "card_size": "m",
    "card_back": "classic",
    "table": "teal",
    "high_contrast": False,
    "volume": 70,
    "sound_play": True,
    "sound_turn": True,
    "sound_chat": True,
    "animations": "normal",
    "sort_hand": "color",
    "confirm_play": False,
    "auto_shout": False,
}

DEFAULT_ROOM_RULES = {
    "target_score": 500,
    "turn_timer": 0,
    "stacking": False,
    "seven_zero": False,
    "jump_in": False,
    "draw_until_playable": False,
    "challenge": True,
}

AVATAR_COLORS = (
    "#2dd4bf", "#38bdf8", "#818cf8", "#c084fc", "#f472b6",
    "#fb7185", "#fb923c", "#facc15", "#a3e635", "#34d399",
)
AVATAR_EMOJIS = ("", "🦊", "🐻", "🐼", "🦉", "🐸", "🐙", "🦁", "🐯", "🐨", "🐧", "🦄", "🐲", "🌵", "⚡", "🎩", "🍀", "⭐")


def clean_prefs(data) -> dict:
    """Връща пълен речник с валидни стойности; невалидните се заменят с подразбиращите се."""
    result = dict(DEFAULT_PREFS)
    if not isinstance(data, dict):
        return result
    for key, options in CHOICES.items():
        if data.get(key) in options:
            result[key] = data[key]
    for key in BOOLS:
        if isinstance(data.get(key), bool):
            result[key] = data[key]
    volume = data.get("volume")
    if isinstance(volume, int) and not isinstance(volume, bool) and 0 <= volume <= 100:
        result["volume"] = volume
    rules = clean_room_rules(data.get("room_rules"))
    if rules != DEFAULT_ROOM_RULES or "room_rules" in data:
        result["room_rules"] = rules
    return result


def clean_room_rules(data) -> dict:
    result = dict(DEFAULT_ROOM_RULES)
    if not isinstance(data, dict):
        return result
    score = data.get("target_score")
    if isinstance(score, int) and not isinstance(score, bool) and 50 <= score <= 5000:
        result["target_score"] = score
    timer = data.get("turn_timer")
    if isinstance(timer, int) and not isinstance(timer, bool) and timer in TIMER_CHOICES:
        result["turn_timer"] = timer
    for key in ("stacking", "seven_zero", "jump_in", "draw_until_playable", "challenge"):
        if isinstance(data.get(key), bool):
            result[key] = data[key]
    return result
