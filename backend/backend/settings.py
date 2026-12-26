import os
from pathlib import Path
from dotenv import load_dotenv
from datetime import timedelta

# Базовый путь
BASE_DIR = Path(__file__).resolve().parent.parent

# Загружаем переменные окружения из .env
load_dotenv(BASE_DIR / ".env")

# Безопасность и основные параметры
SECRET_KEY = os.getenv("SECRET_KEY")
DEBUG = os.getenv("DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]

# Пользовательская модель
AUTH_USER_MODEL = 'docscanner_app.CustomUser'
AUTHENTICATION_BACKENDS = ["docscanner_app.auth_backends.CaseInsensitiveEmailBackend"]

# Google Vision credentials
GOOGLE_CREDENTIALS_PATH = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(BASE_DIR / GOOGLE_CREDENTIALS_PATH)

# Сайт (укажи свой фронтэнд URL)
SITE_URL_FRONTEND = os.getenv("SITE_URL_FRONTEND", "http://localhost:5173")
SITE_URL_BACKEND = os.getenv("SITE_URL_BACKEND", "http://localhost:8000")

WAGTAILADMIN_BASE_URL = os.environ.get('WAGTAILADMIN_BASE_URL')

TURNSTILE_SECRET = os.getenv("TURNSTILE_SECRET", "")

# Медиафайлы
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')
DATA_UPLOAD_MAX_MEMORY_SIZE = 200 * 1024 * 1024  # 200 MB


# Poppler (оставь пустым, если на сервере не нужен или путь другой)
POPPLER_PATH = os.getenv("POPPLER_PATH", "")

LIBREOFFICE_PATH = os.getenv('LIBREOFFICE_PATH', "")

WKHTMLTOIMAGE_PATH = os.getenv("WKHTMLTOIMAGE_PATH", "")

CRYPTOGRAPHY_ENCRYPTION_KEY = os.getenv("CRYPTOGRAPHY_ENCRYPTION_KEY", "")

# Skaitmenizavimas
MAILGUN_WEBHOOK_SIGNING_KEY = os.getenv('MAILGUN_WEBHOOK_SIGNING_KEY', "")

# Israsymas (outbound invoices via m.saskaituisrasymas.lt)
MAILGUN_INVOICE_API_KEY = os.getenv('MAILGUN_INVOICE_API_KEY', "")
MAILGUN_INVOICE_DOMAIN = "m.saskaituisrasymas.lt"
MAILGUN_INVOICE_API_URL = "https://api.eu.mailgun.net/v3"
MAILGUN_INVOICE_FROM_EMAIL = "noreply@m.saskaituisrasymas.lt"
MAILGUN_INVOICE_FROM_NAME = "DokSkenas"
MAILGUN_INVOICE_WEBHOOK_SIGNING_KEY = os.getenv('MAILGUN_INVOICE_WEBHOOK_SIGNING_KEY', "")


# esavitarna.lt (darbuotojų savitarna)
SAVITARNA_HOSTS = ["esavitarna.lt", "www.esavitarna.lt"]
ALLOWED_HOSTS += [h for h in SAVITARNA_HOSTS if h not in ALLOWED_HOSTS]
SAVITARNA_BASE_URL = os.getenv("SAVITARNA_BASE_URL", "https://esavitarna.lt")
MAILGUN_SAVITARNA_API_KEY = os.getenv("MAILGUN_SAVITARNA_API_KEY", MAILGUN_INVOICE_API_KEY)
MAILGUN_SAVITARNA_DOMAIN = "m.esavitarna.lt"
MAILGUN_SAVITARNA_API_URL = "https://api.eu.mailgun.net/v3"
MAILGUN_SAVITARNA_FROM = "esavitarna.lt <noreply@m.esavitarna.lt>"

DOKSKENAS_ANDROID_PACKAGE_NAME = os.getenv("DOKSKENAS_ANDROID_PACKAGE_NAME", "")

PAYMENT_ENVIRONMENT = os.getenv("PAYMENT_ENVIRONMENT", default="production")

RARFILE_UNRAR_TOOL = os.getenv('RARFILE_UNRAR_TOOL', None)
if RARFILE_UNRAR_TOOL:
    import rarfile
    rarfile.UNRAR_TOOL = RARFILE_UNRAR_TOOL

SHOPIFY_API_KEY = os.environ.get("SHOPIFY_API_KEY", "")
SHOPIFY_API_SECRET = os.environ.get("SHOPIFY_API_SECRET", "")
SHOPIFY_API_VERSION = "2026-10"
SHOPIFY_FRONTEND_URL = "https://atlyginimoskaiciuokle.com"

# Приложения
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    'django.contrib.postgres',
    
    # Ваши приложения
    "docscanner_app",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt",

    # Wagtail blog
    "wagtail.contrib.forms",
    "wagtail.contrib.redirects",
    "wagtail.embeds",
    "wagtail.sites",
    "wagtail.users",
    "wagtail.snippets",
    "wagtail.documents",
    "wagtail.images",
    "wagtail.search",
    "wagtail.admin",
    "wagtail",
    "modelcluster",
    "taggit",
    "wagtail.api.v2",

    "anymail",
]

