"""Django settings for the Naru Sales backend.

All deployment-specific values come from environment variables so the same
codebase runs in Docker Compose, CI, and cloud environments.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes")


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,api")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    # Naru apps
    "accounts",
    "ingestion",
    "insights",
    "ai",
    "activation",
    "alerts",
    "telegram_bot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "naru.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "naru.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "naru"),
        "USER": os.environ.get("POSTGRES_USER", "naru"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "naru"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- DRF ---------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# --- CORS --------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:3000")

# --- Celery ------------------------------------------------------------
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BEAT_SCHEDULE = {
    "evaluate-daily-triggers": {
        "task": "activation.tasks.evaluate_triggers_all_stores",
        "schedule": 60 * 60 * 24,
    },
    "evaluate-daily-alerts": {
        "task": "alerts.tasks.evaluate_alerts_all_stores",
        "schedule": 60 * 60 * 24,
    },
    "detect-anomalies-daily": {
        "task": "ai.tasks.detect_anomalies_all_stores",
        "schedule": 60 * 60 * 24,
    },
}

# --- Email (verification) ----------------------------------------------
EMAIL_BACKEND = os.environ.get(
    "DJANGO_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@narusales.local")
FRONTEND_BASE_URL = os.environ.get("FRONTEND_BASE_URL", "http://localhost:3000")

# --- Uploads ------------------------------------------------------------
UPLOAD_MAX_BYTES = int(os.environ.get("UPLOAD_MAX_BYTES", 50 * 1024 * 1024))  # 50 MB
UPLOAD_ALLOWED_EXTENSIONS = (".csv", ".xlsx")
# Required canonical fields must reach this confidence to be auto-mapped.
MAPPING_CONFIDENCE_THRESHOLD = float(os.environ.get("MAPPING_CONFIDENCE_THRESHOLD", 0.7))

# --- Insight engine defaults --------------------------------------------
BASKET_MIN_SUPPORT = float(os.environ.get("BASKET_MIN_SUPPORT", 0.01))
BASKET_MIN_CONFIDENCE = float(os.environ.get("BASKET_MIN_CONFIDENCE", 0.2))
BASKET_MIN_LIFT = float(os.environ.get("BASKET_MIN_LIFT", 1.2))
REPURCHASE_MIN_INTERVALS = int(os.environ.get("REPURCHASE_MIN_INTERVALS", 5))
CHURN_AT_RISK_MULTIPLIER = float(os.environ.get("CHURN_AT_RISK_MULTIPLIER", 1.5))
CHURN_CHURNED_MULTIPLIER = float(os.environ.get("CHURN_CHURNED_MULTIPLIER", 3.0))
CHURN_MODEL_MIN_CUSTOMERS = int(os.environ.get("CHURN_MODEL_MIN_CUSTOMERS", 500))

# --- AI layer ------------------------------------------------------------
GOOGLE_GENAI_API_KEY = os.environ.get("GOOGLE_GENAI_API_KEY", "")
GENAI_MODEL_FAST = os.environ.get("GENAI_MODEL_FAST", "gemini-2.5-flash")
GENAI_MODEL_SQL = os.environ.get("GENAI_MODEL_SQL", "gemini-2.5-pro")
AI_DAILY_QUOTA_TEXT_TO_SQL = int(os.environ.get("AI_DAILY_QUOTA_TEXT_TO_SQL", 50))
AI_DAILY_QUOTA_COPY = int(os.environ.get("AI_DAILY_QUOTA_COPY", 30))
AI_DAILY_QUOTA_EXPLANATIONS = int(os.environ.get("AI_DAILY_QUOTA_EXPLANATIONS", 200))
TEXT_TO_SQL_ROW_LIMIT = int(os.environ.get("TEXT_TO_SQL_ROW_LIMIT", 200))
TEXT_TO_SQL_TIMEOUT_MS = int(os.environ.get("TEXT_TO_SQL_TIMEOUT_MS", 10_000))
# Dedicated read-only role for the text-to-SQL agent (defense in depth).
ANALYTICS_DB_USER = os.environ.get("ANALYTICS_DB_USER", "")
ANALYTICS_DB_PASSWORD = os.environ.get("ANALYTICS_DB_PASSWORD", "")

# --- Telegram bot ---------------------------------------------------------
# All three unset => the bot integration is inert (webhook rejects, client
# no-ops, settings UI hides the card).
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "")
TELEGRAM_LINK_CODE_TTL_MINUTES = int(os.environ.get("TELEGRAM_LINK_CODE_TTL_MINUTES", 10))

# Cache: webhook update dedupe (SETNX+TTL semantics via cache.add).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}
