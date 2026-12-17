"""Deliberately minimal: no Django database, sessions or admin.
Users live in Supabase Auth, itineraries in Supabase Postgres, recent trips in Redis."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = ["corsheaders", "api"]
MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",  # lets the Next.js frontend call this API
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {}
APPEND_SLASH = False  # URLs have no trailing slash
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True

CORS_ALLOWED_ORIGINS = [o for o in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o]

# External services
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Redis tuning
RECENT_TRIPS_MAX = 10                      # trips remembered per user
RECENT_TRIPS_TTL_SECONDS = 60 * 60 * 24 * 90
PLAN_LIMIT_PER_HOUR = 5                    # each plan = ~6 LLM calls, so cap it
GUEST_LIMIT_PER_HOUR = int(os.getenv("GUEST_LIMIT_PER_HOUR", "3"))   # public demo, per visitor IP
GUEST_LIMIT_PER_DAY = int(os.getenv("GUEST_LIMIT_PER_DAY", "60"))    # public demo, all visitors

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
