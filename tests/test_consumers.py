"""Тестове на WebSocket consumer-а и мениджъра на стаите."""
import asyncio
import time

import pytest
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator

from config.asgi import application
from game.models import BannedName, GameRecord, PlayerResult, PlayerStats
from game.rooms import manager

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.asyncio]

HEADERS = [(b"origin", b"http://localhost"), (b"host", b"localhost")]


async def open_ws(code, headers=HEADERS):
    comm = WebsocketCommunicator(application, f"/ws/room/{code}/", headers=headers)
    connected, _ = await comm.connect()
    assert connected
    return comm


async def recv_until(comm, pred, timeout=3.0, limit=2000):
    for _ in range(limit):
        msg = await comm.receive_json_from(timeout=timeout)
        if pred(msg):
            return msg
    raise AssertionError("не дойде очакваното съобщение")


def is_state(msg):
    return msg.get("type") == "state"


async def join(code, name, token=None):
    comm = await open_ws(code)
    await comm.send_json_to({"type": "join", "name": name, "token": token})
    joined = await recv_until(comm, lambda m: m["type"] in ("joined", "error"))
    assert joined["type"] == "joined", joined
    state = await recv_until(comm, is_state)
    return comm, joined, state


async def latest_state(comm, pred=lambda s: True, timeout=3.0):
    return await recv_until(comm, lambda m: is_state(m) and pred(m), timeout=timeout)


async def drain(comm):
    while not await comm.receive_nothing(timeout=0.05):
        await comm.receive_output(timeout=0.1)


def new_room(**rules):
    return manager.create_room(rules)


# ---------------------------------------------------------------- свързване


async def test_unknown_room_is_rejected():
    comm = await open_ws("ZZZZ")
    msg = await comm.receive_json_from()
    assert msg == {"type": "error", "message": "Няма стая с такъв код."}
    out = await comm.receive_output()
    assert out["type"] == "websocket.close"


async def test_foreign_origin_rejected():
    room = new_room()
    comm = WebsocketCommunicator(
        application, f"/ws/room/{room.code}/", headers=[(b"origin", b"http://evil.example")]
    )
    connected, _ = await comm.connect()
    assert not connected


async def test_join_first_player_is_host_and_hands_are_hidden():
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, sb = await join(room.code, "Боби")
    assert sb["host_id"] == ja["player_id"]
    assert [p["name"] for p in sb["players"]] == ["Ани", "Боби"]

    await a.send_json_to({"type": "start"})
    sa = await latest_state(a, lambda s: s["phase"] == "playing")
    sb = await latest_state(b, lambda s: s["phase"] == "playing")
    # 7 карти, или 9 ако първата обърната карта е „+2“
    assert len(sa["game"]["hand"]) in (7, 9) and len(sb["game"]["hand"]) in (7, 9)
    assert len(sa["game"]["hand"]) == sa["game"]["counts"][ja["player_id"]]
    ids_a = {c["id"] for c in sa["game"]["hand"]}
    ids_b = {c["id"] for c in sb["game"]["hand"]}
    assert ids_a.isdisjoint(ids_b)
    # Ръката на А не присъства никъде в състоянието на Б.
    text_b = str(sb)
    for cid in ids_a:
        assert f"'id': {cid}," not in text_b or cid == sb["game"]["top"]["id"]
    assert sb["game"]["counts"][ja["player_id"]] == len(sa["game"]["hand"])
    await a.disconnect()
    await b.disconnect()


async def test_only_host_can_start_and_change_settings():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    b, _, _ = await join(room.code, "Боби")
    await b.send_json_to({"type": "start"})
    err = await recv_until(b, lambda m: m["type"] == "error")
    assert "домакинът" in err["message"]
    await b.send_json_to({"type": "settings", "settings": {"stacking": True}})
    err = await recv_until(b, lambda m: m["type"] == "error")
    assert "домакинът" in err["message"]
    await a.send_json_to({"type": "settings", "settings": {"stacking": True, "turn_timer": 30}})
    state = await latest_state(b, lambda s: s["settings"]["stacking"])
    assert state["settings"]["turn_timer"] == 30
    await a.send_json_to({"type": "settings", "settings": {"turn_timer": 31}})
    err = await recv_until(a, lambda m: m["type"] == "error")
    assert "Таймерът" in err["message"]
    await a.disconnect()
    await b.disconnect()


