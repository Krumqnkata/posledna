from django.conf import settings

from .prefs import clean_prefs


def game_meta(request):
    context = {"GAME_NAME": settings.GAME_NAME, "GAME_SHOUT": settings.GAME_SHOUT, "me_profile": None, "server_prefs": None}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from .services import get_profile

        profile = get_profile(user)
        context["me_profile"] = profile
        context["server_prefs"] = clean_prefs(profile.prefs)
    return context
