"""Настройки на проекта. Тайните и зависимите от средата стойности идват от .env."""
import os
from pathlib import Path

from django.templatetags.static import static
from django.urls import reverse_lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DEBUG", False)
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key"
    else:
        raise RuntimeError("Липсва SECRET_KEY в .env")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "daphne",  # runserver върви през ASGI (WebSocket)
    "unfold",
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "game",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "game.context_processors.game_meta",
            ],
        },
    },
]

ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = None

REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            # redis-py 8 има socket_timeout 5 s по подразбиране, а channels-redis
            # чака с BZPOPMIN също 5 s: без по-дълъг timeout празните връзки падат.
            "CONFIG": {"hosts": [{"address": REDIS_URL, "socket_timeout": 30}]},
        }
    }
else:
    # Само за локална разработка: работи в рамките на един процес.
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").strip().lower()
if DB_ENGINE == "mysql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.environ.get("DB_NAME", "posledna"),
            "USER": os.environ.get("DB_USER", "posledna"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "3306"),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {
                "charset": "utf8mb4",  # кирилица и емоджита в аватарите
                "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
            },
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DATABASE_PATH") or BASE_DIR / "db.sqlite3",
            "OPTIONS": {"timeout": 20},
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "bg"
LANGUAGES = [("bg", "Български")]
TIME_ZONE = "Europe/Sofia"
USE_I18N = True
USE_TZ = True

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"game": {"handlers": ["console"], "level": "INFO"}},
}

# ------------------------------------------------------------------ играта
# Името е на едно място: смени го тук и навсякъде в интерфейса се сменя.
GAME_NAME = "Последна"
GAME_SHOUT = "Последна!"

GAME_BOT_DELAY = (0.8, 1.5)  # секунди преди ход на бот
GAME_BOT_CATCH_DELAY = (1.2, 2.5)  # бот хваща непредупредена последна карта
GAME_OFFLINE_BOT_AFTER = 60  # след толкова секунди офлайн бот играе вместо играча
GAME_EMPTY_ROOM_TTL = 600  # празните стаи се изтриват след 10 минути
GAME_RATE_LIMIT = 10  # съобщения в секунда от един клиент
GAME_NAME_MAX = 16
GAME_CHAT_MAX = 200
# „Бърза игра“: стая с непознати. Ако до GAME_QUICK_WAIT секунди не се съберат
# GAME_QUICK_TARGET играчи, празните места се пълнят с ботове и играта тръгва.
GAME_QUICK_WAIT = 20
GAME_QUICK_TARGET = 4
GAME_QUICK_TIMER = 30  # таймер за хода с непознати, за да не блокира някой играта

# ------------------------------------------------------------------ админ
UNFOLD = {
    "SITE_TITLE": f"{GAME_NAME} · Админ",
    "SITE_HEADER": GAME_NAME,
    "SITE_SUBHEADER": "Управление и статистика",
    "SITE_URL": "/",
    "SITE_SYMBOL": "playing_cards",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "DASHBOARD_CALLBACK": "game.admin.dashboard_callback",
    "COLORS": {
        "primary": {
            "50": "oklch(97.5% .02 175)",
            "100": "oklch(94% .05 175)",
            "200": "oklch(89% .09 175)",
            "300": "oklch(82% .12 175)",
            "400": "oklch(74% .14 175)",
            "500": "oklch(66% .14 175)",
            "600": "oklch(57% .12 175)",
            "700": "oklch(49% .10 175)",
            "800": "oklch(41% .08 175)",
            "900": "oklch(35% .06 175)",
            "950": "oklch(25% .05 175)",
        },
    },
    "SIDEBAR": {
        "show_search": False,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Игра",
                "items": [
                    {"title": "Табло", "icon": "dashboard", "link": reverse_lazy("admin:index")},
                    {"title": "Активни стаи", "icon": "meeting_room", "link": reverse_lazy("admin:active_rooms")},
                    {"title": "Изиграни игри", "icon": "history", "link": reverse_lazy("admin:game_gamerecord_changelist")},
                    {"title": "Резултати", "icon": "format_list_numbered", "link": reverse_lazy("admin:game_playerresult_changelist")},
                    {"title": "Статистика на играчи", "icon": "leaderboard", "link": reverse_lazy("admin:game_playerstats_changelist")},
                    {"title": "Профили", "icon": "badge", "link": reverse_lazy("admin:game_profile_changelist")},
                    {"title": "Снимки на стаи", "icon": "save", "link": reverse_lazy("admin:game_roomsnapshot_changelist")},
                ],
            },
            {
                "title": "Настройки",
                "items": [
                    {"title": "Настройки по подразбиране", "icon": "tune", "link": reverse_lazy("admin:game_gamesettings_changelist")},
                    {"title": "Забранени думи", "icon": "block", "link": reverse_lazy("admin:game_bannedname_changelist")},
                    {"title": "Потребители", "icon": "person", "link": reverse_lazy("admin:auth_user_changelist")},
                ],
            },
        ],
    },
}
