"""Акаунти, лични настройки и запазване на стаите в базата."""
import asyncio
import random

import pytest
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model

from game.engine import Game, Rules
from game.models import PlayerStats, Profile, RoomSnapshot
from game.prefs import DEFAULT_PREFS, clean_prefs
from game.rooms import Room, manager
from game.routing import websocket_urlpatterns
from game.services import record_game

User = get_user_model()


# ---------------------------------------------------------------- сериализация


def test_game_roundtrip_keeps_everything():
    game = Game([("a", "А"), ("b", "Б"), ("c", "В")], Rules(stacking=True), random.Random(4))
    game.start_round()
    for _ in range(15):
        p = game.current_player
        ids = [i for i in game.playable_ids(p.id) if game.is_playable(p.find(i), p)]
        if ids:
            game.play_card(p.id, ids[0], chosen_color="green")
        elif game.drawn_card_id is not None:
            game.pass_turn(p.id)
        else:
            game.draw(p.id)
        if game.phase != "playing":
            break
    copy = Game.from_dict(game.to_dict())
    for pid in ("a", "b", "c"):
        assert copy.view_for(pid) == game.view_for(pid)
    assert [c.id for c in copy.deck.draw_pile] == [c.id for c in game.deck.draw_pile]


def test_room_roundtrip_with_rng():
    room = Room(code="ABCD", rules=Rules(turn_timer=30))
    room.rng.seed(9)
    room.game = Game([("a", "А"), ("b", "Б")], room.rules, room.rng)
    room.game.start_round()
    room.chat.append({"id": 1, "player": "a", "name": "А", "text": "здрасти"})
    data = room.to_dict()
    restored = Room.from_dict(data)
    assert restored.code == "ABCD"
    assert restored.rules.turn_timer == 30
    assert restored.game.view_for("a") == room.game.view_for("a")
    assert restored.rng.random() == room.rng.random()  # същото продължение на случайността
    assert list(restored.chat) == list(room.chat)
    assert restored.deadline is not None


# ---------------------------------------------------------------- настройки


def test_clean_prefs_rejects_bad_values():
    prefs = clean_prefs({"theme": "pink", "volume": 500, "sort_hand": "number", "confirm_play": "yes", "evil": 1})
    assert prefs["theme"] == DEFAULT_PREFS["theme"]
    assert prefs["volume"] == DEFAULT_PREFS["volume"]
    assert prefs["sort_hand"] == "number"
    assert prefs["confirm_play"] is False
    assert "evil" not in prefs
    rules = clean_prefs({"room_rules": {"target_score": 9999, "turn_timer": 30, "stacking": True}})["room_rules"]
    assert rules["target_score"] == 500 and rules["turn_timer"] == 30 and rules["stacking"] is True


@pytest.mark.django_db
def test_signup_login_profile_flow(client):
    res = client.post(
        "/registraciya/",
        {"username": "Мария", "password1": "дълга-парола-123", "password2": "дълга-парола-123"},
    )
    assert res.status_code == 302
    profile = Profile.objects.get(display_name="Мария")
    assert client.get("/profil/").status_code == 200
    assert client.get(f"/igrach/{profile.user_id}/").status_code == 200
    # не може второ същото име, без значение от главните букви
    client.post("/izhod/")
    res = client.post("/registraciya/", {"username": "мария", "password1": "дълга-парола-123", "password2": "дълга-парола-123"})
    assert res.status_code == 200
    assert "заето" in res.content.decode()
    assert client.login(username="Мария", password="дълга-парола-123")


@pytest.mark.django_db
def test_prefs_api_saves_for_accounts_only(client):
    assert client.post("/api/prefs/", "{}", content_type="application/json").status_code == 403
    user = User.objects.create_user("ivan", password="x")
    client.force_login(user)
    res = client.post(
        "/api/prefs/",
        {"theme": "light", "card_size": "l", "room_rules": {"stacking": True, "target_score": 200}},
        content_type="application/json",
    )
    assert res.status_code == 200
    profile = Profile.objects.get(user=user)
    assert profile.prefs["theme"] == "light" and profile.prefs["card_size"] == "l"
    # новата стая взима личните правила
    code = client.post("/api/rooms/").json()["code"]
    room = manager.get(code)
    assert room.rules.stacking is True and room.rules.target_score == 200
    page = client.get("/nastroyki/").content.decode()
    assert '"theme": "light"' in page


@pytest.mark.django_db
def test_edit_profile_and_delete(client):
    user = User.objects.create_user("gosho", password="парола-123")
    client.force_login(user)
    res = client.post("/profil/redaktirai/", {"display_name": "Гошо", "avatar_color": "#38bdf8", "avatar_emoji": "🦊"})
    assert res.status_code == 302
    assert Profile.objects.get(user=user).avatar_emoji == "🦊"
    res = client.post("/profil/iztrii/", {"password": "грешна"})
    assert res.status_code == 200 and User.objects.filter(pk=user.pk).exists()
    res = client.post("/profil/iztrii/", {"password": "парола-123"})
    assert res.status_code == 302 and not User.objects.filter(pk=user.pk).exists()


