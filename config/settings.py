"""ShelfFolio settings. Secrets and options come from the .env file (never hard-code them)."""

import mimetypes
import sys
from pathlib import Path
from urllib.parse import urlsplit

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    SHOP_NAME=(str, "Emel James Store"),
)
environ.Env.read_env(BASE_DIR / ".env")

# Where the database and uploaded pictures live. On your own computer this is the project folder.
# On a host, point DATA_DIR at its persistent disk/volume (e.g. /var/data) so they survive
# redeploys. DATABASE_PATH and MEDIA_ROOT can still be set individually to override this.
DATA_DIR = Path(env("DATA_DIR", default=str(BASE_DIR)))

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# Render tells every service its own address; allow it automatically so the first deploy works.
RENDER_HOST = env("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)

# --- ShelfFolio options -------------------------------------------------
SHOP_NAME = env("SHOP_NAME")  # name of the original store (Emel James Store)
DEFAULT_BUSINESS_SLUG = env("DEFAULT_BUSINESS_SLUG", default="emel-james-store")
PLATFORM_NAME = "ShelfFolio"
# Owner account details come from .env (used only by the create_owner command)
OWNER_USERNAME = env("OWNER_USERNAME", default="")
OWNER_PASSWORD = env("OWNER_PASSWORD", default="")

# Owner login
LOGIN_URL = "owner:login"
LOGIN_REDIRECT_URL = "owner:dashboard"
LOGOUT_REDIRECT_URL = "accounts:landing"
SESSION_COOKIE_AGE = 60 * 60 * 12  # owner is logged out after 12 hours
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

# When the site is served over HTTPS (a real deployment), set SECURE_COOKIES=True in .env.
if env.bool("SECURE_COOKIES", default=False):
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_SSL_REDIRECT = True
# Behind a host that terminates HTTPS (Render, Railway, Fly, a reverse proxy...), set
# BEHIND_HTTPS_PROXY=True so Django knows the original request was HTTPS.
if env.bool("BEHIND_HTTPS_PROXY", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Full https:// origins that may submit forms, e.g. https://shelffolio.example.com
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
if RENDER_HOST:
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOST}")
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "catalog",
    "accounts",
    "dashboard",
    "orders",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves CSS/JS files when DEBUG is off
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "allauth.account.middleware.AccountMiddleware",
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
                "catalog.context_processors.shop",
                "orders.context.owner_counts",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Without DATABASE_URL the data is in a file on this computer (SQLite). With it, the data is in a
# hosted Postgres database (see docs/hosted-data.md). Automated tests never use the hosted one.
TESTING = "pytest" in sys.modules or sys.argv[1:2] == ["test"]
DATABASE_URL = env("TEST_DATABASE_URL" if TESTING else "DATABASE_URL", default="")
LOCAL_DATABASE = {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": env("DATABASE_PATH", default=str(DATA_DIR / "db.sqlite3")),
}
if DATABASE_URL:
    hosted = env.db_url_config(DATABASE_URL)
    hosted["CONN_MAX_AGE"] = 60
    hosted["CONN_HEALTH_CHECKS"] = True
    if hosted.get("HOST") not in ("localhost", "127.0.0.1", ""):
        hosted.setdefault("OPTIONS", {}).setdefault("sslmode", "require")
    DATABASES = {"default": hosted}
    if not TESTING:
        DATABASES["local"] = LOCAL_DATABASE  # read by "manage.py copy_to_cloud"
else:
    DATABASES = {"default": LOCAL_DATABASE}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Manila"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(DATA_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Compresses static files; run "python manage.py collectstatic" when deploying.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# Hosted picture storage (any S3-compatible service). Without S3_BUCKET pictures stay in MEDIA_ROOT.
mimetypes.add_type("image/webp", ".webp")  # Windows does not always know it
S3_BUCKET = "" if TESTING else env("S3_BUCKET", default="")
if S3_BUCKET:
    S3_ENDPOINT_URL = env("S3_ENDPOINT_URL")
    # The public web address of the bucket. For Supabase it is worked out from the endpoint.
    MEDIA_PUBLIC_URL = env("MEDIA_PUBLIC_URL", default="")
    endpoint_host = urlsplit(S3_ENDPOINT_URL).netloc
    if not MEDIA_PUBLIC_URL and ".supabase." in endpoint_host:
        project_host = endpoint_host.replace(".storage.supabase.", ".supabase.")
        MEDIA_PUBLIC_URL = f"https://{project_host}/storage/v1/object/public/{S3_BUCKET}"
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": S3_BUCKET,
            "endpoint_url": S3_ENDPOINT_URL,
            "region_name": env("S3_REGION"),
            "access_key": env("S3_ACCESS_KEY_ID"),
            "secret_key": env("S3_SECRET_ACCESS_KEY"),
            "addressing_style": "path",
            "signature_version": "s3v4",
            "default_acl": None,
            "querystring_auth": False,
            "file_overwrite": True,  # picture names are already unique
            "custom_domain": MEDIA_PUBLIC_URL.split("://", 1)[-1].rstrip("/") or None,
            "url_protocol": "http:" if MEDIA_PUBLIC_URL.startswith("http://") else "https:",
            "object_parameters": {"CacheControl": "public, max-age=31536000"},
        },
    }