WAGTAIL_SITE_NAME = "DokSkenas"


# Middleware
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "docscanner_app.payroll.savitarna_auth.SavitarnaHostMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "docscanner_app.view_as.ViewAsResetMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",

    "wagtail.contrib.redirects.middleware.RedirectMiddleware",
]


# Django REST Framework настройки
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "docscanner_app.view_as.ViewAsJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    "EXCEPTION_HANDLER": "docscanner_app.error_handler.exceptions.custom_exception_handler",
}

INVOICE_PUBLIC_URL = os.getenv("INVOICE_PUBLIC_URL", "https://saskaituisrasymas.lt")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
TELEGRAM_NOTIFY_SUCCESS = os.environ.get("TELEGRAM_NOTIFY_SUCCESS", "False").lower() == "true"

# CORS
CORS_ALLOWED_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS", SITE_URL_FRONTEND).split(",")
CSRF_TRUSTED_ORIGINS = os.getenv("CSRF_TRUSTED_ORIGINS", SITE_URL_FRONTEND).split(",")
CORS_ALLOW_CREDENTIALS = True


CORS_ALLOW_HEADERS = [
    "content-type",
    "authorization",
    "x-csrftoken",
    "x-requested-with",
    "content-disposition",
    "x-view-as-user",
    "x-view-as-company",
    "x-view-as-write",
]
CORS_EXPOSE_HEADERS = [
    "content-disposition",
]

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
APPEND_SLASH = True

# Templates
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

# JWT настройки
SIMPLE_JWT = {
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_COOKIE": "access_token",
    "AUTH_COOKIE_SECURE": not DEBUG,
    "AUTH_COOKIE_HTTP_ONLY": True,
    "AUTH_COOKIE_PATH": "/",
    "AUTH_COOKIE_SAMESITE": "None" if not DEBUG else "Lax",
    "AUTH_COOKIE_DOMAIN": os.getenv("JWT_COOKIE_DOMAIN", ""),
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
}

# URL / WSGI
ROOT_URLCONF = "backend.urls"
WSGI_APPLICATION = "backend.wsgi.application"

# База данных
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("PG_DATABASE"),
        "USER": os.getenv("PG_USER"),
        "PASSWORD": os.getenv("PG_PASSWORD"),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
}

# Пароли
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Язык и часовой пояс
LANGUAGE_CODE = "en-us"
TIME_ZONE = 'Europe/Vilnius'
USE_I18N = True
USE_TZ = True

# Статика
STATIC_URL = "static/"
STATIC_ROOT = os.path.join(BASE_DIR, "static")

# Stripe
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")
STRIPE_DU_PRICE_ID = os.getenv("STRIPE_DU_PRICE_ID", "")
STRIPE_DU_WEBHOOK_SECRET = os.getenv("STRIPE_DU_WEBHOOK_SECRET", "")
PAYROLL_BILLING_ENABLED = os.getenv("PAYROLL_BILLING_ENABLED", "false")

STRIPE_INV_PRO_PRICE_ID = os.getenv("STRIPE_INV_PRO_PRICE_ID", "")
STRIPE_INV_PRO_YEARLY_PRICE_ID = os.getenv("STRIPE_INV_PRO_YEARLY_PRICE_ID", "")  


