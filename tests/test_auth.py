from secrets import token_urlsafe

from auth_helpers import csrf, sign_in
from sqlalchemy import select

from app import db
from app.models import AuditLog, User


def test_login_normalizes_email_and_shows_only_assigned_roles(auth_account):
    app, _, email, password = auth_account
    client = app.test_client()

    response = sign_in(client, f" {email.upper()} ", password)
    assert response.status_code == 303
    assert response.location == "/dashboard"
    assert client.get("/").location == "/dashboard"

    page = client.get("/dashboard")
    assert b"Example Student" in page.data
    assert b"<li>Student</li>" in page.data
    assert b"System Administrator" not in page.data
    assert page.headers["Cache-Control"] == "no-store"
    assert page.headers["Referrer-Policy"] == "same-origin"

    with app.app_context():
        event = db.session.scalar(
            select(AuditLog).where(AuditLog.event_type == "login")
        )
        assert event.outcome == "success"
        assert event.details == {}


def test_wrong_unknown_and_disabled_logins_use_the_same_message(auth_account):
    app, user_id, email, password = auth_account
    for rejected_email, rejected_password in (
        (email, token_urlsafe(20)),
        ("other@example.test", password),
    ):
        response = sign_in(app.test_client(), rejected_email, rejected_password)
        assert response.status_code == 401
        assert b"The email or password is incorrect." in response.data

    with app.app_context():
        db.session.get(User, user_id).status = "disabled"
        db.session.commit()

    response = sign_in(app.test_client(), email, password)
    assert response.status_code == 401
    assert b"The email or password is incorrect." in response.data
    assert password.encode() not in response.data


def test_anonymous_pages_and_missing_csrf(auth_account):
    app, _, _, _ = auth_account
    client = app.test_client()

    assert client.get("/dashboard").location == "/login"
    assert client.get("/account/password").location == "/login"
    assert client.get("/logout").status_code == 405
    for path in ("/login", "/logout", "/account/password"):
        assert client.post(path).status_code == 400


def test_change_password_revokes_both_browsers(auth_account):
    app, _, email, password = auth_account
    client, other = app.test_client(), app.test_client()
    assert sign_in(client, email, password).status_code == 303
    assert sign_in(other, email, password).status_code == 303

    form = client.get("/account/password")
    new_password = token_urlsafe(20)
    fields = {
        "csrf_token": csrf(form),
        "current_password": "incorrect",
        "new_password": new_password,
        "confirm_password": new_password,
    }
    assert client.post("/account/password", data=fields).status_code == 400
    fields["current_password"] = password
    assert client.post("/account/password", data=fields).status_code == 303
    assert client.get("/dashboard").location == "/login"
    assert other.get("/dashboard").location == "/login"
    assert sign_in(client, email, password).status_code == 401
    assert sign_in(other, email, new_password).status_code == 303