async def test_cannot_start_alone():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    await a.send_json_to({"type": "start"})
    err = await recv_until(a, lambda m: m["type"] == "error")
    assert "двама" in err["message"]
    await a.disconnect()


# ---------------------------------------------------------------- валидация


async def test_invalid_moves_are_rejected():
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, _ = await join(room.code, "Боби")
    await a.send_json_to({"type": "start"})
    sa = await latest_state(a, lambda s: s["phase"] == "playing")
    sb = await latest_state(b, lambda s: s["phase"] == "playing")
    current = sa["game"]["current_id"]
    waiting, wstate = (b, sb) if current == ja["player_id"] else (a, sa)

    # Не е твой ред
    await waiting.send_json_to({"type": "play_card", "card_id": wstate["game"]["hand"][0]["id"]})
    err = await recv_until(waiting, lambda m: m["type"] == "error")
    assert err["message"]

    # Карта, която не е в ръката (напр. от ръката на другия)
    other_hand = sa["game"]["hand"] if waiting is b else sb["game"]["hand"]
    await waiting.send_json_to({"type": "play_card", "card_id": other_hand[0]["id"]})
    err = await recv_until(waiting, lambda m: m["type"] == "error")
    assert err["message"]

    bad_messages = [
        {"type": "play_card", "card_id": "1"},
        {"type": "play_card", "card_id": True},
        {"type": "play_card", "card_id": 1, "chosen_color": "purple"},
        {"type": "catch", "player_id": 5},
        {"type": "hack"},
        {"no_type": 1},
        [1, 2, 3],
    ]
    for msg in bad_messages:
        await waiting.send_json_to(msg)
        err = await recv_until(waiting, lambda m: m["type"] == "error")
        assert err["message"]
    await waiting.send_to(text_data="не е json")
    err = await recv_until(waiting, lambda m: m["type"] == "error")
    # Ръцете не са се променили
    # Ръцете не са се променили от невалидните съобщения
    game = room.game
    assert len(game.player(ja["player_id"]).hand) == len(sa["game"]["hand"])
    assert len(game.player(jb["player_id"]).hand) == len(sb["game"]["hand"])
    await a.disconnect()
    await b.disconnect()


async def test_actions_before_join_rejected():
    room = new_room()
    comm = await open_ws(room.code)
    await comm.send_json_to({"type": "draw"})
    err = await recv_until(comm, lambda m: m["type"] == "error")
    assert "влез" in err["message"]
    await comm.disconnect()


async def test_name_validation_and_banned_words():
    await database_sync_to_async(BannedName.objects.create)(word="лошо")
    room = new_room()
    comm = await open_ws(room.code)
    for name in ["", "   ", "x" * 17, "Много лошо име", None, 123]:
        await comm.send_json_to({"type": "join", "name": name})
        err = await recv_until(comm, lambda m: m["type"] == "error")
        assert err["message"]
    await comm.send_json_to({"type": "join", "name": "  Ани  "})
    joined = await recv_until(comm, lambda m: m["type"] == "joined")
    assert joined["name"] == "Ани"
    await comm.disconnect()


async def test_duplicate_names_get_suffix():
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, _ = await join(room.code, "ани")
    assert jb["name"] == "ани 2"
    await a.disconnect()
    await b.disconnect()


async def test_chat_is_filtered_and_limited():
    await database_sync_to_async(BannedName.objects.create)(word="глупак")
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    b, _, _ = await join(room.code, "Боби")
    await a.send_json_to({"type": "chat", "text": "Здрасти, Глупак!"})
    ev = await recv_until(b, lambda m: m["type"] == "event" and m["kind"] == "chat")
    assert ev["text"] == "Здрасти, ******!"
    await a.send_json_to({"type": "chat", "text": "а" * 201})
    err = await recv_until(a, lambda m: m["type"] == "error")
    assert "200" in err["message"]
    await a.disconnect()
    await b.disconnect()


async def test_rate_limit(settings):
    settings.GAME_RATE_LIMIT = 10
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    for _ in range(30):
        await a.send_json_to({"type": "chat", "text": "хей"})
    err = await recv_until(a, lambda m: m["type"] == "error" and "Твърде много" in m["message"])
    assert err
    await a.disconnect()


