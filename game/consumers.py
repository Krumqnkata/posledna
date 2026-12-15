"""WebSocket consumer. Клиентът праща само намерения; сървърът проверява всичко.

Клиент -> сървър: join, start, play_card, draw, pass, call_uno, catch, challenge,
settings, visibility, chat, add_bot, remove_bot, kick, new_round, new_game, leave.
Сървър -> клиент: joined, state, event, error.
"""
from __future__ import annotations

import logging
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from . import services
from .deck import COLORS
from .engine import GameError
from .rooms import manager

log = logging.getLogger("game.consumers")

MAX_MESSAGE_BYTES = 4096
ACTIONS = {
    "start", "play_card", "draw", "pass", "call_uno", "catch", "challenge",
    "settings", "visibility", "chat", "add_bot", "remove_bot", "kick", "new_round", "new_game",
}


class InvalidMessage(Exception):
    pass


def _int(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidMessage("Невалидна карта.")
    return value


def _short_str(value, allow_none=False):
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or not 0 < len(value) <= 32:
        raise InvalidMessage("Невалиден играч.")
    return value


def validate(kind: str, msg: dict) -> dict:
    """Проверява формата на съобщението и връща само позволените полета."""
    if kind == "play_card":
        color = msg.get("chosen_color")
        if color is not None and color not in COLORS:
            raise InvalidMessage("Невалиден цвят.")
        return {
            "card_id": _int(msg.get("card_id")),
            "chosen_color": color,
            "target_id": _short_str(msg.get("target_id"), allow_none=True),
        }
    if kind in ("catch", "remove_bot", "kick"):
        return {"player_id": _short_str(msg.get("player_id"))}
    if kind == "settings":
        data = msg.get("settings", msg)
        if not isinstance(data, dict):
            raise InvalidMessage("Невалидни настройки.")
        allowed = ("target_score", "turn_timer", "stacking", "seven_zero", "jump_in", "draw_until_playable", "challenge")
        return {k: data[k] for k in allowed if k in data}
    if kind == "add_bot":
        level = msg.get("level", "normal")
        if level not in ("easy", "normal"):
            raise InvalidMessage("Невалидно ниво на бота.")
        return {"level": level}
    if kind == "visibility":
        if not isinstance(msg.get("public"), bool):
            raise InvalidMessage("Невалидна стойност.")
        return {"public": msg["public"]}
    if kind == "chat":
        return {"text": msg.get("text")}
    return {}


class RateLimiter:
    """Token bucket: до `rate` съобщения в секунда."""

    def __init__(self, rate: int):
        self.rate = rate
        self.tokens = float(rate)
        self.updated = time.monotonic()
        self.violations = 0

    def allow(self) -> bool:
        t = time.monotonic()
        self.tokens = min(self.rate, self.tokens + (t - self.updated) * self.rate)
        self.updated = t
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        self.violations += 1
        return False


class GameConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.code = self.scope["url_route"]["kwargs"]["code"].upper()
        self.seat_id = None
        await manager.ensure_loaded()
        self.room = manager.get(self.code)
        self.limiter = RateLimiter(settings.GAME_RATE_LIMIT)
        await self.accept()
        if self.room is None:
            await self.send_error("Няма стая с такъв код.")
            await self.close(code=4004)
            return
        await self.channel_layer.group_add(self.room.group, self.channel_name)

    async def disconnect(self, close_code):
        if getattr(self, "room", None) is None:
            return
        await self.channel_layer.group_discard(self.room.group, self.channel_name)
        if self.seat_id:
            await manager.disconnect(self.room, self.seat_id)

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if text_data is None or len(text_data) > MAX_MESSAGE_BYTES:
            await self.send_error("Невалидно съобщение.")
            return
        await super().receive(text_data=text_data, bytes_data=bytes_data, **kwargs)

    @classmethod
    async def decode_json(cls, text_data):
        import json

        try:
            return json.loads(text_data)
        except ValueError:
            return None

    async def receive_json(self, content, **kwargs):
        if self.room is None:
            return
        if not self.limiter.allow():
            if self.limiter.violations > 50:
                await self.close(code=4008)
                return
            await self.send_error("Твърде много съобщения. Забави малко.")
            return
        if not isinstance(content, dict) or not isinstance(content.get("type"), str):
            await self.send_error("Невалидно съобщение.")
            return
        kind = content["type"]
        try:
            if kind == "join":
                await self.handle_join(content)
            elif kind == "leave":
                if self.seat_id:
                    seat_id, self.seat_id = self.seat_id, None
                    await manager.leave(self.room, seat_id)
                await self.close()
            elif kind in ACTIONS:
                if not self.seat_id:
                    raise GameError("Първо влез в стаята.")
                data = validate(kind, content)
                if kind == "chat":
                    banned = await database_sync_to_async(services.banned_words)()
                    data["text"] = services.clean_chat(data["text"], banned)
                await manager.handle(self.room, self.seat_id, kind, data)
            else:
                raise GameError("Непознато действие.")
        except GameError as exc:
            await self.send_error(exc.message)
        except (InvalidMessage, services.InvalidInput) as exc:
            await self.send_error(str(exc.args[0]) if exc.args else "Невалидно съобщение.")

    async def handle_join(self, content):
        if self.seat_id:
            raise GameError("Вече си в стаята.")
        token = content.get("token")
        if token is not None and (not isinstance(token, str) or len(token) > 64):
            token = None
        user = self.scope.get("user")
        user_id = user.pk if user is not None and user.is_authenticated else None
        avatar = None
        existing = self.room.seat_by_token(token) or self.room.seat_by_user(user_id)
        if user_id:
            identity = await database_sync_to_async(services.account_identity)(user_id)
            if identity is None:
                raise GameError("Профилът не е активен.")
            name, avatar = identity["name"], identity["avatar"]
            if existing is not None:
                name = existing.name
        elif existing is None:
            banned = await database_sync_to_async(services.banned_words)()
            name = services.clean_name(content.get("name"), banned)
            if await database_sync_to_async(services.name_belongs_to_account)(name):
                raise GameError("Това име е на регистриран играч. Влез в профила си или избери друго име.")
        else:
            name = existing.name
        seat = await manager.join(self.room, name, token, user_id=user_id, avatar=avatar)
        self.seat_id = seat.id
        await self.send_json({"type": "joined", "player_id": seat.id, "token": seat.token, "name": seat.name})
        await self.send_state()

    async def send_error(self, message: str):
        await self.send_json({"type": "error", "message": message})

    async def send_state(self):
        if self.room is not None and self.seat_id:
            await self.send_json(self.room.state_for(self.seat_id))

    # ---------------------------------------------------------- събития от групата
    async def room_update(self, event):
        if not self.seat_id:
            return
        for item in event.get("events", []):
            await self.send_json({"type": "event", **item})
        if self.room.seat(self.seat_id) is None:
            # домакинът ни е извадил от стаята
            self.seat_id = None
            await self.send_json({"type": "kicked", "message": "Беше изваден от стаята."})
            await self.close(code=4003)
            return
        await self.send_state()

    async def room_closed(self, event):
        await self.send_json({"type": "closed", "message": event.get("message", "Стаята е затворена.")})
        self.seat_id = None
        await self.close(code=4001)
