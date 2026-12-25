"""Settings for EasyKharcha.

One file, not a base/dev/prod split — Step 1 is foundation only. Everything that differs between a
laptop and a real deployment is read from the environment, not from which file gets imported.
"""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, True),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env.str("DJANGO_SECRET_KEY", default="dev-only-insecure-key-change-me")
DEBUG = env.bool("DEBUG", default=True)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["*"] if DEBUG else [])

INSTALLED_APPS = [
    # Platform-staff support tool only (see accounts.User.is_staff) — sessions/messages below exist
    # only because django.contrib.admin needs them; the API itself stays JWT-only (see REST_FRAMEWORK).
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "accounts",
    "businesses",
    "geo",
    "audit",
    "stock",
    "purchases",
    "counts",
    "wastage",
    "sales",
    "invoices",
    "orders",
    "tabs",
    "countimport",
    "alerts",
    "reports",
    "ai",
    "whatsapp",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Admin-only login throttle — see config/admin_security.py. DRF views are unaffected by
    # CsrfViewMiddleware above: APIView.as_view() marks every API view csrf_exempt itself.
    "config.admin_security.AdminLoginRateLimitMiddleware",
    # Read-only businesses (unpaid, past grace) can read but not write — businesses/billing.py.
    "businesses.middleware.ReadOnlyBusinessMiddleware",
    # A Manager's menu/recipe/stock edits under the owner's switch are written to the audit log.
    "businesses.menu_audit.ManagerMenuAuditMiddleware",
    # Cached stock figures are refreshed after any API write; slow API calls are logged as JSON.
    "config.request_logging.StockVersionMiddleware",
    "config.request_logging.SlowRequestMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# Not /admin/, so it isn't guessable from the outside. Trailing slash enforced so config/urls.py's
# path() always gets a clean prefix regardless of how the env var is written.
ADMIN_URL_PATH = env.str("ADMIN_URL_PATH", default="manage-ek/").strip("/") + "/"

# SQLite by default so a clean clone needs nothing extra. Set DATABASE_URL to point at the Postgres
# in docker-compose.yml when that's actually wanted — see README.
DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}
# SQLite has no row locks (select_for_update is a no-op there). IMMEDIATE makes every atomic block take
# SQLite's single write lock up front and wait for it, so concurrent writers queue instead of failing
# with "database is locked" mid-transaction (the invoice number sequence relies on this in dev;
# Postgres uses a real row lock).
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    DATABASES["default"].setdefault("OPTIONS", {}).update(
        {"transaction_mode": "IMMEDIATE", "timeout": 20}
    )

# Keep a database connection open for a minute instead of reconnecting on every request (Postgres only:
# SQLite has no connection cost), and check it is still alive before reuse.
if DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3":
    DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

# API requests slower than this are logged as JSON (config/request_logging.py).
SLOW_REQUEST_MS = env.int("SLOW_REQUEST_MS", default=800)

AUTH_USER_MODEL = "accounts.User"

# Uploaded files are runtime data, not source code: gitignored (see .gitignore's `media/` entry) and
# overridable so a real deployment can point this at a storage volume outside the deployed code tree
# entirely, the same way DATABASE_URL overrides the dev sqlite default above.
MEDIA_ROOT = env.str("MEDIA_ROOT", default=str(BASE_DIR / "media"))
MEDIA_URL = "/media/"

# Collected at image build time (Step 17's backend/Dockerfile) into a volume Caddy serves directly —
# Django itself never serves these in production.
STATIC_URL = "/static/"
STATIC_ROOT = env.str("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))

# Argon2 first (used for every new hash); the rest are Django's own defaults, kept only so a password
# hashed by a prior algorithm would still verify — there are none yet, since this user model is new.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    # JWT only — no SessionAuthentication, so contrib.sessions is still not needed.
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.AllowAny",),
    "EXCEPTION_HANDLER": "config.exceptions.exception_handler",
}