# ---------------------------------------------------------------- повторно свързване


async def test_reconnect_with_token_keeps_seat_and_hand():
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, _ = await join(room.code, "Боби")
    await a.send_json_to({"type": "start"})
    sb = await latest_state(b, lambda s: s["phase"] == "playing")
    hand_before = sorted(c["id"] for c in sb["game"]["hand"])
    await b.disconnect()
    await asyncio.sleep(0.05)
    assert room.seat(jb["player_id"]).connections == 0

    b2, jb2, sb2 = await join(room.code, "Някой друг", token=jb["token"])
    assert jb2["player_id"] == jb["player_id"]
    assert jb2["name"] == "Боби"
    assert sorted(c["id"] for c in sb2["game"]["hand"]) == hand_before
    await a.disconnect()
    await b2.disconnect()


async def test_new_player_cannot_join_running_game():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    await a.send_json_to({"type": "add_bot", "level": "easy"})
    await latest_state(a, lambda s: len(s["players"]) == 2)
    await a.send_json_to({"type": "start"})
    await latest_state(a, lambda s: s["phase"] == "playing")
    c = await open_ws(room.code)
    await c.send_json_to({"type": "join", "name": "Късен"})
    err = await recv_until(c, lambda m: m["type"] == "error")
    assert "започнала" in err["message"]
    await a.disconnect()
    await c.disconnect()


async def test_offline_player_is_replaced_by_bot(settings):
    settings.GAME_OFFLINE_BOT_AFTER = 0.2
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, _ = await join(room.code, "Боби")
    await a.send_json_to({"type": "start"})
    await latest_state(a, lambda s: s["phase"] == "playing")
    await a.disconnect()  # домакинът изчезва
    # След 0,2 с бот играе вместо Ани и Боби става домакин.
    state = await latest_state(
        b, lambda s: s["host_id"] == jb["player_id"] and any(p["autoplay"] for p in s["players"])
    )
    assert state["host_id"] == jb["player_id"]
    # Ботът наистина играе вместо Ани: чакаме ход от нейно име.
    acted = -1
    pending = [state]
    for _ in range(5000):
        msg = pending.pop() if pending else await b.receive_json_from(timeout=3)
        if msg["type"] == "event" and msg.get("player") == ja["player_id"] and msg["kind"] in ("play", "draw", "pass"):
            break
        if msg["type"] != "state" or msg["version"] <= acted:
            continue
        acted = msg["version"]
        if msg["phase"] == "round_over":
            await b.send_json_to({"type": "new_round"})
            continue
        g = msg["game"]
        if msg["phase"] != "playing" or g["current_id"] != jb["player_id"]:
            continue
        if g["playable"]:
            await b.send_json_to({"type": "play_card", "card_id": g["playable"][0], "chosen_color": "red"})
        elif g["drawn_card_id"] is not None:
            await b.send_json_to({"type": "pass"})
        else:
            await b.send_json_to({"type": "draw"})
    else:
        raise AssertionError("ботът не игра вместо офлайн играча")
    await b.disconnect()


async def test_host_leaving_passes_host_to_next_player():
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    b, jb, _ = await join(room.code, "Боби")
    c, jc, _ = await join(room.code, "Ваня")
    await a.send_json_to({"type": "leave"})
    state = await latest_state(c, lambda s: len(s["players"]) == 2)
    assert state["host_id"] == jb["player_id"]
    await b.disconnect()
    await c.disconnect()


# ---------------------------------------------------------------- админ


async def test_admin_close_room_kicks_everyone():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    assert await manager.close_room(room.code)
    msg = await recv_until(a, lambda m: m["type"] == "closed")
    assert "затворена" in msg["message"]
    assert manager.get(room.code) is None


async def test_admin_system_message():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    assert await manager.system_message(room.code, "Сървърът се рестартира след 5 минути")
    ev = await recv_until(a, lambda m: m["type"] == "event" and m["kind"] == "system")
    assert "5 минути" in ev["text"]
    await a.disconnect()


async def test_empty_rooms_are_removed():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    await a.disconnect()
    await asyncio.sleep(0.05)
    assert room.empty_since is not None
    removed = await manager.cleanup(at=room.empty_since + 601)
    assert removed == [room.code]
    assert manager.get(room.code) is None


