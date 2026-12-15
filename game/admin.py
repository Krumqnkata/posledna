"""Админ панел с django-unfold."""
from __future__ import annotations

import json
from datetime import timedelta

from asgiref.sync import async_to_sync
from django.contrib import admin, messages
from django.db.models import ExpressionWrapper, F, FloatField
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import RangeDateFilter, RangeNumericFilter
from unfold.decorators import display

from .models import BannedName, GameRecord, GameSettings, PlayerResult, PlayerStats, Profile, RoomSnapshot
from .rooms import manager
from .services import reset_banned_cache

PHASE_LABELS = {
    "lobby": "Лоби",
    "playing": "Игра",
    "round_over": "Край на рунд",
    "game_over": "Край на играта",
}


def _duration(seconds: int) -> str:
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} ч {minutes} мин"
    if minutes:
        return f"{minutes} мин {sec} с"
    return f"{sec} с"


# ------------------------------------------------------------------ табло
def dashboard_callback(request, context):
    manager.load_saved()
    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today - timedelta(days=today.weekday())
    days = 14
    since = today - timedelta(days=days - 1)
    # Групиране по ден в Python: работи и на MySQL без заредени таблици с часови зони.
    per_day: dict = {}
    for ended in GameRecord.objects.filter(ended_at__gte=since).values_list("ended_at", flat=True):
        day = timezone.localtime(ended).date()
        per_day[day] = per_day.get(day, 0) + 1
    labels, values = [], []
    for i in range(days):
        day = (since + timedelta(days=i)).date()
        labels.append(day.strftime("%d.%m"))
        values.append(per_day.get(day, 0))
    chart = {
        "labels": labels,
        "datasets": [
            {
                "label": "Изиграни игри",
                "data": values,
                "backgroundColor": "var(--color-primary-600)",
            }
        ],
    }
    context.update(
        {
            "kpis": [
                {"title": "Активни стаи", "value": manager.active_count(), "icon": "meeting_room"},
                {"title": "Играчи онлайн", "value": manager.players_online(), "icon": "group"},
                {
                    "title": "Игри днес",
                    "value": GameRecord.objects.filter(ended_at__gte=today).count(),
                    "icon": "today",
                },
                {
                    "title": "Игри тази седмица",
                    "value": GameRecord.objects.filter(ended_at__gte=week_start).count(),
                    "icon": "date_range",
                },
            ],
            "chart": json.dumps(chart),
            "recent_games": GameRecord.objects.all()[:8],
        }
    )
    return context


# ------------------------------------------------------------------ активни стаи
def active_rooms_view(request):
    manager.load_saved()
    if request.method == "POST":
        return _active_rooms_action(request)
    rooms = []
    for snap in sorted(manager.snapshots(), key=lambda s: -s["age_seconds"]):
        rooms.append(
            {
                **snap,
                "phase_label": PHASE_LABELS.get(snap["phase"], snap["phase"]),
                "age": _duration(snap["age_seconds"]),
                "game_age": _duration(snap["game_seconds"]) if snap["game_seconds"] else "—",
            }
        )
    context = {
        **admin.site.each_context(request),
        "title": "Активни стаи",
        "rooms": rooms,
        "players_online": manager.players_online(),
    }
    return TemplateResponse(request, "admin/game/active_rooms.html", context)


@require_POST
def _active_rooms_action(request):
    code = (request.POST.get("code") or "").upper()
    action = request.POST.get("action")
    if action == "close":
        if async_to_sync(manager.close_room)(code):
            messages.success(request, f"Стаята {code} е затворена.")
        else:
            messages.error(request, f"Няма активна стая {code}.")
    elif action == "message":
        text = (request.POST.get("text") or "").strip()
        if not text:
            messages.error(request, "Напиши съобщение.")
        elif async_to_sync(manager.system_message)(code, text):
            messages.success(request, f"Съобщението е изпратено до {code}.")
        else:
            messages.error(request, f"Няма активна стая {code}.")
    return redirect("admin:active_rooms")


_original_get_urls = admin.site.get_urls


def _get_urls():
    custom = [
        path("active-rooms/", admin.site.admin_view(active_rooms_view), name="active_rooms"),
    ]
    return custom + _original_get_urls()


admin.site.get_urls = _get_urls
admin.site.site_header = "Админ"
admin.site.index_title = "Табло"


# ------------------------------------------------------------------ модели
class PlayerResultInline(TabularInline):
    model = PlayerResult
    extra = 0
    fields = ("place", "name", "points", "is_bot")
    readonly_fields = fields
    can_delete = False
    show_change_link = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(GameRecord)
