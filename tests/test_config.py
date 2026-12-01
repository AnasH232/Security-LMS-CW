from secrets import token_hex

import pytest

from app import create_app


@pytest.fixture
def production_environment(monkeypatch):
    monkeypatch.delenv("SECURELMS_ENV", raising=False)
    monkeypatch.setenv("SECURELMS_DATABASE_URL", "postgresql+psycopg:///securelms")
    monkeypatch.setenv("SECURELMS_SECRET_KEY", token_hex(32))
    monkeypatch.setenv("SECURELMS_HTTPS_HOST", "securelms.example")


def test_production_is_default_and_debug_is_off(production_environment, monkeypatch):
    monkeypatch.setenv("FLASK_DEBUG", "1")
    app = create_app()

    assert not app.debug
    assert not app.testing
    assert app.config["WTF_CSRF_ENABLED"]
    assert app.config["SESSION_COOKIE_HTTPONLY"]
    assert app.config["SESSION_COOKIE_SECURE"]
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["TRUSTED_HOSTS"] == ["securelms.example"]


@pytest.mark.parametrize(
    "setting",
    [
        "SECURELMS_DATABASE_URL",
        "SECURELMS_SECRET_KEY",
        "SECURELMS_HTTPS_HOST",
    ],
)
def test_production_requires_configuration(
    production_environment, monkeypatch, setting
):
    monkeypatch.delenv(setting)

    with pytest.raises(RuntimeError, match=setting):
        create_app()


def test_production_rejects_http_and_ignores_forwarded_scheme(production_environment):
    client = create_app().test_client()
    response = client.get(
        "/",
        base_url="http://securelms.example",
        headers={"X-Forwarded-Proto": "https"},
    )

    assert response.status_code == 400
    assert b"HTTPS is required." in response.data


def test_production_rejects_an_untrusted_host(production_environment):
    response = create_app().test_client().get("/", base_url="https://invalid.example")

    assert response.status_code == 400


def test_production_accepts_https_on_the_trusted_host(production_environment):
    response = create_app().test_client().get("/", base_url="https://securelms.example")

    assert response.status_code == 302
    assert response.headers["Location"] == "/login"


def test_testing_requires_a_dedicated_database(monkeypatch):
    monkeypatch.setenv(
        "SECURELMS_TEST_DATABASE_URL", "postgresql+psycopg:///securelms_dev"
    )

    with pytest.raises(RuntimeError, match="must point to the securelms_test database"):
        create_app("testing")


def test_testing_refuses_sqlite(monkeypatch):
    monkeypatch.setenv("SECURELMS_TEST_DATABASE_URL", "sqlite:///:memory:")

    with pytest.raises(RuntimeError, match="must use postgresql"):
        create_app("testing")


def test_testing_rejects_a_database_override_in_the_query(monkeypatch):
    monkeypatch.setenv(
        "SECURELMS_TEST_DATABASE_URL",
        "postgresql+psycopg:///securelms_test?dbname=securelms_dev",
    )

    with pytest.raises(RuntimeError, match="must name the database in the URL path"):
        create_app("testing")


def test_testing_never_falls_back_to_the_development_url(monkeypatch):
    monkeypatch.delenv("SECURELMS_TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("SECURELMS_DATABASE_URL", "postgresql+psycopg:///securelms_dev")

    with pytest.raises(RuntimeError, match="SECURELMS_TEST_DATABASE_URL"):
        create_app("testing")


def test_development_cannot_use_the_test_database(monkeypatch):
    monkeypatch.setenv("SECURELMS_DATABASE_URL", "postgresql+psycopg:///securelms_test")

    with pytest.raises(RuntimeError, match="reserved for testing"):
        create_app("development")


def test_wsgi_environment_cannot_select_testing(monkeypatch):
    monkeypatch.setenv("SECURELMS_ENV", "testing")

    with pytest.raises(
        RuntimeError, match="Select the testing configuration explicitly"
    ):
        create_app()


def test_proxy_headers_require_an_opt_in_and_loopback_peer(
    production_environment, monkeypatch
):
    monkeypatch.setenv("SECURELMS_TRUST_LOOPBACK_PROXY", "1")
    client = create_app().test_client()
    options = {
        "base_url": "http://securelms.example",
        "headers": {"X-Forwarded-Proto": "https", "X-Forwarded-For": "192.0.2.20"},
    }

    direct = client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.10"}, **options)
    proxied = client.get("/", environ_overrides={"REMOTE_ADDR": "127.0.0.1"}, **options)

    assert direct.status_code == 400
    assert proxied.status_code == 302