async def test_room_with_players_is_kept():
    room = new_room()
    a, _, _ = await join(room.code, "Ани")
    removed = await manager.cleanup(at=room.created_at + 10_000)
    assert removed == []
    await a.disconnect()


# ---------------------------------------------------------------- цяла игра


async def play_until_game_over(comm, me, max_messages=20000):
    """Прост автоматичен играч за теста: играе първата позволена карта."""
    acted_version = -1
    for _ in range(max_messages):
        msg = await comm.receive_json_from(timeout=5)
        if msg["type"] != "state":
            continue
        if msg["phase"] == "game_over":
            return msg
        if msg["version"] <= acted_version:
            continue
        if msg["phase"] == "round_over" and msg["host_id"] == me:
            acted_version = msg["version"]
            await comm.send_json_to({"type": "new_round"})
            continue
        g = msg["game"]
        if msg["phase"] != "playing" or g["current_id"] != me:
            continue
        acted_version = msg["version"]
        hand = {c["id"]: c for c in g["hand"]}
        if len(hand) == 2:
            await comm.send_json_to({"type": "call_uno"})
        if g["playable"]:
            card_id = g["playable"][0]
            await comm.send_json_to({"type": "play_card", "card_id": card_id, "chosen_color": "blue"})
        elif g["drawn_card_id"] is not None:
            await comm.send_json_to({"type": "pass"})
        else:
            await comm.send_json_to({"type": "draw"})
    raise AssertionError("играта не свърши")


async def test_full_game_with_bots_is_recorded():
    room = new_room(target_score=60)
    a, ja, _ = await join(room.code, "Ани")
    await a.send_json_to({"type": "add_bot", "level": "normal"})
    await a.send_json_to({"type": "add_bot", "level": "easy"})
    await latest_state(a, lambda s: len(s["players"]) == 3)
    await a.send_json_to({"type": "start"})
    final = await play_until_game_over(a, ja["player_id"])
    assert final["game"]["winner_id"]
    assert max(final["game"]["scores"].values()) >= 60

    await asyncio.sleep(0.2)
    records = await database_sync_to_async(lambda: list(GameRecord.objects.all()))()
    assert len(records) == 1
    record = records[0]
    assert record.room_code == room.code
    assert record.player_count == 3
    results = await database_sync_to_async(lambda: list(PlayerResult.objects.filter(game=record)))()
    assert len(results) == 3
    assert results[0].place == 1 and results[0].name == record.winner_name
    stats = await database_sync_to_async(lambda: list(PlayerStats.objects.all()))()
    assert [s.name for s in stats] == ["Ани"]  # ботовете не влизат в класацията
    assert stats[0].games == 1

    # Обратно в лобито за нова игра
    await a.send_json_to({"type": "new_game"})
    lobby = await latest_state(a, lambda s: s["phase"] == "lobby")
    assert len(lobby["players"]) == 3
    await a.disconnect()


async def test_version_increases():
    room = new_room()
    a, _, s1 = await join(room.code, "Ани")
    await a.send_json_to({"type": "add_bot"})
    s2 = await latest_state(a, lambda s: len(s["players"]) == 2)
    assert s2["version"] > s1["version"]
    await a.disconnect()


async def test_turn_timer_auto_draws(settings):
    room = new_room()
    a, ja, _ = await join(room.code, "Ани")
    await a.send_json_to({"type": "add_bot"})
    await a.send_json_to({"type": "settings", "settings": {"turn_timer": 15}})
    await latest_state(a, lambda s: len(s["players"]) == 2 and s["settings"]["turn_timer"] == 15)
    await a.send_json_to({"type": "start"})
    state = await latest_state(a, lambda s: s["phase"] == "playing" and s["game"]["current_id"] == ja["player_id"])
    assert 0 < state["turn_ms_left"] <= 15000
    # Симулираме изтичане на времето
    async with room.lock:
        room.deadline = time.monotonic() - 1
    manager._kick(room)
    ev = await recv_until(a, lambda m: m["type"] == "event" and m["kind"] == "timeout", timeout=3)
    assert "Времето" in ev["text"]
    await a.disconnect()