# Email (the sales notifications). Environment only; empty EMAIL_HOST means "not configured": the worker
# then logs each email and carries on, and signup never fails because of email.
EMAIL_HOST = env.str("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env.str("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env.str("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env.str("DEFAULT_FROM_EMAIL", default="EasyKharcha <noreply@easykharcha.com>")
# Where the Django admin lives, for the link in the sales email.
ADMIN_BASE_URL = env.str("ADMIN_BASE_URL", default="https://api.easykharcha.com")

# WhatsApp Cloud API (Meta). Environment only; never logged. Empty means automatic bills can't send.
WA_TOKEN = env.str("WA_TOKEN", default="")
WA_PHONE_NUMBER_ID = env.str("WA_PHONE_NUMBER_ID", default="")
WA_WABA_ID = env.str("WA_WABA_ID", default="")
WA_VERIFY_TOKEN = env.str("WA_VERIFY_TOKEN", default="")
WA_APP_SECRET = env.str("WA_APP_SECRET", default="")

# Errors go to stdout (the container log), with the full traceback — an unhandled 500 used to leave
# only the access-log line behind.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "plain",
        },
    },
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        # Slow API requests, one JSON line each (config/request_logging.py).
        "easykharcha.slow": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=60)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=30)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# Shown to the user at signup; stored on the user as consent_version so a later change to the
# consent text can be told apart from what an existing user actually agreed to.
CONSENT_VERSION = env.str("CONSENT_VERSION", default="1.0")

# Interface + flag only (accounts/otp.py) — no OTP endpoint exists yet, so this has no effect yet.
OTP_REQUIRED = env.bool("OTP_REQUIRED", default=False)

LOGIN_LOCKOUT_THRESHOLD = 5
# A 4-6 digit PIN has far fewer combinations than a password, so a PIN account locks out sooner.
PIN_LOGIN_LOCKOUT_THRESHOLD = 3
LOGIN_LOCKOUT_MINUTES = 15

MAX_BUSINESSES_PER_USER = env.int("MAX_BUSINESSES_PER_USER", default=3)
MAX_LOGO_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_TEAM_MEMBERS_PER_BUSINESS = env.int("MAX_TEAM_MEMBERS_PER_BUSINESS", default=10)
# stock-items/bulk/ and sell-items/bulk/'s per-request row cap (stock/views.py's _rows_from_request)
# — a large scanned menu can carry more dishes than the old hardcoded 100 in one "Add N dishes" tap.
MAX_BULK_ROWS = env.int("MAX_BULK_ROWS", default=500)

# (attempts, window in seconds). Dev-only LocMemCache backs this — see accounts/ratelimit.py.
RATE_LIMITS = {
    "signup_per_mobile": (5, 3600),
    # Step 16's reports smoke checks add 2 more signups (their own business, plus a brand-new one for
    # the empty-state check) on top of the ~17 the suite already made on one shared dev IP — raised
    # from 20 so the full `npm run smoke` run doesn't trip its own rate limit, same reasoning as
    # login_per_ip below. Step 23d's first-count and gap-window checks add 2 more owners on top of
    # that — raised again, 30 -> 32. Step 44v1: configurable via env, since a browser flow/responsive
    # session on one shared dev IP can run through this many signups across repeated local runs;
    # default unchanged in production.
    "signup_per_ip": (env.int("RATE_LIMIT_SIGNUP_PER_IP", default=32), 3600),
    "login_per_mobile": (10, 900),
    # Stricter than a password login's — same reasoning as PIN_LOGIN_LOCKOUT_THRESHOLD above.
    "login_per_mobile_pin": (5, 900),
    # Step 14's smoke suite alone makes 33 login calls across its role-switch scenarios (one shared
    # dev IP) — raised from 30 so the full `npm run smoke` run doesn't trip its own rate limit.
    "login_per_ip": (50, 900),
    # Platform-staff admin login (config/admin_security.py) — stricter than the app's own login,
    # since this is a handful of staff, not thousands of business owners.
    "admin_login_per_ip": (10, 900),
}

# Step 7b: local test runs only. Raises the per-IP signup/login limits so repeated browser/smoke runs
# on one dev IP don't hit 429. Needs DEBUG on AND DEV_RELAX_THROTTLES=True in the local backend/.env;
# with DEBUG off the flag is ignored. Not set in any production or example env file.
DEV_RELAX_THROTTLES = DEBUG and env.bool("DEV_RELAX_THROTTLES", default=False)
if DEV_RELAX_THROTTLES:
    RATE_LIMITS["signup_per_ip"] = (1000, 3600)
    RATE_LIMITS["login_per_ip"] = (1000, 900)

