"""Стаите живеят в паметта на процеса (речник по код).

Целият достъп до стая и нейната игра минава през room.lock (asyncio.Lock).
Интерфейсът на RoomManager е тесен (create/get/join/handle/disconnect/close),
за да може по-късно състоянието да се премести в Redis.

Промените се разпращат като група в Channels: всеки consumer получава
"room.update" и сам праща на своя играч състоянието, видимо за него.
"""
from __future__ import annotations

import asyncio
import logging
import random
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from django.conf import settings
from django.utils import timezone

from . import bot as bots
from . import services
from .deck import COLOR_NAMES, KIND_NAMES, NUMBER
from .engine import (
    MAX_PLAYERS,
    MIN_PLAYERS,
    PHASE_GAME_OVER,
    PHASE_PLAYING,
    PHASE_ROUND_OVER,
    Game,
    GameError,
    Rules,
)

log = logging.getLogger("game.rooms")

PHASE_LOBBY = "lobby"
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # без I и O, за да не се бъркат с 1 и 0
BOT_NAMES = [
    "Ана", "Борис", "Вера", "Галя", "Дидо", "Ема", "Жоро", "Зара", "Иво",
    "Калина", "Любо", "Мира", "Ники", "Огнян", "Петя", "Радо", "Сия", "Тошо",
]


def now() -> float:
    return time.monotonic()


