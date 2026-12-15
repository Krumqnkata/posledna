"""HTTP страници: начален екран, стая, класация и админ панела."""
from datetime import timedelta

import pytest
from django.utils import timezone

from game.models import GameRecord, GameSettings, PlayerResult, PlayerStats
from game.rooms import manager
from game.services import record_game

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(client, django_user_model):
    user = django_user_model.objects.create_user("admin", password="x", is_staff=True, is_superuser=True)
    client.force_login(user)
    return client


def make_record(name="Ани", when=None):
    when = when or timezone.now()
    return record_game(
        {
            "room_code": "ABCD",
            "started_at": when - timedelta(minutes=12),
            "ended_at": when,
            "rounds": 3,
            "winner_name": name,
            "house_rules": {"stacking": True, "turn_timer": 30},
            "target_score": 500,
            "players": [
                {"name": name, "points": 512, "is_bot": False},
                {"name": "Бот Борис", "points": 140, "is_bot": True},
                {"name": "Вики", "points": 80, "is_bot": False},
            ],
        }
    )


def test_home_and_leaderboard(client):
    assert client.get("/").status_code == 200
    make_record()
    make_record("Вики")
    page = client.get("/klasaciya/").content.decode()
    assert "Ани" in page and "Вики" in page
    assert "Бот Борис" not in page  # ботовете не са в класацията


def test_record_game_updates_stats():
    record = make_record()
    assert record.house_rules == ["Трупане", "Таймер 30 с"]
    assert list(record.results.values_list("place", "name")) == [(1, "Ани"), (2, "Бот Борис"), (3, "Вики")]
    ani = PlayerStats.objects.get(name="Ани")
    assert (ani.games, ani.wins, ani.total_points) == (1, 1, 512)
    vicky = PlayerStats.objects.get(name="Вики")
    assert (vicky.games, vicky.wins) == (1, 0)
    assert not PlayerStats.objects.filter(name="Бот Борис").exists()


def test_create_room_and_room_page(client):
    res = client.post("/api/rooms/")
    assert res.status_code == 200
    code = res.json()["code"]
    assert len(code) == 4 and code.isalpha()
    assert client.get(f"/api/rooms/{code}/").json()["exists"]
    assert client.get("/api/rooms/QQQQ/").status_code == 404
    assert client.get(f"/room/{code}/").status_code == 200


def test_max_rooms_limit(client):
    settings_obj = GameSettings.load()
    settings_obj.max_rooms = 1
    settings_obj.save()
    assert client.post("/api/rooms/").status_code == 200
    assert client.post("/api/rooms/").status_code == 503


def test_admin_requires_staff(client):
    res = client.get("/admin/")
    assert res.status_code == 302
    assert client.get("/admin/active-rooms/").status_code == 302


def test_admin_pages_render(staff):
    make_record()
    for url in [
        "/admin/",
        "/admin/active-rooms/",
        "/admin/game/gamerecord/",
        f"/admin/game/gamerecord/{GameRecord.objects.first().pk}/change/",
        "/admin/game/gamerecord/?q=Вики",
        "/admin/game/playerresult/",
        "/admin/game/playerstats/",
        "/admin/game/playerstats/?o=5",
        "/admin/game/bannedname/",
        "/admin/game/bannedname/add/",
    ]:
        res = staff.get(url, follow=True)
        assert res.status_code == 200, url
    page = staff.get("/admin/").content.decode()
    assert "Активни стаи" in page and "Игри днес" in page


def test_admin_settings_singleton(staff):
    res = staff.get("/admin/game/gamesettings/", follow=True)
    assert res.status_code == 200
    assert GameSettings.objects.count() == 1


def test_admin_active_rooms_close_and_message(staff):
    room = manager.create_room({})
    page = staff.get("/admin/active-rooms/").content.decode()
    assert room.code in page
    res = staff.post("/admin/active-rooms/", {"code": room.code, "action": "message", "text": "Здравейте"}, follow=True)
    assert res.status_code == 200
    assert any(m["text"] == "Здравейте" for m in room.chat)
    res = staff.post("/admin/active-rooms/", {"code": room.code, "action": "close"}, follow=True)
    assert res.status_code == 200
    assert manager.get(room.code) is None
    assert "е затворена" in res.content.decode()
