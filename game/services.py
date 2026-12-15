"""Синхронни операции с базата. От асинхронен код се викат през database_sync_to_async."""
from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.db.models import F

from .models import (
    HOUSE_RULE_NAMES,
    BannedName,
    GameRecord,
    GameSettings,
    PlayerResult,
    PlayerStats,
    Profile,
    RoomSnapshot,
)
from .prefs import AVATAR_COLORS, clean_prefs

_banned_cache: dict = {"words": [], "loaded": 0.0}
BANNED_TTL = 30


def banned_words() -> list[str]:
    now = time.monotonic()
    if now - _banned_cache["loaded"] > BANNED_TTL:
        _banned_cache["words"] = [w for w in BannedName.objects.values_list("word", flat=True) if w]
        _banned_cache["loaded"] = now
    return _banned_cache["words"]


def reset_banned_cache() -> None:
    _banned_cache["loaded"] = 0.0


def load_default_rules() -> dict:
    return GameSettings.load().rules_dict()


def load_settings() -> GameSettings:
    return GameSettings.load()


# ------------------------------------------------------------------ филтри
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏ -‮⁦-⁩]")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class InvalidInput(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def clean_name(raw, banned: list[str]) -> str:
    if not isinstance(raw, str):
        raise InvalidInput("Въведи име.")
    name = _normalize(raw)
    if not name:
        raise InvalidInput("Въведи име.")
    if len(name) > settings.GAME_NAME_MAX:
        raise InvalidInput(f"Името може да е до {settings.GAME_NAME_MAX} символа.")
    lowered = name.lower()
    if any(word in lowered for word in banned):
        raise InvalidInput("Това име не е позволено.")
    return name


def clean_chat(raw, banned: list[str]) -> str:
    if not isinstance(raw, str):
        raise InvalidInput("Невалидно съобщение.")
    text = _normalize(raw)
    if not text:
        raise InvalidInput("Празно съобщение.")
    if len(text) > settings.GAME_CHAT_MAX:
        raise InvalidInput(f"Съобщението може да е до {settings.GAME_CHAT_MAX} символа.")
    for word in banned:
        text = re.sub(re.escape(word), lambda m: "*" * len(m.group(0)), text, flags=re.IGNORECASE)
    return text


# ------------------------------------------------------------------ профили
def get_profile(user) -> Profile:
    """Профилът на потребителя; създава се при нужда (напр. за createsuperuser)."""
    try:
        return user.profile
    except Profile.DoesNotExist:
        base = (user.get_username() or "Играч")[: settings.GAME_NAME_MAX]
        name = base
        n = 2
        while Profile.objects.filter(name_key=Profile.key_for(name)).exists():
            suffix = str(n)
            name = base[: settings.GAME_NAME_MAX - len(suffix)] + suffix
            n += 1
        color = AVATAR_COLORS[user.pk % len(AVATAR_COLORS)]
        return Profile.objects.create(user=user, display_name=name, avatar_color=color, prefs=clean_prefs({}))


def account_identity(user_id: int) -> dict | None:
    """Име и аватар на регистриран играч (за влизане в стая)."""
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return None
    profile = get_profile(user)
    return {"name": profile.display_name, "avatar": profile.avatar, "prefs": clean_prefs(profile.prefs)}


def name_belongs_to_account(name: str) -> bool:
    return Profile.objects.filter(name_key=Profile.key_for(name)).exists()


# ------------------------------------------------------------------ снимки на стаи
def save_room(code: str, data: dict) -> None:
    RoomSnapshot.objects.update_or_create(code=code, defaults={"data": data})


def delete_room(code: str) -> None:
    RoomSnapshot.objects.filter(code=code).delete()


def load_rooms() -> list[tuple[str, dict]]:
    return list(RoomSnapshot.objects.values_list("code", "data"))


# ------------------------------------------------------------------ резултати
def _stats_for(player: dict) -> PlayerStats:
    user_id = player.get("user_id")
    if user_id:
        stats, _ = PlayerStats.objects.get_or_create(
            key=f"u:{user_id}", defaults={"user_id": user_id, "name": player["name"]}
        )
        if stats.name != player["name"]:
            stats.name = player["name"]
            stats.save(update_fields=["name"])
        return stats
    stats, _ = PlayerStats.objects.get_or_create(key=f"g:{player['name'].lower()}", defaults={"name": player["name"]})
    return stats


@transaction.atomic
def record_game(payload: dict) -> GameRecord:
    """payload: room_code, started_at, ended_at, rounds, winner_name, house_rules (dict),
    target_score, players: [{name, points, is_bot, user_id?}] подредени по място."""
    rules = payload.get("house_rules") or {}
    used = [label for key, label in HOUSE_RULE_NAMES.items() if rules.get(key)]
    if rules.get("turn_timer"):
        used.append(f"Таймер {rules['turn_timer']} с")
    record = GameRecord.objects.create(
        room_code=payload["room_code"],
        started_at=payload["started_at"],
        ended_at=payload["ended_at"],
        player_count=len(payload["players"]),
        rounds=payload["rounds"],
        winner_name=payload["winner_name"],
        house_rules=used,
        target_score=payload.get("target_score", 500),
    )
    ended: datetime = payload["ended_at"]
    from django.contrib.auth import get_user_model

    existing_users = set(
        get_user_model().objects.filter(pk__in=[p.get("user_id") for p in payload["players"] if p.get("user_id")])
        .values_list("pk", flat=True)
    )
    for place, player in enumerate(payload["players"], start=1):
        user_id = player.get("user_id") if player.get("user_id") in existing_users else None
        PlayerResult.objects.create(
            game=record,
            user_id=user_id,
            name=player["name"],
            points=player["points"],
            place=place,
            is_bot=player["is_bot"],
        )
        if player["is_bot"]:
            continue
        stats = _stats_for({**player, "user_id": user_id})
        PlayerStats.objects.filter(pk=stats.pk).update(
            games=F("games") + 1,
            wins=F("wins") + (1 if place == 1 else 0),
            total_points=F("total_points") + max(0, player["points"]),
            last_played=ended,
        )
    return record
