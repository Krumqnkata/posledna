import pytest


@pytest.fixture(autouse=True)
def fast_game_settings(settings):
    settings.CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    settings.GAME_BOT_DELAY = (0.0, 0.005)
    settings.GAME_BOT_CATCH_DELAY = (0.01, 0.02)
    settings.GAME_OFFLINE_BOT_AFTER = 60
    settings.GAME_RATE_LIMIT = 1000
    yield


@pytest.fixture(autouse=True)
def clean_rooms():
    from game import services
    from game.rooms import manager

    manager.rooms.clear()
    manager._loaded = True  # не зареждай снимки от предишни тестове
    services.reset_banned_cache()
    yield
    for room in list(manager.rooms.values()):
        room.closed = True
        for task in (room.driver, room.saver):
            if task:
                task.cancel()
    manager.rooms.clear()
