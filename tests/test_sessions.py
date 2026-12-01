from datetime import UTC, datetime, timedelta

import pytest
from auth_helpers import csrf, sign_in
from flask import session
from sqlalchemy import select

from app import db
from app.models import User
from app.session_store import session_model


def copy_cookie(app, cookie):
    client = app.test_client()
    client.set_cookie(cookie.key, cookie.value)
    return client


def test_session_rotation_postgres_storage_and_logout(auth_account):
    app, _, email, password = auth_account
    client = app.test_client()
    client.get("/login")
    name = app.config["SESSION_COOKIE_NAME"]
    anonymous = client.get_cookie(name)
    assert sign_in(client, email, password).status_code == 303
    logged_in = client.get_cookie(name)
    assert anonymous.value != logged_in.value
    assert logged_in.http_only and logged_in.same_site == "Lax"
    assert copy_cookie(app, anonymous).get("/dashboard").location == "/login"

    store_id = "session:" + logged_in.value
    with app.app_context():
        stored = db.session.scalar(
            select(session_model).where(session_model.session_id == store_id)
        )
        assert stored.data
        assert password.encode() not in stored.data

    token = csrf(client.get("/dashboard"))
    assert client.post("/logout", data={"csrf_token": token}).status_code == 303
    assert client.get_cookie(name) is None
    assert copy_cookie(app, logged_in).get("/dashboard").location == "/login"
    with app.app_context():
        assert (
            db.session.scalar(
                select(session_model).where(session_model.session_id == store_id)
            )
            is None
        )


def test_stale_inflight_session_cannot_restore_a_logged_out_row(auth_account):
    app, _, email, password = auth_account
    client = app.test_client()
    assert sign_in(client, email, password).status_code == 303
    cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
    token = csrf(client.get("/dashboard"))
    with app.test_request_context(
        "/dashboard", headers={"Cookie": f"{cookie.key}={cookie.value}"}
    ):
        stale = session._get_current_object()
        assert stale["user_id"]

    assert client.post("/logout", data={"csrf_token": token}).status_code == 303
    with app.app_context():
        app.session_interface._upsert_session(
            app.permanent_session_lifetime, stale, "session:" + cookie.value
        )

    assert copy_cookie(app, cookie).get("/dashboard").location == "/login"


@pytest.mark.parametrize("invalidate", ["disable", "version"])
def test_database_changes_are_checked_on_each_request(auth_account, invalidate):
    app, user_id, email, password = auth_account
    client = app.test_client()
    assert sign_in(client, email, password).status_code == 303
    with app.app_context():
        user = db.session.get(User, user_id)
        if invalidate == "disable":
            user.status = "disabled"
        else:
            user.session_version += 1
        db.session.commit()
    assert client.get("/dashboard").location == "/login"


def test_idle_timeout_after_30_minutes(auth_account):
    app, _, email, password = auth_account
    clock = [1_000_000]
    app.config["AUTH_CLOCK"] = lambda: clock[0]
    client = app.test_client()
    assert sign_in(client, email, password).status_code == 303

    clock[0] += 1799
    assert client.get("/dashboard").status_code == 200
    clock[0] += 1800
    assert client.get("/dashboard").location == "/login"


def test_active_session_still_expires_after_eight_hours(auth_account):
    app, _, email, password = auth_account
    clock = [1_000_000]
    app.config["AUTH_CLOCK"] = lambda: clock[0]
    client = app.test_client()
    assert sign_in(client, email, password).status_code == 303

    for _ in range(23):
        clock[0] += 20 * 60
        assert client.get("/dashboard").status_code == 200
    clock[0] += 20 * 60
    assert client.get("/dashboard").location == "/login"


def test_session_cleanup_removes_expired_rows(migrated_app):
    with migrated_app.app_context():
        db.session.add(
            session_model(
                session_id="test-expired",
                data=b"x",
                expiry=datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1),
            )
        )
        db.session.commit()

    result = migrated_app.test_cli_runner().invoke(args=["session_cleanup"])
    assert result.exit_code == 0, result.output
    with migrated_app.app_context():
        assert db.session.scalar(select(session_model)) is None


def test_https_response_sets_secure_host_only_cookie(auth_account):
    app, _, email, password = auth_account
    app.config["SESSION_COOKIE_SECURE"] = True
    client = app.test_client()
    response = sign_in(
        client,
        email,
        password,
        base_url="https://localhost",
        headers={"Referer": "https://localhost/login"},
    )
    assert response.status_code == 303
    cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
    assert cookie.secure and cookie.http_only and cookie.same_site == "Lax"
    assert cookie.origin_only and cookie.path == "/"