# MailJet
EMAIL_BACKEND = "anymail.backends.mailjet.EmailBackend"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "dokskenas@atlyginimoskaiciuokle.com")
SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL)

ANYMAIL = {
    "MAILJET_API_KEY": os.getenv("MAILJET_API_KEY"),
    "MAILJET_SECRET_KEY": os.getenv("MAILJET_SECRET_KEY"),
}

# Hostinger SMTP — tik kontaktų formai
CONTACT_SMTP_HOST = os.getenv("CONTACT_SMTP_HOST", "smtp.hostinger.com")
CONTACT_SMTP_PORT = int(os.getenv("CONTACT_SMTP_PORT", "465"))
CONTACT_SMTP_USER = os.getenv("CONTACT_SMTP_USER", "")
CONTACT_SMTP_PASSWORD = os.getenv("CONTACT_SMTP_PASSWORD", "")
CONTACT_SMTP_USE_SSL = os.getenv("CONTACT_SMTP_USE_SSL", "true").lower() == "true"
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", CONTACT_SMTP_USER)

# ─── Cloud Integration ───
GOOGLE_DRIVE_CLIENT_ID = os.getenv("GOOGLE_DRIVE_CLIENT_ID", default="")
GOOGLE_DRIVE_CLIENT_SECRET = os.getenv("GOOGLE_DRIVE_CLIENT_SECRET", default="")
GOOGLE_DRIVE_REDIRECT_URI = os.getenv(
    "GOOGLE_DRIVE_REDIRECT_URI",
    default="https://atlyginimoskaiciuokle.com/api/cloud/google/callback"
)

DROPBOX_APP_KEY = os.getenv("DROPBOX_APP_KEY", default="")
DROPBOX_APP_SECRET = os.getenv("DROPBOX_APP_SECRET", default="")
DROPBOX_REDIRECT_URI = os.getenv(
    "DROPBOX_REDIRECT_URI",
    default="https://atlyginimoskaiciuokle.com/api/cloud/dropbox/callback"
)

FRONTEND_URL = os.getenv("SITE_URL_FRONTEND", default="https://atlyginimoskaiciuokle.com")

CLOUD_WEBHOOK_BASE_URL = os.getenv(
    "CLOUD_WEBHOOK_BASE_URL",
    default="https://atlyginimoskaiciuokle.com"
)


# Авто ID
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Celery
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"

TASKS = {
    "default": {
        "BACKEND": "django_tasks.backends.immediate.ImmediateBackend"
    }
}

# WAGTAILSEARCH_BACKENDS = {
#     "default": {
#         "BACKEND": "wagtail.search.backends.database",
#         "AUTO_UPDATE": False,
#     }
# }

# Логирование
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(asctime)s - %(name)s - %(funcName)s - %(levelname)s - %(message)s",
        },
    },
    "filters": {
        "ignore_autoreload": {
            "()": "logging.Filter",
            "name": "django.utils.autoreload",
        },
    },
    "handlers": {
        "file": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": os.path.join(BASE_DIR, "backendLogger2.log"),
            "formatter": "verbose",
        },
        "celery_file": {
            "level": "INFO",
            "class": "logging.FileHandler",
            "filename": os.path.join(BASE_DIR, "celeryTasks.log"),
            "formatter": "verbose",
        },
        "celery_beat_file": {
            "level": "INFO",
            "class": "logging.handlers.RotatingFileHandler",
            "filename": os.path.join(BASE_DIR, "celery-beat-tasks.log"),
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 3,
            "formatter": "verbose",
        },
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "filters": ["ignore_autoreload"],
        },
    },
    "loggers": {
        "django": {
            "handlers": ["file", "console"],
            "level": "INFO",
            "propagate": True,
        },
        "django.utils.autoreload": {
            "handlers": [],
            "level": "INFO",
            "propagate": False,
        },
        "docscanner_app": {
            "handlers": ["file", "console", "celery_file"],
            "level": "DEBUG",
            "propagate": False,
        },
        "celery": {
            "handlers": ["celery_file"],
            "level": "INFO",
            "propagate": False,
        },
        "celery_beat_monitor": {
            "handlers": ["celery_beat_file"],
            "level": "INFO",
            "propagate": False,
        },
    },
    "root": {
        "handlers": ["file", "console"],
        "level": "ERROR",
    },
}