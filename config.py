"""Portal settings.

Institute details (printed on receipts, invoices and certificates) are edited below.
Everything secret or server-specific goes in a .env file — see .env.example and DEPLOY.md.
"""
import os
import secrets
import time
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _load_env_file(path):
    """Read KEY=VALUE lines from .env into the environment (real environment variables win)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(os.path.join(BASE_DIR, ".env"))


def _env(name, default=""):
    """Environment value; an empty value counts as not set."""
    return os.environ.get(name, "").strip() or default


def _int_env(name, default):
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _bool_env(name, default):
    value = _env(name)
    return default if value == "" else value.lower() in ("1", "true", "yes", "on")


def _apply_timezone():
    """Dates like 'today' and attendance follow Indian time even when the server runs in UTC."""
    if not hasattr(time, "tzset"):  # Windows: the computer's own clock settings are used
        return
    tz = _env("FIT_TIMEZONE", "Asia/Kolkata")
    if "/" in tz and not os.path.exists(os.path.join("/usr/share/zoneinfo", tz)):
        tz = {"Asia/Kolkata": "IST-5:30", "Asia/Calcutta": "IST-5:30"}.get(tz, tz)  # POSIX form, no tz database needed
    os.environ["TZ"] = tz
    time.tzset()


_apply_timezone()

ENV = _env("FIT_ENV", "development").lower()
PRODUCTION = ENV == "production"
DATA_DIR = _env("FIT_DATA_DIR")  # one folder for database, uploads, backups and the secret key


def _data_path(*parts, legacy):
    return os.path.join(DATA_DIR, *parts) if DATA_DIR else legacy


def _persistent_secret(folder):
    """Create a random secret key once and reuse it, so logins survive restarts."""
    path = os.path.join(folder, ".secret_key")
    os.makedirs(folder, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    for _ in range(20):  # another worker may be writing it right now
        with open(path) as fh:
            key = fh.read().strip()
        if key:
            return key
        time.sleep(0.05)
    raise RuntimeError(f"Secret key file {path} is empty")


class Config:
    ENV = ENV
    PRODUCTION = PRODUCTION
    DATA_DIR = DATA_DIR

    DATABASE = _env("FIT_DATABASE") or _data_path("fit_portal.db", legacy=os.path.join(BASE_DIR, "instance", "fit_portal.db"))
    UPLOAD_FOLDER = _env("FIT_UPLOADS") or _data_path("uploads", legacy=os.path.join(BASE_DIR, "uploads"))
    BACKUP_FOLDER = _env("FIT_BACKUPS") or _data_path("backups", legacy=os.path.join(BASE_DIR, "backups"))

    # Sessions and security
    SECRET_KEY = _env("FIT_SECRET_KEY") or _persistent_secret(os.path.dirname(DATABASE))
    SECRET_KEY_SOURCE = "environment" if _env("FIT_SECRET_KEY") else os.path.join(os.path.dirname(DATABASE), ".secret_key")
    HTTPS = _bool_env("FIT_HTTPS", PRODUCTION)               # site is served over https
    BEHIND_PROXY = _bool_env("FIT_BEHIND_PROXY", PRODUCTION)  # nginx / Caddy / Render in front
    PROXY_HOPS = _int_env("FIT_PROXY_HOPS", 1)                 # how many proxies add X-Forwarded-For
    SESSION_COOKIE_NAME = "fit_session"
    SESSION_COOKIE_SECURE = HTTPS
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=_int_env("FIT_SESSION_HOURS", 12))
    PREFERRED_URL_SCHEME = "https" if HTTPS else "http"
    BASE_URL = _env("FIT_BASE_URL").rstrip("/")  # e.g. https://portal.futureinnovation.in (used in certificate links)
    SEND_FILE_MAX_AGE_DEFAULT = timedelta(days=7)  # CSS/JS links carry a version, so long caching is safe
    MIN_PASSWORD = 8
    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCK_MINUTES = 15

    # First run: an empty database with one admin account
    ADMIN_PASSWORD = _env("FIT_ADMIN_PASSWORD")            # password for the first admin account

    # Upload limits (MB). A single request can carry several class videos, so the overall cap is larger.
    MAX_UPLOAD_MB = _int_env("FIT_MAX_UPLOAD_MB", 250)
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    ASSIGNMENT_MAX_MB = 10
    PHOTO_MAX_MB = 15
    VIDEO_MAX_MB = _int_env("FIT_VIDEO_MAX_MB", 100)
    MEDIA_PER_UPLOAD = 10
    ALLOWED_UPLOADS = {"pdf", "doc", "docx", "ppt", "pptx", "zip", "png", "jpg", "jpeg", "txt", "py", "ino"}

    INSTITUTE = {
        "name": "Future Innovation Technologies",
        "short": "F.I.T.",
        "tagline": "Innovating Education. Engineering the Future.",
        "address": "Janaki Prakashan Building, 2nd Floor, Near Pillar No. 52, "
                   "beside Bank of Maharashtra, Ashok Rajpath, Patna, Bihar 800004",
        "phone": "98701 40061 | 90656 54933 | 95071 80587",
        "email": "admin@futureinnovation.in",
        "website": "www.futureinnovation.in",
        "website_url": "https://www.futureinnovation.in",  # where the website link opens
        "gstin": "",            # add your GSTIN to show it on invoices
        "director": "Director",  # signatory title printed on certificates
    }