class GameRecordAdmin(ModelAdmin):
    list_display = ("room_code", "ended_at", "player_count", "rounds", "winner_name", "rules_display", "duration_display")
    list_filter = (("ended_at", RangeDateFilter), ("player_count", RangeNumericFilter))
    list_filter_submit = True
    search_fields = ("room_code", "winner_name", "results__name")
    date_hierarchy = "ended_at"
    inlines = [PlayerResultInline]
    readonly_fields = (
        "room_code", "started_at", "ended_at", "player_count", "rounds", "winner_name", "house_rules", "target_score",
    )

    def get_search_results(self, request, queryset, search_term):
        queryset, _ = super().get_search_results(request, queryset, search_term)
        return queryset.distinct(), False

    def has_add_permission(self, request):
        return False

    @display(description="Домашни правила")
    def rules_display(self, obj):
        return ", ".join(obj.house_rules) or "—"

    @display(description="Продължителност")
    def duration_display(self, obj):
        return _duration(obj.duration.total_seconds())


@admin.register(PlayerResult)
class PlayerResultAdmin(ModelAdmin):
    list_display = ("name", "place", "points", "is_bot", "user", "game", "game_date")
    list_filter = (
        ("game__ended_at", RangeDateFilter),
        ("game__player_count", RangeNumericFilter),
        "is_bot",
        "place",
    )
    list_filter_submit = True
    search_fields = ("name", "game__room_code")
    list_select_related = ("game",)
    readonly_fields = ("game", "user", "name", "points", "place", "is_bot")

    def has_add_permission(self, request):
        return False

    @display(description="Дата", ordering="game__ended_at")
    def game_date(self, obj):
        return timezone.localtime(obj.game.ended_at).strftime("%d.%m.%Y %H:%M")


@admin.register(PlayerStats)
class PlayerStatsAdmin(ModelAdmin):
    list_display = ("name", "registered_display", "games", "wins", "total_points", "win_rate_display", "last_played")
    search_fields = ("name", "user__username")
    ordering = ("-wins", "-total_points")
    list_filter = (("last_played", RangeDateFilter), ("games", RangeNumericFilter))
    list_filter_submit = True
    readonly_fields = ("key", "user", "last_played")

    @display(description="Акаунт", boolean=True)
    def registered_display(self, obj):
        return obj.user_id is not None

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _win_rate=ExpressionWrapper(F("wins") * 100.0 / F("games"), output_field=FloatField())
        )

    @display(description="Процент победи", ordering="_win_rate")
    def win_rate_display(self, obj):
        return f"{obj.win_rate:.1f}%"


@admin.register(GameSettings)
class GameSettingsAdmin(ModelAdmin):
    fieldsets = (
        ("Игра", {"fields": ("target_score", "turn_timer")}),
        (
            "Домашни правила по подразбиране",
            {"fields": ("stacking", "seven_zero", "jump_in", "draw_until_playable", "challenge")},
        ),
        ("Сървър", {"fields": ("max_rooms", "home_message")}),
    )

    def has_add_permission(self, request):
        return not GameSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = GameSettings.load()
        return redirect("admin:game_gamesettings_change", obj.pk)


@admin.register(BannedName)
class BannedNameAdmin(ModelAdmin):
    list_display = ("word", "created_at")
    search_fields = ("word",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        reset_banned_cache()

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        reset_banned_cache()

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        reset_banned_cache()


@admin.register(Profile)
class ProfileAdmin(ModelAdmin):
    list_display = ("display_name", "user", "avatar_display", "created_at")
    search_fields = ("display_name", "user__username", "user__email")
    readonly_fields = ("created_at",)
    list_select_related = ("user",)

    @display(description="Аватар")
    def avatar_display(self, obj):
        from django.utils.html import format_html

        return format_html(
            '<span style="display:inline-grid;place-items:center;width:28px;height:28px;border-radius:50%;background:{}">{}</span>',
            obj.avatar_color,
            obj.avatar_emoji or obj.display_name[:2].upper(),
        )


@admin.register(RoomSnapshot)
class RoomSnapshotAdmin(ModelAdmin):
    """Само за справка: снимките се пишат автоматично от сървъра."""

    list_display = ("code", "phase_display", "players_display", "updated_at")
    readonly_fields = ("code", "data", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @display(description="Фаза")
    def phase_display(self, obj):
        game = obj.data.get("game")
        return PHASE_LABELS.get(game["phase"] if game else "lobby", "?")

    @display(description="Играчи")
    def players_display(self, obj):
        return ", ".join(s["name"] for s in obj.data.get("seats", []))
