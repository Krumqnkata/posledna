"""Акаунти по желание: регистрация, вход, профил, лични настройки."""
import json

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods, require_POST

from . import services
from .forms import DeleteAccountForm, LoginForm, ProfileForm, SignupForm, StyledPasswordChangeForm
from .models import PlayerResult, PlayerStats
from .prefs import AVATAR_COLORS, AVATAR_EMOJIS, clean_prefs


@require_http_methods(["GET", "POST"])
def signup(request):
    if request.user.is_authenticated:
        return redirect("profile")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Добре дошъл, {user.username}! Профилът ти е готов.")
        return redirect(request.GET.get("next") or "settings")
    return render(request, "game/account/signup.html", {"form": form})


class LoginView(auth_views.LoginView):
    template_name = "game/account/login.html"
    redirect_authenticated_user = True
    authentication_form = LoginForm


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "Излезе от профила си.")
    return redirect("home")


def _profile_context(user):
    profile = services.get_profile(user)
    stats = PlayerStats.objects.filter(user=user).first()
    results = (
        PlayerResult.objects.filter(user=user)
        .select_related("game")
        .order_by("-game__ended_at")[:20]
    )
    return {"profile_user": user, "profile": profile, "stats": stats, "results": results}


@login_required
def my_profile(request):
    return render(request, "game/account/profile.html", {**_profile_context(request.user), "own": True})


def public_profile(request, user_id):
    user = get_object_or_404(get_user_model(), pk=user_id, is_active=True)
    own = request.user.is_authenticated and request.user.pk == user.pk
    return render(request, "game/account/profile.html", {**_profile_context(user), "own": own})


@login_required
@require_http_methods(["GET", "POST"])
def edit_profile(request):
    profile = services.get_profile(request.user)
    form = ProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Профилът е обновен.")
        return redirect("profile")
    return render(
        request,
        "game/account/edit_profile.html",
        {"form": form, "profile": profile, "colors": AVATAR_COLORS, "emojis": AVATAR_EMOJIS},
    )


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "game/account/password.html"
    success_url = reverse_lazy("profile")
    form_class = StyledPasswordChangeForm

    def form_valid(self, form):
        messages.success(self.request, "Паролата е сменена.")
        return super().form_valid(form)


@login_required
@require_http_methods(["GET", "POST"])
def delete_account(request):
    form = DeleteAccountForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = request.user
        with transaction.atomic():
            PlayerStats.objects.filter(user=user).delete()
            logout(request)
            user.delete()
        messages.info(request, "Профилът ти е изтрит.")
        return redirect("home")
    return render(request, "game/account/delete.html", {"form": form})


def settings_page(request):
    prefs = None
    if request.user.is_authenticated:
        prefs = clean_prefs(services.get_profile(request.user).prefs)
    return render(request, "game/account/settings.html", {"server_prefs": prefs})


@require_http_methods(["GET", "POST"])
def prefs_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Влез в профила си, за да пазиш настройките на сървъра."}, status=403)
    profile = services.get_profile(request.user)
    if request.method == "POST":
        if len(request.body) > 8192:
            return JsonResponse({"error": "Твърде големи данни."}, status=400)
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"error": "Невалидни данни."}, status=400)
        profile.prefs = clean_prefs(data)
        profile.save(update_fields=["prefs"])
    return JsonResponse({"prefs": clean_prefs(profile.prefs)})