# Errors and requests go to the console, which every host shows in its logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Google sign-in (django-allauth) ---------------------------------------
# Keys come from .env (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET); see README.
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
ACCOUNT_ADAPTER = "accounts.sso.AccountAdapter"  # no allauth e-mail/password sign-up
SOCIALACCOUNT_ADAPTER = "accounts.sso.SocialAdapter"  # links Google users to owners / shoppers
SOCIALACCOUNT_LOGIN_ON_GET = True  # the "Continue with Google" link goes straight to Google
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "APPS": (
            [{"client_id": GOOGLE_CLIENT_ID, "secret": GOOGLE_CLIENT_SECRET, "key": ""}]
            if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET
            else []
        ),
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"prompt": "select_account"},
    }
}

# --- Order notifications ----------------------------------------------------
# Email: console in development (messages print in the terminal); real SMTP in production.
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="").replace(" ", "")  # Gmail shows it in groups of 4
# Real email is used as soon as the host, user and password are all filled in. Until then emails
# only print in the terminal. Set EMAIL_BACKEND yourself to override this.
EMAIL_BACKEND = env("EMAIL_BACKEND", default="") or (
    "django.core.mail.backends.smtp.EmailBackend"
    if (EMAIL_HOST and EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)
    else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_TIMEOUT = 15
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="ShelfFolio <no-reply@localhost>")
# The public address of the site, used in links inside emails sent when nobody is browsing.
SITE_URL = env("SITE_URL", default="")
# Text messages and Messenger need accounts with outside providers. Until those are set
# up, these stay "none" and ShelfFolio records the message and shows a click-to-send link instead.
SMS_PROVIDER = env("SMS_PROVIDER", default="none")
META_PAGE_ACCESS_TOKEN = env("META_PAGE_ACCESS_TOKEN", default="")
# SMS (SMS_PROVIDER=semaphore): https://semaphore.co
SEMAPHORE_API_KEY = env("SEMAPHORE_API_KEY", default="")
SEMAPHORE_SENDER_NAME = env("SEMAPHORE_SENDER_NAME", default="")  # optional, must be approved by Semaphore
# Messenger (Meta Graph API). The webhook needs the app secret and verify token.
META_PAGE_ID = env("META_PAGE_ID", default="")
META_APP_SECRET = env("META_APP_SECRET", default="")
META_VERIFY_TOKEN = env("META_VERIFY_TOKEN", default="")
META_GRAPH_VERSION = env("META_GRAPH_VERSION", default="v23.0")
# The approved "utility message" used for updates later than 24h (made by manage.py setup_messenger)
META_UTILITY_TEMPLATE = env("META_UTILITY_TEMPLATE", default="shelffolio_order_update")
META_UTILITY_LANGUAGE = env("META_UTILITY_LANGUAGE", default="en")
