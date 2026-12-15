"""Модели за история, статистика, настройки, профили и снимки на активните стаи.

Игрите се играят в паметта (rooms.py), а снимка на всяка стая се записва в RoomSnapshot,
за да оцелеят при рестарт на сървъра. Моделите работят и със SQLite, и с MySQL.
"""
from django.conf import settings
from django.db import models

TIMER_CHOICES = [(0, "Изключен"), (15, "15 секунди"), (30, "30 секунди"), (60, "60 секунди")]

HOUSE_RULE_NAMES = {
    "stacking": "Трупане",
    "seven_zero": "7-0",
    "jump_in": "Скачане извън ред",
    "draw_until_playable": "Теглене до карта",
    "challenge": "Оспорване на +4",
}


class GameSettings(models.Model):
    """Единствен запис с настройките по подразбиране за новите стаи."""

    target_score = models.PositiveIntegerField("Точки до победа", default=500)
    turn_timer = models.PositiveSmallIntegerField("Таймер за хода", choices=TIMER_CHOICES, default=0)
    stacking = models.BooleanField("Трупане на +2 / +4", default=False)
    seven_zero = models.BooleanField("Правило 7-0", default=False)
    jump_in = models.BooleanField("Скачане извън ред", default=False)
    draw_until_playable = models.BooleanField("Теглене до карта, която може да се изиграе", default=False)
    challenge = models.BooleanField("Оспорване на +4", default=True)
    max_rooms = models.PositiveIntegerField("Максимален брой стаи", default=100)
    home_message = models.TextField("Съобщение на началния екран", blank=True)

    class Meta:
        verbose_name = "Настройки на играта"
        verbose_name_plural = "Настройки на играта"

    def __str__(self):
        return "Настройки на играта"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass  # записът винаги съществува

    @classmethod
    def load(cls) -> "GameSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def rules_dict(self) -> dict:
        return {
            "target_score": self.target_score,
            "turn_timer": self.turn_timer,
            "stacking": self.stacking,
            "seven_zero": self.seven_zero,
            "jump_in": self.jump_in,
            "draw_until_playable": self.draw_until_playable,
            "challenge": self.challenge,
        }


class GameRecord(models.Model):
    room_code = models.CharField("Код на стаята", max_length=8, db_index=True)
    started_at = models.DateTimeField("Начало", db_index=True)
    ended_at = models.DateTimeField("Край")
    player_count = models.PositiveSmallIntegerField("Брой играчи")
    rounds = models.PositiveSmallIntegerField("Брой рундове")
    winner_name = models.CharField("Победител", max_length=32)
    house_rules = models.JSONField("Домашни правила", default=list, blank=True)
    target_score = models.PositiveIntegerField("Точки до победа", default=500)

    class Meta:
        verbose_name = "Изиграна игра"
        verbose_name_plural = "Изиграни игри"
        ordering = ["-ended_at"]

    def __str__(self):
        return f"{self.room_code} · {self.ended_at:%d.%m.%Y %H:%M}"

    @property
    def duration(self):
        return self.ended_at - self.started_at


class PlayerResult(models.Model):
    game = models.ForeignKey(GameRecord, on_delete=models.CASCADE, related_name="results", verbose_name="Игра")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="results", verbose_name="Акаунт",
    )
    name = models.CharField("Име", max_length=32, db_index=True)
    points = models.IntegerField("Точки")
    place = models.PositiveSmallIntegerField("Място")
    is_bot = models.BooleanField("Бот", default=False)

    class Meta:
        verbose_name = "Резултат"
        verbose_name_plural = "Резултати"
        ordering = ["game", "place"]

    def __str__(self):
        return f"{self.place}. {self.name} ({self.points})"


class PlayerStats(models.Model):
    # Ключ: "u:<id>" за регистриран играч, "g:<име с малки букви>" за гост.
    # (MySQL не поддържа условни уникални индекси, затова е отделно поле.)
    key = models.CharField("Ключ", max_length=48, unique=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="stats", verbose_name="Акаунт",
    )
    name = models.CharField("Име", max_length=32, db_index=True)
    games = models.PositiveIntegerField("Игри", default=0)
    wins = models.PositiveIntegerField("Победи", default=0)
    total_points = models.PositiveIntegerField("Общо точки", default=0)
    last_played = models.DateTimeField("Последна игра", null=True, blank=True)

    class Meta:
        verbose_name = "Статистика на играч"
        verbose_name_plural = "Статистика на играчи"
        ordering = ["-wins", "-total_points"]

    def __str__(self):
        return self.name

    @property
    def win_rate(self) -> float:
        return round(100 * self.wins / self.games, 1) if self.games else 0.0

    @property
    def is_registered(self) -> bool:
        return self.user_id is not None


class BannedName(models.Model):
    word = models.CharField("Дума", max_length=64, unique=True)
    created_at = models.DateTimeField("Добавена", auto_now_add=True)

    class Meta:
        verbose_name = "Забранена дума"
        verbose_name_plural = "Забранени думи"
        ordering = ["word"]

    def __str__(self):
        return self.word

    def save(self, *args, **kwargs):
        self.word = self.word.strip().lower()
        super().save(*args, **kwargs)


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    display_name = models.CharField("Име в играта", max_length=16, unique=True)
    # Името с малки букви: уникалността не зависи от главните букви и на SQLite (кирилица).
    name_key = models.CharField(max_length=16, unique=True, editable=False)
    avatar_color = models.CharField("Цвят на аватара", max_length=7, default="#2dd4bf")
    avatar_emoji = models.CharField("Емоджи", max_length=8, blank=True)
    prefs = models.JSONField("Настройки", default=dict, blank=True)
    created_at = models.DateTimeField("Регистриран", auto_now_add=True)

    class Meta:
        verbose_name = "Профил"
        verbose_name_plural = "Профили"
        ordering = ["display_name"]

    def __str__(self):
        return self.display_name

    @staticmethod
    def key_for(name: str) -> str:
        return name.strip().casefold()[:16]

    def save(self, *args, **kwargs):
        self.name_key = self.key_for(self.display_name)
        super().save(*args, **kwargs)

    @property
    def avatar(self) -> dict:
        return {"color": self.avatar_color, "emoji": self.avatar_emoji}


class RoomSnapshot(models.Model):
    """Последното състояние на активна стая. Възстановява се при старт на сървъра."""

    code = models.CharField("Код", max_length=8, primary_key=True)
    data = models.JSONField("Състояние")
    updated_at = models.DateTimeField("Обновена", auto_now=True)

    class Meta:
        verbose_name = "Снимка на стая"
        verbose_name_plural = "Снимки на стаи"

    def __str__(self):
        return self.code