# Step 7: one BusinessSettings row per business, seeded with these at creation. Chosen for a small
# Indian F&B/retail business: a late-morning cutoff for logging yesterday's count, a food-cost
# target in the commonly-cited 28-35% range, and alert thresholds loose enough not to cry wolf on
# normal day-to-day variation.
BUSINESS_SETTINGS_DEFAULTS = {
    "day_starts_hour": 5,
    "count_deadline_hour": 11,
    "closing_count_hour": 20,
    "target_cost_pct": 30,
    "wastage_alert_pct": 5,
    "rate_creep_pct": 10,
    "gap_alert_pct": 10,
    "expiry_warn_days": 2,
}
BUSINESS_SETTINGS_RANGES = {
    "day_starts_hour": (0, 12),
    "count_deadline_hour": (0, 23),
    "closing_count_hour": (0, 23),
    "target_cost_pct": (1, 100),
    "wastage_alert_pct": (0, 100),
    "rate_creep_pct": (0, 100),
    "gap_alert_pct": (0, 100),
    "expiry_warn_days": (1, 30),
}

# Step C1: AI menu reading / recipe suggestions (backend/ai/). AI_FAKE short-circuits every call to
# a deterministic canned result (tests/dev/CI) so nothing here ever reaches the real API unless an
# operator explicitly sets AI_FAKE=false, which deploy/.env.production.example does.
ANTHROPIC_API_KEY = env.str("ANTHROPIC_API_KEY", default="")
AI_MODEL_MENU = env.str("AI_MODEL_MENU", default="claude-haiku-5-5")
AI_MODEL_RECIPE = env.str("AI_MODEL_RECIPE", default="claude-haiku-5-5")
# Step EK-1: kitchen-base discovery (backend/ai/base_discovery.py) — same tier as menu/recipe calls.
AI_MODEL_KITCHEN = env.str("AI_MODEL_KITCHEN", default="claude-haiku-5-5")
# Step S4a: reading one imported customer bill (backend/invoices/import_jobs.py).
AI_MODEL_INVOICE = env.str("AI_MODEL_INVOICE", default="claude-sonnet-5-5")
# Step S4b: the one call per import that suggests which of the owner's items an unmatched bill line is.
AI_MODEL_INVOICE_MATCH = env.str("AI_MODEL_INVOICE_MATCH", default=AI_MODEL_INVOICE)
# Tried once, only when the first call's result fails schema validation — see ai/provider/base.py.
AI_MODEL_FALLBACK = env.str("AI_MODEL_FALLBACK", default="claude-sonnet-5-5")
AI_FAKE = env.bool("AI_FAKE", default=DEBUG)
# Dev only, and only while AI_FAKE is on: which canned bill (ai/provider/invoice_fixtures.py) an Import
# invoice upload gets when it names none, so the app UI can run the whole import flow with no AI cost.
# Has no effect at all when AI_FAKE is off.
AI_FAKE_DEFAULT_FIXTURE = env.str("AI_FAKE_DEFAULT_FIXTURE", default="fomo_14753")
# Where an uploaded menu's photos/PDF sit between being saved and being read — never MEDIA_ROOT,
# since these are deleted right after the job finishes or fails (ai/files.py), not kept like a logo.
AI_TEMP_ROOT = env.str("AI_TEMP_ROOT", default=str(BASE_DIR / "ai_tmp"))
AI_DAILY_SCANS_PER_BUSINESS = env.int("AI_DAILY_SCANS_PER_BUSINESS", default=5)
# Whole-deployment spend cap, not per-business — see ai/limits.py's monthly_cost_cap_exceeded.
AI_MONTHLY_CAP_USD = Decimal(env.str("AI_MONTHLY_CAP_USD", default="20"))
# Defaults are the Haiku-tier list price per 1M tokens at the time this was written — check
# Anthropic's current pricing before trusting these for real budgeting, same note as the example file.
AI_PRICE_IN_PER_MTOK = Decimal(env.str("AI_PRICE_IN_PER_MTOK", default="1.00"))
AI_PRICE_OUT_PER_MTOK = Decimal(env.str("AI_PRICE_OUT_PER_MTOK", default="5.00"))