@pytest.mark.django_db
def test_pages_render(client):
    for url in ["/", "/pravila/", "/nastroyki/", "/vhod/", "/registraciya/", "/klasaciya/"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/profil/").status_code == 302


@pytest.mark.django_db
def test_stats_by_account_and_by_guest_name():
    user = User.objects.create_user("pesho", password="x")
    from django.utils import timezone

    now = timezone.now()
    for winner in ("Пешо", "Пешо"):
        record_game(
            {
                "room_code": "ABCD", "started_at": now, "ended_at": now, "rounds": 1, "winner_name": winner,
                "house_rules": {}, "target_score": 500,
                "players": [
                    {"name": "Пешо", "points": 500, "is_bot": False, "user_id": user.pk},
                    {"name": "Пешо", "points": 10, "is_bot": False},  # гост със същото име
                ],
            }
        )
    account = PlayerStats.objects.get(user=user)
    guest = PlayerStats.objects.get(key="g:пешо")
    assert (account.games, account.wins, account.total_points) == (2, 2, 1000)
    assert (guest.games, guest.wins) == (2, 0)


# ---------------------------------------------------------------- WebSocket с акаунт

HEADERS = [(b"origin", b"http://localhost"), (b"host", b"localhost")]


async def ws_as(code, user=None):
    comm = WebsocketCommunicator(URLRouter(websocket_urlpatterns), f"/ws/room/{code}/", headers=HEADERS)
    if user is not None:
        comm.scope["user"] = user
    else:
        from django.contrib.auth.models import AnonymousUser

        comm.scope["user"] = AnonymousUser()
    connected, _ = await comm.connect()
    assert connected
    return comm


async def recv(comm, pred, timeout=3):
    for _ in range(500):
        msg = await comm.receive_json_from(timeout=timeout)
        if pred(msg):
            return msg
    raise AssertionError("не дойде")


@pytest.mark.django_db(transaction=True)
@pytest.mark.asyncio
async def test_account_joins_with_profile_name_and_avatar():
    user = await database_sync_to_async(User.objects.create_user)("vesi", password="x")
    profile = await database_sync_to_async(lambda: Profile.objects.create(user=user, display_name="Веси", avatar_color="#f472b6", avatar_emoji="🦉"))()
    room = manager.create_room({})
    comm = await ws_as(room.code, user)
    await comm.send_json_to({"type": "join", "name": "Някой друг"})
    joined = await recv(comm, lambda m: m["type"] == "joined")
    assert joined["name"] == "Веси"
    state = await recv(comm, lambda m: m["type"] == "state")
    me = next(p for p in state["players"] if p["id"] == joined["player_id"])
    assert me["registered"] and me["avatar"] == {"color": "#f472b6", "emoji": "🦉"}

    # от друго устройство (без токен) се връща на същото място
    other = await ws_as(room.code, user)
    await other.send_json_to({"type": "join"})
    again = await recv(other, lambda m: m["type"] == "joined")
    assert again["player_id"] == joined["player_id"]

    # гост не може да вземе името на регистриран играч
    guest = await ws_as(room.code)
    await guest.send_json_to({"type": "join", "name": "веси"})
    err = await recv(guest, lambda m: m["type"] == "error")
    assert "регистриран" in err["message"]
    for c in (comm, other, guest):
        await c.disconnect()
    assert profile.pk


@pytest.mark.django_db(transaction=True)
@pytest.mark.asyncio
async def test_room_survives_server_restart():
    manager._loaded = True
    room = manager.create_room({})
    a = await ws_as(room.code)
    await a.send_json_to({"type": "join", "name": "Ани"})
    joined = await recv(a, lambda m: m["type"] == "joined")
    await a.send_json_to({"type": "add_bot"})
    await recv(a, lambda m: m["type"] == "state" and len(m["players"]) == 2)
    await a.send_json_to({"type": "start"})
    state = await recv(a, lambda m: m["type"] == "state" and m["phase"] == "playing")
    hand = sorted(c["id"] for c in state["game"]["hand"])
    await a.disconnect()
    await asyncio.sleep(0.05)
    await manager.flush(room)
    assert await database_sync_to_async(RoomSnapshot.objects.filter(code=room.code).exists)()

    # „рестарт“: паметта се изчиства, стаите идват от базата
    old = manager.rooms.pop(room.code)
    old.closed = True
    for task in (old.driver, old.saver):
        if task:
            task.cancel()
    manager._loaded = False

    b = await ws_as(room.code)
    await b.send_json_to({"type": "join", "token": joined["token"]})
    again = await recv(b, lambda m: m["type"] == "joined")
    assert again["player_id"] == joined["player_id"]
    state = await recv(b, lambda m: m["type"] == "state")
    assert state["phase"] == "playing"
    assert sorted(c["id"] for c in state["game"]["hand"]) == hand or state["game"]["current_id"] != joined["player_id"]
    await b.disconnect()


@pytest.mark.django_db(transaction=True)
@pytest.mark.asyncio
async def test_closed_room_snapshot_is_deleted():
    manager._loaded = True
    room = manager.create_room({})
    a = await ws_as(room.code)
    await a.send_json_to({"type": "join", "name": "Ани"})
    await recv(a, lambda m: m["type"] == "state")
    await manager.flush(room)
    assert await database_sync_to_async(RoomSnapshot.objects.filter(code=room.code).exists)()
    await manager.close_room(room.code)
    assert not await database_sync_to_async(RoomSnapshot.objects.filter(code=room.code).exists)()
    await a.disconnect()
