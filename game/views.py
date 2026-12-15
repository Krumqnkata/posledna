from django.conf import settings

from asgiref.sync import sync_to_async
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from . import services
from .models import PlayerStats
from .prefs import clean_room_rules
from .rooms import manager


@require_GET
def home(request):
    settings_obj = services.load_settings()
    return render(
        request,
        "game/home.html",
        {"home_message": settings_obj.home_message, "quick_wait": settings.GAME_QUICK_WAIT},
    )


def _room_defaults(user) -> tuple[int, dict]:
    """Правила за нова стая: личните на регистрирания играч или общите от админа."""
    settings_obj = services.load_settings()
    rules = settings_obj.rules_dict()
    if user.is_authenticated:
        own = services.get_profile(user).prefs.get("room_rules")
        if own:
            rules = clean_room_rules(own)
    return settings_obj.max_rooms, rules


@require_POST
async def create_room(request):
    await manager.ensure_loaded()
    user = await request.auser()
    max_rooms, rules = await sync_to_async(_room_defaults)(user)
    if manager.active_count() >= max_rooms:
        return JsonResponse({"error": "В момента има твърде много стаи. Опитай след малко."}, status=503)
    room = manager.create_room(rules)
    return JsonResponse({"code": room.code})


@require_POST
async def quick_play(request):
    """„Бърза игра“: чакаща публична стая с непознати или нова."""
    await manager.ensure_loaded()
    room = manager.find_quick_room()
    if room is None:
        user = await request.auser()
        max_rooms, rules = await sync_to_async(_room_defaults)(user)
        if manager.active_count() >= max_rooms:
            return JsonResponse({"error": "В момента има твърде много стаи. Опитай след малко."}, status=503)
        room = manager.create_quick_room(rules)
    return JsonResponse({"code": room.code})


@require_GET
async def public_rooms(request):
    await manager.ensure_loaded()
    return JsonResponse({"rooms": manager.public_rooms()})


@require_GET
def room_status(request, code):
    manager.load_saved()
    room = manager.get(code)
    if room is None:
        return JsonResponse({"exists": False, "error": "Няма стая с такъв код."}, status=404)
    return JsonResponse(
        {"exists": True, "code": room.code, "phase": room.phase, "players": len(room.seats)}
    )


@require_GET
def room(request, code):
    code = code.upper()
    if len(code) != 4 or not code.isalpha():
        raise Http404("Няма такава стая")
    manager.load_saved()
    meta = {
        "code": code,
        "gameName": settings.GAME_NAME,
        "shout": settings.GAME_SHOUT,
        "loggedIn": request.user.is_authenticated,
    }
    return render(
        request,
        "game/room.html",
        {"code": code, "exists": manager.get(code) is not None, "meta": meta},
    )


@require_GET
def leaderboard(request):
    humans = PlayerStats.objects.filter(games__gt=0).select_related("user__profile")
    boards = [
        {
            "title": "По победи",
            "kind": "wins",
            "headers": ["Победи", "Игри", "Успех"],
            "rows": humans.order_by("-wins", "-total_points", "name")[:20],
        },
        {
            "title": "По точки",
            "kind": "points",
            "headers": ["Точки", "Игри"],
            "rows": humans.order_by("-total_points", "-wins", "name")[:20],
        },
    ]
    return render(request, "game/leaderboard.html", {"boards": boards})


@require_GET
def rules(request):
    return render(request, "game/rules.html")
