import os
import re
from datetime import timedelta
from pathlib import Path
from secrets import token_hex

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

MAX_FORM_BYTES = 64 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024


class Config:
    DEBUG = False
    SESSION_COOKIE_NAME = "securelms_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_PATH = "/"
    SESSION_REFRESH_EACH_REQUEST = False
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    MAX_CONTENT_LENGTH = MAX_FORM_BYTES
    UPLOAD_DIR = None
    TRUST_LOOPBACK_PROXY = False
    WTF_CSRF_ENABLED = True


class DevelopmentConfig(Config):
    pass


class TestingConfig(Config):
    TESTING = True


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def database_url(environment):
    setting = "SECURELMS_DATABASE_URL"
    if environment == "testing":
        setting = "SECURELMS_TEST_DATABASE_URL"

    try:
        url = make_url(os.environ.get(setting, ""))
    except (ArgumentError, ValueError):
        raise RuntimeError(f"{setting} must be a PostgreSQL URL.") from None

    if url.drivername != "postgresql+psycopg" or not url.database:
        raise RuntimeError(
            f"{setting} must use postgresql+psycopg and name a database."
        )
    if "dbname" in url.query:
        raise RuntimeError(f"{setting} must name the database in the URL path.")

    if environment == "testing" and url.database != "securelms_test":
        raise RuntimeError(f"{setting} must point to the securelms_test database.")
    if environment != "testing" and url.database == "securelms_test":
        raise RuntimeError("The securelms_test database is reserved for testing.")

    return url


def configure_app(app, environment):
    if environment not in CONFIGS:
        raise RuntimeError("Select development, testing or production.")

    app.config.from_object(CONFIGS[environment])
    app.config["SECURELMS_MODE"] = environment
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url(environment)
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"hide_parameters": True}

    key = (
        token_hex(32)
        if environment == "testing"
        else os.environ.get("SECURELMS_SECRET_KEY", "")
    )
    if len(key.strip()) < 32:
        raise RuntimeError("Set SECURELMS_SECRET_KEY to a randomly generated secret.")
    app.config["SECRET_KEY"] = key

    if environment != "testing":
        upload_dir = os.environ.get("SECURELMS_UPLOAD_DIR", "").strip()
        if not upload_dir and environment == "production":
            upload_dir = "/var/lib/securelms/uploads"
        if upload_dir:
            directory = Path(upload_dir)
            if not directory.is_absolute() or directory.resolve().is_relative_to(
                Path(app.root_path).resolve().parent
            ):
                raise RuntimeError(
                    "SECURELMS_UPLOAD_DIR must be an absolute path outside the project."
                )
            app.config["UPLOAD_DIR"] = directory.resolve()

    if environment == "production":
        proxy_setting = os.environ.get("SECURELMS_TRUST_LOOPBACK_PROXY", "0")
        if proxy_setting not in ("0", "1"):
            raise RuntimeError("Set SECURELMS_TRUST_LOOPBACK_PROXY to 0 or 1.")
        app.config["TRUST_LOOPBACK_PROXY"] = proxy_setting == "1"
        hostname = os.environ.get("SECURELMS_HTTPS_HOST", "").strip()
        if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?", hostname):
            raise RuntimeError("Set SECURELMS_HTTPS_HOST to a single HTTPS hostname.")
        app.config["TRUSTED_HOSTS"] = [hostname.lower()]