# Step S3e: private image storage (payment proofs now, imported bill photos later). A directory OUTSIDE
# the public MEDIA_ROOT (Caddy serves MEDIA_ROOT to anyone), mounted into the backend and worker
# containers only, and read back only through an authenticated view (invoices/views.py).
PRIVATE_MEDIA_ROOT = env.str("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media"))
# How long a stored image is kept, counted from its upload date and always using the CURRENT value
# (changing it affects images already stored). The daily purge is `manage.py purge_invoice_images`.
INVOICE_IMAGE_RETENTION_DAYS = env.int("INVOICE_IMAGE_RETENTION_DAYS", default=60)
# An uploaded proof that never got attached to an invoice is deleted after this many hours.
INVOICE_PROOF_UNATTACHED_HOURS = env.int("INVOICE_PROOF_UNATTACHED_HOURS", default=24)
# Step S4a: bill reads per business per day for Import invoice. Its own bucket: it never uses (or is
# blocked by) the menu-scan bucket AI_DAILY_SCANS_PER_BUSINESS. The monthly AI cost cap still applies.
INVOICE_IMPORT_DAILY_CAP = env.int("INVOICE_IMPORT_DAILY_CAP", default=30)
# Step 79 (SC-3): reading a photographed stock-count sheet. Its own model and its own daily bucket
# (never shares the bill or menu-scan ones). AI_FAKE_STOCK_FIXTURE: which canned sheet the fake
# returns (ai/provider/count_fixtures.py); no effect when AI_FAKE is off.
AI_MODEL_STOCK_COUNT = env.str("AI_MODEL_STOCK_COUNT", default="claude-sonnet-5-5")
AI_MODEL_STOCK_COUNT_MATCH = env.str("AI_MODEL_STOCK_COUNT_MATCH", default=AI_MODEL_STOCK_COUNT)
STOCK_COUNT_IMPORT_DAILY_CAP = env.int("STOCK_COUNT_IMPORT_DAILY_CAP", default=30)
AI_FAKE_STOCK_FIXTURE = env.str("AI_FAKE_STOCK_FIXTURE", default="handwritten_sheet")

# Dev default matches the Expo web dev server (mobile/package.json's `start` script, :8081) and the
# production web export served locally for service-worker testing (scripts/serve_web.mjs, :8082).
# Override with a comma-separated CORS_ALLOWED_ORIGINS in .env for anything else.
CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=[
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "http://localhost:8082",
        "http://127.0.0.1:8082",
    ],
)

# Step 8d: lets a phone on the same Wi-Fi reach the dev server at this machine's LAN IP (printed by
# `npm run dev`) without hardcoding that address anywhere. Private-network ranges only, and only in
# DEBUG — never matched in a real deployment, where CORS_ALLOWED_ORIGINS above should be set instead.
if DEBUG:
    CORS_ALLOWED_ORIGIN_REGEXES = [
        r"^http://192\.168\.\d{1,3}\.\d{1,3}:(8081|8082)$",
        r"^http://10\.\d{1,3}\.\d{1,3}\.\d{1,3}:(8081|8082)$",
        r"^http://172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}:(8081|8082)$",
    ]

# Step 17: production-only. None of this is reachable with the DEBUG default (True), so local dev and
# `npm run smoke`/`flow` (which make dozens of rapid signup/login calls) are unaffected.
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# LocMemCache (Django's default, used above implicitly until now) is per-process — fine for one
# `runserver`, not for gunicorn's 2 worker processes in production, which don't share memory and would
# each enforce accounts/ratelimit.py's login/signup limits independently. A file cache on the
# container's own filesystem is shared by every worker in the same container, with nothing extra to
# run (no Redis) — light on a 1 vCPU / 2 GB droplet.
CACHE_BACKEND = env.str("CACHE_BACKEND", default="django.core.cache.backends.locmem.LocMemCache")
CACHES = {"default": {"BACKEND": CACHE_BACKEND}}
if "filebased" in CACHE_BACKEND:
    CACHES["default"]["LOCATION"] = env.str("CACHE_LOCATION", default="/var/cache/easykharcha")

if not DEBUG:
    # Caddy terminates TLS and forwards plain HTTP internally — this is how Django knows the original
    # request was actually HTTPS (for secure cookies, HSTS, request.is_secure()).
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=2592000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False

    # A general safety net across the whole API, independent of and in addition to the
    # signup/login-specific limits in accounts/views.py — shares the same cache above, so it's
    # consistent across both gunicorn workers too.
    REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"] = ["rest_framework.throttling.AnonRateThrottle"]
    REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {"anon": env.str("API_RATE_LIMIT", default="30/min")}
