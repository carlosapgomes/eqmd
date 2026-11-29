"""Browser-run settings: exclusive test DB, isolated files/cache (verification.md)."""

import os

from config.test_settings import *

RUN_ID = os.environ.get("LAB_BROWSER_RUN_ID", "local")
_DB_NAME = "test_lab_browser_" + "".join(c for c in RUN_ID if c.isalnum())

DATABASES: dict = {
    "default": {
        "ENGINE": os.getenv("DATABASE_ENGINE", "django.db.backends.postgresql"),
        "NAME": os.getenv("DATABASE_NAME", "eqmd_dev"),
        "USER": os.getenv("DATABASE_USER", ""),
        "PASSWORD": os.getenv("DATABASE_PASSWORD", ""),
        "HOST": os.getenv("DATABASE_HOST", ""),
        "PORT": os.getenv("DATABASE_PORT", ""),
        "TEST": {"NAME": _DB_NAME},
    }
}

LAB_BROWSER_RUN_ID = RUN_ID

# Real allauth login for the synthetic account: the app authenticates by
# email (ACCOUNT_LOGIN_METHODS={"email"}) and the fixture marks the
# synthetic address verified. The browser run keeps the default
# ACCOUNT_EMAIL_VERIFICATION="mandatory" production policy (config/settings.py)
# and relies on that verified synthetic address, not a relaxed policy.
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_EMAIL_VERIFICATION = "mandatory"

# Isolated email/cache/files for the rehearsal run.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": f"lab-browser-{RUN_ID}",
    }
}
MEDIA_ROOT = os.path.join(os.getenv("LAB_BROWSER_ROOT", "/tmp"), "media")

ALLOWED_HOSTS = ["127.0.0.1", "localhost"]


def assert_browser_settings_safe() -> None:
    name = DATABASES["default"]["TEST"]["NAME"]
    if not name.startswith("test_lab_browser_"):
        raise AssertionError(f"Browser DB name is not exclusive: {name}")
    if name in {"eqmd_dev", "postgres", "test_eqmd_dev"}:
        raise AssertionError("Browser settings must never target the dev database")
    if ACCOUNT_EMAIL_VERIFICATION != "mandatory":
        raise AssertionError(
            "Browser settings must keep the mandatory email verification policy"
        )
    if "*" in ALLOWED_HOSTS:
        raise AssertionError("Browser settings must restrict ALLOWED_HOSTS to loopback")
