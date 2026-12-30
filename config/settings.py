import os
from pathlib import Path
from dotenv import load_dotenv
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')
# Off unless explicitly turned on (DJANGO_DEBUG=1 in a local .env), so a forgotten setting never exposes error details.
DEBUG = os.environ.get('DJANGO_DEBUG', '0') == '1'
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'dev-only-change-this-key-before-deployment')
if not DEBUG and SECRET_KEY == 'dev-only-change-this-key-before-deployment':
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('Set DJANGO_SECRET_KEY to a strong secret in production.')
ALLOWED_HOSTS = [h.strip() for h in os.environ.get('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',') if h.strip()]
CSRF_TRUSTED_ORIGINS = [u.strip() for u in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',') if u.strip()]
# Render sets RENDER_EXTERNAL_HOSTNAME (e.g. elimusuite-x1y2.onrender.com) automatically; allow it so the site works on any service name.
_render_host = os.environ.get('RENDER_EXTERNAL_HOSTNAME', '').strip()
if _render_host and _render_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_render_host)
    CSRF_TRUSTED_ORIGINS.append(f'https://{_render_host}')
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'django.contrib.humanize',
    'school',
    'academics',
    'community',
    'fintech',
    'reports',
    'resources',
    'analytics',
    'timetabling',
    'payroll',
    'printouts',
    'parentcomms',
    'aiquestions',
    'transport',
    'boarding',
    'welfare',
    'stores',
    'bursaries',
    'groups',
    'gate',
    'portfolio',
    'safeguard',
    'mobileapi',
    'fleet',
    'families',
    'schoolplus',
    'teaching',
    'finplus',
    'governance',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'school.middleware.SchoolTenantMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'fintech.middleware.LedgerErrorMiddleware',
    'safeguard.stepup.StepUpMiddleware',
]
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'], 'APP_DIRS': True,
    'OPTIONS': {'builtins': ['school.templatetags.elimu_nav'], 'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'school.context_processors.school_identity',
    ]},
}]
WSGI_APPLICATION = 'config.wsgi.application'
# PostgreSQL is the default and required runtime database. SQLite is enabled only
# for the one-time legacy export step in migrate_sqlite_to_postgres.bat.
if os.environ.get('ELIMUSUITE_EXPORT_SQLITE') == '1':
    # Same rule as PostgreSQL below: every request is one transaction, so a refused ledger posting (e.g. a closed period) rolls the whole operation back.
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3', 'ATOMIC_REQUESTS': True}}
else:
    from urllib.parse import parse_qs, unquote, urlparse
    from django.core.exceptions import ImproperlyConfigured

    DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
    if not DATABASE_URL:
        raise ImproperlyConfigured(
            'DATABASE_URL must point to a PostgreSQL database. See .env.example.'
        )
    parsed = urlparse(DATABASE_URL)
    if parsed.scheme not in ('postgres', 'postgresql') or not parsed.path.lstrip('/'):
        raise ImproperlyConfigured('DATABASE_URL must be a valid PostgreSQL connection URL.')
    query_options = parse_qs(parsed.query)
    sslmode = query_options.get('sslmode', [None])[0]
    if not sslmode:
        sslmode = 'require' if os.environ.get('DATABASE_SSL', '0') == '1' else 'disable'
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': unquote(parsed.path.lstrip('/')),
            'USER': unquote(parsed.username or ''),
            'PASSWORD': unquote(parsed.password or ''),
            'HOST': parsed.hostname or '127.0.0.1',
            'PORT': parsed.port or 5432,
            'CONN_MAX_AGE': int(os.environ.get('DB_CONN_MAX_AGE', '60')),
            # Every request is one transaction: a refused ledger posting rolls back the whole operation.
            'ATOMIC_REQUESTS': True,
            'OPTIONS': {'sslmode': sslmode},
        }
    }
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Nairobi'
USE_I18N = True
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Added to the stylesheet and script addresses so every deploy is fetched fresh, even by devices with an old saved copy.
ASSET_VERSION = (os.environ.get('RENDER_GIT_COMMIT') or os.environ.get('ASSET_VERSION') or 'v6')[:12]
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Production runs behind HTTPS (Render, or nginx + Let's Encrypt on a VPS; the proxy must send X-Forwarded-Proto).
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = 'same-origin'
    SECURE_SSL_REDIRECT = os.environ.get('DJANGO_SECURE_SSL_REDIRECT', '1') == '1'  # plain http:// is always sent to https://
    SECURE_REDIRECT_EXEMPT = [r'^health/$']
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_HSTS_SECONDS', '31536000'))  # browsers use HTTPS only, for a year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get('DJANGO_HSTS_SUBDOMAINS', '0') == '1'
    SECURE_HSTS_PRELOAD = False

SESSION_COOKIE_AGE = int(os.environ.get('SESSION_COOKIE_AGE', str(60 * 60 * 10)))  # 10 hours
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# ---------------------------------------------------------------- esedu v3 integrations
# Public URL used to build M-Pesa callback addresses (must be HTTPS in production).
# Public address used in M-Pesa / bank callback URLs. On Render it defaults to the service's own address (RENDER_EXTERNAL_URL).
PUBLIC_BASE_URL = (os.environ.get('PUBLIC_BASE_URL', '') or os.environ.get('RENDER_EXTERNAL_URL', '')).rstrip('/')
# Key used to encrypt M-Pesa credentials at rest. Defaults to SECRET_KEY; set it separately so
# rotating SECRET_KEY does not make saved credentials unreadable.
FIELD_ENCRYPTION_KEY = os.environ.get('FIELD_ENCRYPTION_KEY', '')

# Optional S3-compatible storage for uploads (AWS S3, DigitalOcean Spaces, Cloudflare R2, Backblaze B2).
if os.environ.get('USE_S3', '0') == '1':
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3.S3Storage'}
    AWS_ACCESS_KEY_ID = os.environ.get('S3_ACCESS_KEY_ID', '')
    AWS_SECRET_ACCESS_KEY = os.environ.get('S3_SECRET_ACCESS_KEY', '')
    AWS_STORAGE_BUCKET_NAME = os.environ.get('S3_BUCKET', '')
    AWS_S3_ENDPOINT_URL = os.environ.get('S3_ENDPOINT_URL') or None
    AWS_S3_REGION_NAME = os.environ.get('S3_REGION') or None
    AWS_DEFAULT_ACL = None
    AWS_QUERYSTRING_AUTH = True          # private files get short-lived signed URLs
    AWS_QUERYSTRING_EXPIRE = 600
else:
    MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', str(BASE_DIR / 'media')))

LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'formatters': {'plain': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'plain'}},
    'root': {'handlers': ['console'], 'level': os.environ.get('LOG_LEVEL', 'INFO')},
    'loggers': {'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False}},
}

# Email (password resets, notifications). Without SMTP settings, emails print to the log.
if os.environ.get('EMAIL_HOST'):
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_HOST = os.environ['EMAIL_HOST']
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
    EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
    EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
    EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', '1') == '1'
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'esedu <no-reply@localhost>')


# Assistance buttons shown on every page (WhatsApp and phone call)
SUPPORT_WHATSAPP = os.environ.get('SUPPORT_WHATSAPP', '+254728907096').strip()
SUPPORT_PHONE = os.environ.get('SUPPORT_PHONE', SUPPORT_WHATSAPP).strip()
