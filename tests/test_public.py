"""Публични стаи и „Бърза игра“."""
import pytest
from django.test import AsyncClient

from game.rooms import Room, manager
from tests.test_consumers import is_state, join, latest_state, new_room, recv_until

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.asyncio]


async def quick(client=None):
    client = client or AsyncClient()
    res = await client.post("/api/quick/")
    assert res.status_code == 200, res.content
    return res.json()["code"]


async def listed():
    res = await AsyncClient().get("/api/public-rooms/")
    assert res.status_code == 200
    return {r["code"]: r for r in res.json()["rooms"]}


async def test_quick_play_creates_public_quick_room_with_timer(settings):
    settings.GAME_QUICK_WAIT = 60
    code = await quick()
    room = manager.get(code)
    assert room.public and room.quick
    assert room.rules.turn_timer == settings.GAME_QUICK_TIMER


async def test_quick_play_reuses_waiting_room(settings):
    settings.GAME_QUICK_WAIT = 60
    code = await quick()
    comm, _, _ = await join(code, "Мария")
    assert await quick() == code  # втори играч отива в същата стая
    await comm.disconnect()


async def test_empty_quick_room_is_not_reused(settings):
    settings.GAME_QUICK_WAIT = 60
    first = await quick()  # никой не е влязъл в нея
    assert await quick() != first


async def test_full_quick_room_is_not_reused(settings):
    settings.GAME_QUICK_WAIT = 60
    settings.GAME_QUICK_TARGET = 2
    code = await quick()
    a, _, _ = await join(code, "Ана")
    b, _, _ = await join(code, "Боби")
    assert await quick() != code
    await a.disconnect()
    await b.disconnect()


async def test_quick_room_fills_with_bots_and_starts(settings):
    settings.GAME_QUICK_WAIT = 0.2
    code = await quick()
    comm, joined, state = await join(code, "Мария")
    assert state["quick"] and state["public"]
    assert state["autostart_ms"] is not None
    started = await latest_state(comm, lambda s: s["game"] is not None, timeout=5)
    assert len(started["players"]) == settings.GAME_QUICK_TARGET
    assert sum(1 for p in started["players"] if p["is_bot"]) == settings.GAME_QUICK_TARGET - 1
    assert started["autostart_ms"] is None
    assert started["turn_ms_left"] is not None  # таймерът за хода върви
    await comm.disconnect()


async def test_quick_room_starts_sooner_when_full(settings):
    settings.GAME_QUICK_WAIT = 60
    settings.GAME_QUICK_TARGET = 2
    code = await quick()
    a, _, _ = await join(code, "Ана")
    b, _, state = await join(code, "Боби")
    assert state["autostart_ms"] <= 3000
    room = manager.get(code)
    room.autostart_at -= 3  # не чакаме истинските 3 секунди
    manager._kick(room)
    started = await latest_state(a, lambda s: s["game"] is not None, timeout=5)
    assert [p["is_bot"] for p in started["players"]] == [False, False]
    await a.disconnect()
    await b.disconnect()


async def test_host_can_start_quick_room_early(settings):
    settings.GAME_QUICK_WAIT = 60
    code = await quick()
    comm, _, _ = await join(code, "Мария")
    await comm.send_json_to({"type": "add_bot", "level": "easy"})
    await comm.send_json_to({"type": "start"})
    started = await latest_state(comm, lambda s: s["game"] is not None)
    assert len(started["players"]) == 2
    await comm.disconnect()


async def test_public_list_shows_only_open_public_lobbies(settings):
    settings.GAME_QUICK_WAIT = 60
    private = new_room()
    public = new_room()
    public.public = True
    empty_public = new_room()
    empty_public.public = True
    p1, _, _ = await join(private.code, "Ана")
    p2, _, _ = await join(public.code, "Боби")
    rooms = await listed()
    assert public.code in rooms
    assert private.code not in rooms
    assert empty_public.code not in rooms  # никой не чака там
    assert rooms[public.code]["host"] == "Боби"
    assert rooms[public.code]["players"] == 1

    # започнала игра изчезва от списъка
    await p2.send_json_to({"type": "add_bot"})
    await p2.send_json_to({"type": "start"})
    await latest_state(p2, lambda s: s["game"] is not None)
    assert public.code not in await listed()
    await p1.disconnect()
    await p2.disconnect()


async def test_only_host_changes_visibility():
    room = new_room()
    host, _, _ = await join(room.code, "Ана")
    guest, _, _ = await join(room.code, "Боби")

    await guest.send_json_to({"type": "visibility", "public": True})
    err = await recv_until(guest, lambda m: m["type"] == "error")
    assert "домакинът" in err["message"]
    assert not room.public

    await host.send_json_to({"type": "visibility", "public": True})
    state = await latest_state(host, lambda s: s["public"])
    assert state["public"] is True
    assert room.code in await listed()

    await host.send_json_to({"type": "visibility", "public": "yes"})
    err = await recv_until(host, lambda m: m["type"] == "error")
    assert err["message"] == "Невалидна стойност."
    await host.disconnect()
    await guest.disconnect()


async def test_public_and_quick_survive_snapshot():
    room = manager.create_quick_room()
    restored = Room.from_dict(room.to_dict())
    assert restored.public and restored.quick
    assert restored.autostart_at is None  # отброяването тръгва наново, когато някой влезе


async def test_quick_needs_post():
    res = await AsyncClient().get("/api/quick/")
    assert res.status_code == 405