def initials(name: str) -> str:
    parts = [p for p in name.replace("_", " ").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


@dataclass
class Seat:
    id: str
    name: str
    token: str
    is_bot: bool = False
    bot_level: str = bots.NORMAL
    connections: int = 0
    offline_since: Optional[float] = None
    left: bool = False  # играчът напусна по време на игра, бот играе вместо него
    user_id: Optional[int] = None  # регистриран играч
    avatar: Optional[dict] = None  # {"color": "#…", "emoji": "…"}

    @property
    def connected(self) -> bool:
        return self.is_bot or self.connections > 0

    @property
    def is_human(self) -> bool:
        return not self.is_bot


@dataclass
class Room:
    code: str
    rules: Rules
    seats: list[Seat] = field(default_factory=list)
    host_id: Optional[str] = None
    game: Optional[Game] = None
    version: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    log: deque = field(default_factory=lambda: deque(maxlen=40))
    chat: deque = field(default_factory=lambda: deque(maxlen=40))
    created_at: float = field(default_factory=now)
    created_wall: object = field(default_factory=timezone.now)
    game_started_wall: object = None
    game_started_at: Optional[float] = None
    empty_since: Optional[float] = None
    deadline: Optional[float] = None  # кога изтича времето за хода
    driver: Optional[asyncio.Task] = None
    record_saved: bool = False
    closed: bool = False
    rng: random.Random = field(default_factory=random.Random)
    dirty: bool = False  # има незаписани промени
    saver: Optional[asyncio.Task] = None
    public: bool = False  # показва се в списъка с публични стаи
    quick: bool = False  # стая от „Бърза игра“: тръгва сама, с ботове при нужда
    autostart_at: Optional[float] = None  # кога бързата игра тръгва сама

    @property
    def group(self) -> str:
        return f"room_{self.code}"

    @property
    def phase(self) -> str:
        return self.game.phase if self.game else PHASE_LOBBY

    def seat(self, seat_id: Optional[str]) -> Optional[Seat]:
        for s in self.seats:
            if s.id == seat_id:
                return s
        return None

    def seat_by_user(self, user_id: Optional[int]) -> Optional[Seat]:
        if not user_id:
            return None
        for s in self.seats:
            if s.is_human and s.user_id == user_id:
                return s
        return None

    def seat_by_token(self, token) -> Optional[Seat]:
        if not isinstance(token, str) or not token:
            return None
        for s in self.seats:
            if s.is_human and secrets.compare_digest(s.token, token):
                return s
        return None

    def name_of(self, seat_id: Optional[str]) -> str:
        s = self.seat(seat_id)
        return s.name if s else "?"

    def humans_online(self) -> int:
        return sum(1 for s in self.seats if s.is_human and s.connections > 0)

    def offline_too_long(self, seat: Seat, at: Optional[float] = None) -> bool:
        if seat.is_bot or seat.connections > 0 or seat.offline_since is None:
            return False
        return (at or now()) - seat.offline_since >= settings.GAME_OFFLINE_BOT_AFTER

    def acting_as_bot(self, seat: Seat, at: Optional[float] = None) -> bool:
        return seat.is_bot or seat.left or self.offline_too_long(seat, at)

    # ---------------------------------------------------------- изглед
    def state_for(self, seat_id: Optional[str]) -> dict:
        game = self.game
        view = game.view_for(seat_id) if game else None
        t = now()
        players = []
        for s in self.seats:
            players.append(
                {
                    "id": s.id,
                    "name": s.name,
                    "initials": initials(s.name),
                    "is_bot": s.is_bot,
                    "registered": s.user_id is not None,
                    "avatar": s.avatar,
                    "bot_level": s.bot_level if s.is_bot else None,
                    "connected": s.connected,
                    "autoplay": s.is_human and self.acting_as_bot(s, t),
                    "count": view["counts"].get(s.id, 0) if view else 0,
                    "score": view["scores"].get(s.id, 0) if view else 0,
                    "called": view["called"].get(s.id, False) if view else False,
                }
            )
        deadline_ms = None
        if game and game.phase == PHASE_PLAYING and self.deadline is not None and self.rules.turn_timer:
            deadline_ms = max(0, int((self.deadline - t) * 1000))
        return {
            "type": "state",
            "version": self.version,
            "code": self.code,
            "you": seat_id,
            "host_id": self.host_id,
            "phase": self.phase,
            "settings": self.rules.to_dict(),
            "players": players,
            "game": view,
            "turn_ms_left": deadline_ms,
            "log": list(self.log)[-20:],
            "chat": list(self.chat)[-30:],
            "limits": {"min": MIN_PLAYERS, "max": MAX_PLAYERS, "quick": settings.GAME_QUICK_TARGET},
            "public": self.public,
            "quick": self.quick,
            "autostart_ms": (
                max(0, int((self.autostart_at - t) * 1000))
                if self.autostart_at is not None and self.game is None
                else None
            ),
        }

    def listing(self) -> dict:
        """Ред в списъка с публични стаи."""
        host = self.seat(self.host_id)
        return {
            "code": self.code,
            "host": host.name if host else "",
            "players": len(self.seats),
            "humans": sum(1 for s in self.seats if s.is_human),
            "max": settings.GAME_QUICK_TARGET if self.quick else MAX_PLAYERS,
            "quick": self.quick,
            "target_score": self.rules.target_score,
            "turn_timer": self.rules.turn_timer,
        }

    def is_open_public(self) -> bool:
        """Публична, в лобито, с поне един човек на линия и със свободно място."""
        return (
            self.public
            and not self.closed
            and self.game is None
            and self.humans_online() > 0
            and len(self.seats) < MAX_PLAYERS
        )

    # ---------------------------------------------------------- запис в базата
    def to_dict(self) -> dict:
        state = self.rng.getstate()
        return {
            "code": self.code,
            "rules": self.rules.to_dict(),
            "seats": [
                {
                    "id": s.id, "name": s.name, "token": s.token, "is_bot": s.is_bot,
                    "bot_level": s.bot_level, "left": s.left, "user_id": s.user_id, "avatar": s.avatar,
                }
                for s in self.seats
            ],
            "host_id": self.host_id,
            "version": self.version,
            "log": list(self.log),
            "chat": list(self.chat),
            "created": self.created_wall.isoformat() if self.created_wall else None,
            "game_started": self.game_started_wall.isoformat() if self.game_started_wall else None,
            "record_saved": self.record_saved,
            "game": self.game.to_dict() if self.game else None,
            "rng": [state[0], list(state[1]), state[2]],
            "public": self.public,
            "quick": self.quick,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Room":
        from datetime import datetime

        room = cls(code=data["code"], rules=Rules.from_dict(data["rules"]))
        t = now()
        for item in data["seats"]:
            seat = Seat(
                id=item["id"], name=item["name"], token=item["token"], is_bot=item["is_bot"],
                bot_level=item.get("bot_level", bots.NORMAL), left=item.get("left", False),
                user_id=item.get("user_id"), avatar=item.get("avatar"),
            )
            if seat.is_human:
                seat.offline_since = t  # всички имат 60 с да се върнат, преди бот да поеме
            room.seats.append(seat)
        room.host_id = data.get("host_id")
        room.version = data.get("version", 0) + 1
        room.log.extend(data.get("log", []))
        room.chat.extend(data.get("chat", []))
        if data.get("created"):
            room.created_wall = datetime.fromisoformat(data["created"])
        if data.get("game_started"):
            room.game_started_wall = datetime.fromisoformat(data["game_started"])
            room.game_started_at = t - (timezone.now() - room.game_started_wall).total_seconds()
        room.record_saved = data.get("record_saved", False)
        room.public = data.get("public", False)
        room.quick = data.get("quick", False)
        if data.get("game"):
            room.game = Game.from_dict(data["game"], room.rng)
        if data.get("rng"):
            version, internal, gauss = data["rng"]
            room.rng.setstate((version, tuple(internal), gauss))
        room.empty_since = t
        if room.game and room.game.phase == PHASE_PLAYING and room.rules.turn_timer:
            room.deadline = t + room.rules.turn_timer
        return room

    def snapshot(self) -> dict:
        """Обобщение за админ панела."""
        t = now()
        return {
            "code": self.code,
            "phase": self.phase,
            "players": [
                {"name": s.name, "is_bot": s.is_bot, "connected": s.connected, "left": s.left}
                for s in self.seats
            ],
            "humans_online": self.humans_online(),
            "round": self.game.round_number if self.game else 0,
            "age_seconds": int(t - self.created_at),
            "game_seconds": int(t - self.game_started_at) if self.game_started_at else 0,
            "created": self.created_wall,
            "public": self.public,
            "quick": self.quick,
        }


# ------------------------------------------------------------------ текстове
def card_label(card: dict) -> str:
    if card["kind"] == NUMBER:
        name = str(card["value"])
    else:
        name = KIND_NAMES[card["kind"]]
    if card.get("color"):
        return f"{name} ({COLOR_NAMES[card['color']]})"
    return name


def describe(room: Room, event: dict) -> str:
    kind = event["kind"]
    who = room.name_of(event.get("player"))
    target = room.name_of(event.get("target"))
    if kind == "round_start":
        return f"Рунд {event['round']} започна. Първа карта: {card_label(event['card'])}."
    if kind == "play":
        text = f"{who} изигра {card_label(event['card'])}"
        if event.get("jump"):
            text += " извън ред"
        if event["card"]["color"] is None and event.get("color"):
            text += f" и избра {COLOR_NAMES[event['color']]}"
        return text + "."
    if kind == "draw":
        n = event["count"]
        cards = "карта" if n == 1 else "карти"
        reasons = {
            "turn": f"{who} изтегли {n} {cards}.",
            "draw2": f"{who} тегли {n} {cards}.",
            "wild4": f"{who} тегли {n} {cards}.",
            "catch": f"{who} тегли {n} {cards} за непредупредена последна карта.",
            "challenge": f"{who} тегли {n} {cards} след оспорването.",
        }
        return reasons.get(event.get("reason"), f"{who} изтегли {n} {cards}.")
    if kind == "skip":
        return f"{who} пропуска хода си."
    if kind == "reverse":
        return "Посоката е обърната."
    if kind == "color":
        return f"Нов цвят: {COLOR_NAMES.get(event.get('color'), '?')}."
    if kind == "uno":
        return f"{who} извика „{settings.GAME_SHOUT}“"
    if kind == "catch":
        return f"{who} хвана {target}!"
    if kind == "challenge":
        result = "успешно" if event["success"] else "неуспешно"
        return f"{who} оспори „+4“ на {target} — {result}."
    if kind == "swap":
        return f"{who} размени картите си с {target}."
    if kind == "rotate":
        return "Всички подадоха картите си по посоката."
    if kind == "reshuffle":
        return "Купчината е разбъркана и стана ново тесте."
    if kind == "pass":
        return f"{who} пропусна."
    if kind == "timeout":
        return f"Времето на {who} изтече."
    if kind == "round_over":
        return f"{who} спечели рунда и взе {event['points']} точки!"
    if kind == "game_over":
        return f"{who} спечели играта!"
    return event.get("text", "")


# ------------------------------------------------------------------ мениджър
class RoomManager:
    SAVE_DELAY = 0.25  # секунди: няколко бързи промени се записват наведнъж

    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self._cleanup_task: Optional[asyncio.Task] = None
        self._loaded = False
        self._load_lock = threading.Lock()
        self.persist = True

    # ---------------------------------------------------------- база данни
    def load_saved(self) -> int:
        """Възстановява стаите от базата (веднъж, при първо ползване след старт). Синхронно."""
        if self._loaded:
            return 0
        with self._load_lock:
            if self._loaded:
                return 0
            count = 0
            if self.persist:
                for code, data in services.load_rooms():
                    if code in self.rooms:
                        continue
                    try:
                        self.rooms[code] = Room.from_dict(data)
                        count += 1
                    except Exception:
                        log.exception("Неуспешно възстановяване на стая %s", code)
                        services.delete_room(code)
            self._loaded = True
            if count:
                log.info("Възстановени стаи от базата: %s", count)
            return count

    async def ensure_loaded(self) -> None:
        if not self._loaded:
            await database_sync_to_async(self.load_saved)()

    def _schedule_save(self, room: Room) -> None:
        if not self.persist or room.closed:
            return
        room.dirty = True
        if room.saver is None or room.saver.done():
            room.saver = asyncio.get_running_loop().create_task(self._saver(room))

    async def _saver(self, room: Room) -> None:
        try:
            await asyncio.sleep(self.SAVE_DELAY)
            while room.dirty and not room.closed:
                room.dirty = False
                data = room.to_dict()  # синхронно: без await, значи е цялостна снимка
                await database_sync_to_async(services.save_room)(room.code, data)
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Неуспешен запис на стая %s", room.code)

    async def flush(self, room: Room) -> None:
        """Изчаква текущия запис (ползва се в тестовете и при затваряне)."""
        if room.saver and not room.saver.done():
            await room.saver

    # ---------------------------------------------------------- стаи
    def get(self, code: str) -> Optional[Room]:
        if not isinstance(code, str):
            return None
        return self.rooms.get(code.upper())

    def _new_code(self) -> str:
        for _ in range(1000):
            code = "".join(secrets.choice(CODE_LETTERS) for _ in range(4))
            if code not in self.rooms:
                return code
        raise RuntimeError("Няма свободни кодове")

    def create_room(self, rules: Optional[dict] = None, public: bool = False, quick: bool = False) -> Room:
        room = Room(code=self._new_code(), rules=Rules.from_dict(rules or {}), public=public, quick=quick)
        room.empty_since = now()  # докато някой не влезе
        self.rooms[room.code] = room
        self._ensure_cleanup()
        log.info("Създадена %sстая %s", "бърза " if quick else "", room.code)
        return room

    def find_quick_room(self) -> Optional[Room]:
        """Чакаща бърза стая със свободно място: първо най-пълната, после най-старата."""
        candidates = [
            r for r in self.rooms.values()
            if r.quick and r.is_open_public() and len(r.seats) < settings.GAME_QUICK_TARGET
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda r: (len(r.seats), -r.created_at))

    def create_quick_room(self, rules: Optional[dict] = None) -> Room:
        rules = dict(rules or {})
        if not rules.get("turn_timer"):
            rules["turn_timer"] = settings.GAME_QUICK_TIMER
        return self.create_room(rules, public=True, quick=True)

    def public_rooms(self, limit: int = 30) -> list[dict]:
        rooms = [r for r in self.rooms.values() if r.is_open_public()]
        rooms.sort(key=lambda r: (-len(r.seats), r.created_at))
        return [r.listing() for r in rooms[:limit]]

    def active_count(self) -> int:
        return len(self.rooms)

    def players_online(self) -> int:
        return sum(room.humans_online() for room in self.rooms.values())

    def snapshots(self) -> list[dict]:
        return [room.snapshot() for room in list(self.rooms.values())]

    def _ensure_cleanup(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = loop.create_task(self._cleanup_loop())

    async def _cleanup_loop(self) -> None:
        while self.rooms:
            await asyncio.sleep(30)
            await self.cleanup()

    async def cleanup(self, at: Optional[float] = None) -> list[str]:
        """Изтрива стаите без играчи от повече от 10 минути."""
        t = at or now()
        removed = []
        for code, room in list(self.rooms.items()):
            if room.empty_since is not None and t - room.empty_since >= settings.GAME_EMPTY_ROOM_TTL:
                await self._destroy(room)
                removed.append(code)
        return removed

    async def _destroy(self, room: Room) -> None:
        room.closed = True
        if room.driver and not room.driver.done() and room.driver is not asyncio.current_task():
            room.driver.cancel()
        self.rooms.pop(room.code, None)
        if room.saver and not room.saver.done():
            try:
                await room.saver
            except Exception:
                pass
        if self.persist:
            try:
                await database_sync_to_async(services.delete_room)(room.code)
            except Exception:
                log.exception("Неуспешно изтриване на снимката на %s", room.code)
        log.info("Изтрита стая %s", room.code)

    # ---------------------------------------------------------- разпращане
    async def broadcast(self, room: Room, events: Optional[list] = None, kick: bool = True) -> None:
        room.version += 1
        payload = []
        for ev in events or []:
            text = ev.get("text") or describe(room, ev)
            item = {**ev, "text": text}
            payload.append(item)
            if ev["kind"] != "chat" and text:
                room.log.append(text)
        layer = get_channel_layer()
        if layer is not None:
            await layer.group_send(
                room.group, {"type": "room.update", "events": payload, "version": room.version}
            )
        if kick:
            self._kick(room)
        self._schedule_save(room)
        await self._maybe_save(room)

    def _kick(self, room: Room) -> None:
        """(Пре)стартира задачата, която движи ботове, таймер и проверки за офлайн."""
        if room.closed:
            return
        current = asyncio.current_task()
        if room.driver is not None and not room.driver.done():
            if room.driver is current:
                return  # самият driver ще преизчисли следващата задача
            room.driver.cancel()
        room.driver = asyncio.get_running_loop().create_task(self._drive(room))

    def _next_job(self, room: Room) -> tuple[Optional[float], Optional[str]]:
        t = now()
        jobs: list[tuple[float, str]] = []
        offline = settings.GAME_OFFLINE_BOT_AFTER
        for s in room.seats:
            if s.is_human and not s.left and s.connections == 0 and s.offline_since is not None:
                when = s.offline_since + offline - t
                if when > 0:
                    jobs.append((when + 0.05, "recheck"))
                elif room.game is None:
                    jobs.append((0, "recheck"))  # в лобито го махаме, така че няма повторение
        if room.game is None and room.autostart_at is not None:
            jobs.append((room.autostart_at - t, "autostart"))
        game = room.game
        if game and game.phase == PHASE_PLAYING:
            cur = room.seat(game.current_player.id)
            if cur and room.acting_as_bot(cur, t):
                jobs.append((random.uniform(*settings.GAME_BOT_DELAY), "bot"))
            elif room.rules.turn_timer and room.deadline is not None:
                jobs.append((room.deadline - t, "timeout"))
            if game.vulnerable_id and self._bot_catchers(room):
                jobs.append((random.uniform(*settings.GAME_BOT_CATCH_DELAY), "catch"))
        if not jobs:
            return None, None
        return min(jobs)

    def _bot_catchers(self, room: Room) -> list[Seat]:
        return [s for s in room.seats if s.is_bot and s.id != room.game.vulnerable_id]

    async def _drive(self, room: Room) -> None:
        try:
            while not room.closed:
                delay, job = self._next_job(room)
                if job is None:
                    return
                await asyncio.sleep(max(0.0, delay))
                async with room.lock:
                    if room.closed:
                        return
                    events = self._run_job(room, job)
                if events is not None:
                    await self.broadcast(room, events)
        except asyncio.CancelledError:
            pass
        except Exception:  # pragma: no cover - защитна мрежа
            log.exception("Грешка в driver на стая %s", room.code)

    def _run_job(self, room: Room, job: str) -> Optional[list]:
        """Изпълнява се под room.lock. Връща събития за разпращане или None."""
        game = room.game
        t = now()
        if job == "recheck":
            events = []
            changed = self._handle_offline(room, events)
            return events if changed else None
        if job == "autostart":
            return self._autostart(room)
        if not game or game.phase != PHASE_PLAYING:
            return None
        before = self._turn_key(game)
        if job == "bot":
            cur = room.seat(game.current_player.id)
            if not cur or not room.acting_as_bot(cur, t):
                return None
            self._bot_move(room, cur)
        elif job == "timeout":
            if room.deadline is None or t < room.deadline:
                return None
            game.timeout(game.current_player.id)
        elif job == "catch":
            catchers = self._bot_catchers(room)
            if not game.vulnerable_id or not catchers:
                return None
            catcher = room.rng.choice(catchers)
            if bots.should_catch(catcher.bot_level, room.rng):
                try:
                    game.catch(catcher.id, game.vulnerable_id)
                except GameError:
                    return None
            else:
                game.vulnerable_id = None  # ботът „не забеляза“
                return None
        events = game.pop_events()
        self._after_game_change(room, before, events)
        return events

    def _autostart(self, room: Room) -> Optional[list]:
        """Бърза игра: пълни празните места с ботове и пуска играта."""
        if room.game is not None or room.autostart_at is None or now() < room.autostart_at:
            return None
        room.autostart_at = None
        if room.humans_online() == 0:
            return None  # няма кой да играе; следващият, който влезе, пуска нов отброй
        events = []
        while len(room.seats) < settings.GAME_QUICK_TARGET:
            events += self._add_bot(room, bots.NORMAL)
        events += self._start_game(room)
        events += room.game.pop_events()
        self._after_game_change(room, (-1, -1, None), events)
        return events

    def _schedule_autostart(self, room: Room) -> None:
        """Пуска (или скъсява) отброяването в бърза стая. Вика се под room.lock."""
        if not room.quick or room.game is not None or room.humans_online() == 0:
            return
        t = now()
        wait = 3 if len(room.seats) >= settings.GAME_QUICK_TARGET else settings.GAME_QUICK_WAIT
        if room.autostart_at is None or room.autostart_at > t + wait:
            room.autostart_at = t + wait

    def _bot_move(self, room: Room, seat: Seat) -> None:
        game = room.game
        level = seat.bot_level if seat.is_bot else bots.NORMAL
        action = bots.choose_action(game, seat.id, level, room.rng)
        try:
            if action["action"] == "play":
                if action.get("call_uno"):
                    game.call_uno(seat.id)
                game.play_card(seat.id, action["card_id"], action.get("chosen_color"), action.get("target_id"))
            elif action["action"] == "challenge":
                game.challenge(seat.id)
            elif action["action"] == "pass":
                game.pass_turn(seat.id)
            else:
                game.draw(seat.id)
        except GameError:
            log.warning("Ботът направи невалиден ход в %s: %s", room.code, action)
            game.timeout(seat.id)

    @staticmethod
    def _turn_key(game: Game) -> tuple:
        return (game.round_number, game.current, game.phase)

    def _after_game_change(self, room: Room, before: tuple, events: list) -> None:
        game = room.game
        if game is None:
            return
        new_turn = self._turn_key(game) != before or any(e["kind"] == "play" for e in events)
        if game.phase == PHASE_PLAYING and room.rules.turn_timer:
            if new_turn or room.deadline is None:
                room.deadline = now() + room.rules.turn_timer
        elif game.phase != PHASE_PLAYING:
            room.deadline = None

    def _handle_offline(self, room: Room, events: list) -> bool:
        """Офлайн играчите в лобито се махат след 60 с, домакинът се предава."""
        changed = False
        t = now()
        if room.game is None:
            for s in list(room.seats):
                if s.is_human and room.offline_too_long(s, t):
                    room.seats.remove(s)
                    events.append({"kind": "leave", "player": s.id, "text": f"{s.name} напусна стаята."})
                    changed = True
        else:
            for s in room.seats:
                if s.is_human and not s.left and room.offline_too_long(s, t):
                    changed = True  # клиентите трябва да видят, че бот играе вместо него
        changed |= self._ensure_host(room, events)
        self._update_empty(room)
        return changed

    def _ensure_host(self, room: Room, events: list) -> bool:
        host = room.seat(room.host_id)
        if host and host.is_human and not host.left and not room.offline_too_long(host):
            return False
        humans = [s for s in room.seats if s.is_human and not s.left]
        candidates = [s for s in humans if s.connections > 0] or [
            s for s in humans if not room.offline_too_long(s)
        ]
        if not candidates:
            if host is None and room.host_id is not None:
                room.host_id = None
                return True
            return False
        # следващият по ред след стария домакин
        order = room.seats
        start = order.index(host) if host in order else -1
        ordered = order[start + 1:] + order[: start + 1]
        new_host = next(s for s in ordered if s in candidates)
        if new_host.id == room.host_id:
            return False
        had_host = room.host_id is not None
        room.host_id = new_host.id
        if had_host:  # първият влязъл просто става домакин, без съобщение
            events.append({"kind": "host", "player": new_host.id, "text": f"{new_host.name} е новият домакин."})
        return True

    def _update_empty(self, room: Room) -> None:
        if room.humans_online() == 0:
            if room.empty_since is None:
                room.empty_since = now()
        else:
            room.empty_since = None

    async def _maybe_save(self, room: Room) -> None:
        game = room.game
        if not game or game.phase != PHASE_GAME_OVER or room.record_saved:
            return
        room.record_saved = True
        winner = game.player(game.winner_id)
        ordered = [winner] + [p for p in game.standings() if p.id != winner.id]
        payload = {
            "room_code": room.code,
            "started_at": room.game_started_wall or timezone.now(),
            "ended_at": timezone.now(),
            "rounds": game.round_number,
            "winner_name": winner.name,
            "house_rules": room.rules.to_dict(),
            "target_score": room.rules.target_score,
            "players": [
                {
                    "name": p.name,
                    "points": p.score,
                    "is_bot": bool(room.seat(p.id) and room.seat(p.id).is_bot),
                    "user_id": room.seat(p.id).user_id if room.seat(p.id) else None,
                }
                for p in ordered
            ],
        }
        try:
            await database_sync_to_async(services.record_game)(payload)
        except Exception:
            log.exception("Неуспешен запис на резултата от стая %s", room.code)

    # ---------------------------------------------------------- вход/изход
    async def join(
        self,
        room: Room,
        name: str,
        token: Optional[str],
        user_id: Optional[int] = None,
        avatar: Optional[dict] = None,
    ) -> Seat:
        """name вече е валидирано. Връща мястото на играча (ново или старо).
        Регистриран играч се връща на мястото си и от друго устройство (по user_id)."""
        events = []
        self._ensure_cleanup()
        async with room.lock:
            if room.closed:
                raise GameError("Стаята е затворена.")
            seat = room.seat_by_token(token) or room.seat_by_user(user_id)
            if seat is not None and seat.user_id and user_id and seat.user_id != user_id:
                seat = None  # чужд токен на регистриран играч
            if seat is not None:
                if user_id and seat.user_id is None and room.seat_by_user(user_id) is None:
                    seat.user_id = user_id  # гост, който междувременно е влязъл в профила си
                if avatar:
                    seat.avatar = avatar
                seat.connections += 1
                seat.offline_since = None
                if seat.left:
                    seat.left = False
                    events.append({"kind": "join", "player": seat.id, "text": f"{seat.name} се върна в играта."})
            else:
                if room.game is not None:
                    raise GameError("Играта вече е започнала.")
                if len(room.seats) >= MAX_PLAYERS:
                    raise GameError("Стаята е пълна.")
                seat = Seat(
                    id=secrets.token_hex(4),
                    name=self._unique_name(room, name),
                    token=secrets.token_urlsafe(18),
                    connections=1,
                    user_id=user_id,
                    avatar=avatar,
                )
                room.seats.append(seat)
                events.append({"kind": "join", "player": seat.id, "text": f"{seat.name} влезе в стаята."})
            self._ensure_host(room, events)
            self._update_empty(room)
            self._schedule_autostart(room)
        await self.broadcast(room, events)
        return seat

    @staticmethod
    def _unique_name(room: Room, name: str) -> str:
        taken = {s.name.lower() for s in room.seats}
        if name.lower() not in taken:
            return name
        for i in range(2, 100):
            suffix = f" {i}"
            candidate = name[: settings.GAME_NAME_MAX - len(suffix)] + suffix
            if candidate.lower() not in taken:
                return candidate
        return name

    async def disconnect(self, room: Room, seat_id: str) -> None:
        async with room.lock:
            seat = room.seat(seat_id)
            if seat is None or seat.is_bot:
                return
            seat.connections = max(0, seat.connections - 1)
            if seat.connections == 0:
                seat.offline_since = now()
            self._update_empty(room)
        if not room.closed:
            await self.broadcast(room, [])

    async def leave(self, room: Room, seat_id: str) -> None:
        events = []
        async with room.lock:
            seat = room.seat(seat_id)
            if seat is None:
                return
            if room.game is None:
                room.seats.remove(seat)
                events.append({"kind": "leave", "player": seat.id, "text": f"{seat.name} напусна стаята."})
            else:
                seat.left = True
                seat.connections = 0
                seat.offline_since = now()
                events.append(
                    {"kind": "leave", "player": seat.id, "text": f"{seat.name} напусна. Бот играе вместо него."}
                )
            self._ensure_host(room, events)
            self._update_empty(room)
        await self.broadcast(room, events)

    # ---------------------------------------------------------- действия
    async def handle(self, room: Room, seat_id: str, kind: str, data: dict) -> None:
        """Изпълнява намерение на играч. Вдига GameError при невалиден ход."""
        async with room.lock:
            if room.closed:
                raise GameError("Стаята е затворена.")
            seat = room.seat(seat_id)
            if seat is None:
                raise GameError("Не си в тази стая.")
            handler = getattr(self, f"_do_{kind}", None)
            if handler is None:
                raise GameError("Непознато действие.")
            game = room.game
            before = self._turn_key(game) if game else None
            extra = handler(room, seat, data) or []
            events = extra
            kick = kind not in ("chat",)
            if room.game is not None and room.game is game and before is not None:
                game_events = game.pop_events()
                self._after_game_change(room, before, game_events)
                events = game_events + extra
            elif room.game is not None and room.game is not game:
                game_events = room.game.pop_events()
                self._after_game_change(room, (-1, -1, None), game_events)
                events = extra + game_events
        await self.broadcast(room, events, kick=kick)

    def _require_host(self, room: Room, seat: Seat) -> None:
        if room.host_id != seat.id:
            raise GameError("Само домакинът може да направи това.")

    def _require_game(self, room: Room) -> Game:
        if room.game is None or room.game.phase != PHASE_PLAYING:
            raise GameError("Играта не е започнала.")
        return room.game

    def _do_start(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        if room.game is not None:
            raise GameError("Играта вече е започнала.")
        if len(room.seats) < MIN_PLAYERS:
            raise GameError("Нужни са поне двама играчи. Добави бот или изчакай приятел.")
        return self._start_game(room)

    def _start_game(self, room: Room) -> list:
        room.autostart_at = None
        rules = Rules.from_dict(room.rules.to_dict())
        room.game = Game([(s.id, s.name) for s in room.seats], rules, room.rng)
        room.game.start_round()
        room.game_started_at = now()
        room.game_started_wall = timezone.now()
        room.record_saved = False
        return [{"kind": "start", "text": "Играта започна!"}]

    def _do_new_round(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        game = room.game
        if game is None or game.phase != PHASE_ROUND_OVER:
            raise GameError("Рундът още не е свършил.")
        game.start_round()
        return []

    def _do_new_game(self, room: Room, seat: Seat, data: dict):
        """След края на играта: обратно в лобито с нулеви точки."""
        self._require_host(room, seat)
        if room.game is None or room.game.phase != PHASE_GAME_OVER:
            raise GameError("Играта още не е свършила.")
        room.game = None
        room.deadline = None
        room.game_started_at = None
        room.seats = [s for s in room.seats if not s.left]
        self._schedule_autostart(room)
        return [{"kind": "lobby", "text": "Обратно в лобито. Нова игра!"}]

    def _do_visibility(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        public = bool(data.get("public"))
        if public == room.public:
            return []
        room.public = public
        text = "Стаята вече е публична: вижда се на началната страница." if public else "Стаята вече е частна: влиза се само с кода."
        return [{"kind": "settings", "text": text}]

    def _do_settings(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        if room.game is not None:
            raise GameError("Настройките се сменят само в лобито.")
        room.rules.update(data)
        return [{"kind": "settings", "text": "Домакинът смени настройките."}]

    def _do_add_bot(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        if room.game is not None:
            raise GameError("Ботове се добавят само в лобито.")
        if len(room.seats) >= MAX_PLAYERS:
            raise GameError("Стаята е пълна.")
        level = data.get("level", bots.NORMAL)
        if level not in bots.LEVELS:
            raise GameError("Невалидно ниво на бота.")
        return self._add_bot(room, level)

    def _add_bot(self, room: Room, level: str) -> list:
        used = {s.name for s in room.seats}
        free = [n for n in BOT_NAMES if f"Бот {n}" not in used] or BOT_NAMES
        name = f"Бот {room.rng.choice(free)}"
        bot_seat = Seat(id=secrets.token_hex(4), name=self._unique_name(room, name), token="", is_bot=True, bot_level=level)
        room.seats.append(bot_seat)
        return [{"kind": "join", "player": bot_seat.id, "text": f"{bot_seat.name} влезе в стаята."}]

    def _do_remove_bot(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        if room.game is not None:
            raise GameError("Ботове се махат само в лобито.")
        target = room.seat(data.get("player_id"))
        if target is None or not target.is_bot:
            raise GameError("Няма такъв бот.")
        room.seats.remove(target)
        return [{"kind": "leave", "player": target.id, "text": f"{target.name} излезе."}]

    def _do_kick(self, room: Room, seat: Seat, data: dict):
        self._require_host(room, seat)
        if room.game is not None:
            raise GameError("Играчи се махат само в лобито.")
        target = room.seat(data.get("player_id"))
        if target is None or target.id == seat.id:
            raise GameError("Няма такъв играч.")
        room.seats.remove(target)
        return [{"kind": "kick", "player": target.id, "text": f"{target.name} беше изваден от стаята."}]

    def _do_play_card(self, room: Room, seat: Seat, data: dict):
        game = self._require_game(room)
        game.play_card(seat.id, data["card_id"], data.get("chosen_color"), data.get("target_id"))

    def _do_draw(self, room: Room, seat: Seat, data: dict):
        self._require_game(room).draw(seat.id)

    def _do_pass(self, room: Room, seat: Seat, data: dict):
        self._require_game(room).pass_turn(seat.id)

    def _do_call_uno(self, room: Room, seat: Seat, data: dict):
        self._require_game(room).call_uno(seat.id)

    def _do_catch(self, room: Room, seat: Seat, data: dict):
        self._require_game(room).catch(seat.id, data["player_id"])

    def _do_challenge(self, room: Room, seat: Seat, data: dict):
        self._require_game(room).challenge(seat.id)

    def _do_chat(self, room: Room, seat: Seat, data: dict):
        entry = {"id": room.version + 1, "player": seat.id, "name": seat.name, "text": data["text"]}
        room.chat.append(entry)
        return [{"kind": "chat", "player": seat.id, "name": seat.name, "text": data["text"]}]

    # ---------------------------------------------------------- админ
    async def close_room(self, code: str, reason: str = "Стаята беше затворена от администратор.") -> bool:
        room = self.get(code)
        if room is None:
            return False
        async with room.lock:
            await self._destroy(room)
        layer = get_channel_layer()
        if layer is not None:
            await layer.group_send(room.group, {"type": "room.closed", "message": reason})
        return True

    async def system_message(self, code: str, text: str) -> bool:
        room = self.get(code)
        if room is None:
            return False
        text = text.strip()[: settings.GAME_CHAT_MAX]
        if not text:
            return False
        async with room.lock:
            room.chat.append({"id": room.version + 1, "player": None, "name": "Система", "text": text})
        await self.broadcast(
            room, [{"kind": "system", "text": f"Системно съобщение: {text}", "message": text}], kick=False
        )
        return True


manager = RoomManager()
