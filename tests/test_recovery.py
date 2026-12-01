from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

import pytest
from auth_helpers import csrf, sign_in
from sqlalchemy import select, update

from app import db
from app.models import AuditLog, PasswordResetToken, Role, User, UserRole
from app.recovery import issue_recovery, redeem_recovery, token_hash
from app.seed import create_user


@pytest.fixture
def recovery_accounts(auth_account):
    app, user_id, email, password = auth_account
    admin_password = token_urlsafe(20)
    with app.app_context(), db.session.begin():
        role_id = db.session.scalar(select(Role.id).where(Role.code == "SYS"))
        admin = create_user(
            "ADMIN-1", "Example Operator", "operator@example.test", admin_password
        )
        db.session.add(UserRole(user_id=admin.id, role_id=role_id))
    return app, user_id, email, password, admin_password


def issue_code(app, password, issued_at=None):
    with app.app_context(), db.session.begin():
        return issue_recovery(
            "ADMIN-1", "S-001", password, issued_at or datetime.now(UTC)
        )


def reset(client, email, code, password):
    token = csrf(client.get("/account/reset"))
    return client.post(
        "/account/reset",
        data={
            "csrf_token": token,
            "email": email,
            "code": code,
            "new_password": password,
            "confirm_password": password,
        },
    )


def test_recovery_stores_a_hash_and_revokes_other_sessions(recovery_accounts):
    app, user_id, email, password, admin_password = recovery_accounts
    old_browser, client = app.test_client(), app.test_client()
    assert sign_in(old_browser, email, password).status_code == 303
    code = issue_code(app, admin_password)

    with app.app_context():
        token = db.session.scalars(select(PasswordResetToken)).one()
        assert token.token_hash == token_hash(code)
        assert token.token_hash != code and token.used_at is None

    new_password = token_urlsafe(20)
    response = reset(client, email, code, new_password)
    assert response.status_code == 303
    assert response.location == "/login"
    assert code not in response.location
    assert old_browser.get("/dashboard").location == "/login"
    assert reset(client, email, code, token_urlsafe(20)).status_code == 400
    assert sign_in(client, email, new_password).status_code == 303

    with app.app_context():
        token = db.session.scalars(select(PasswordResetToken)).one()
        assert token.used_at is not None
        assert db.session.get(User, user_id).session_version == 2
        events = db.session.scalars(
            select(AuditLog).where(
                AuditLog.event_type.in_(("password_reset_issued", "password_reset"))
            )
        ).all()
        assert {event.outcome for event in events} == {"success", "denied"}
        assert all(event.details == {} for event in events)


def test_expired_wrong_email_and_superseded_codes_fail(recovery_accounts):
    app, _, email, password, admin_password = recovery_accounts
    client = app.test_client()
    expired = issue_code(app, admin_password, datetime.now(UTC) - timedelta(minutes=16))
    message = b"The email or code is incorrect or the code has expired."
    new_password = token_urlsafe(20)
    assert message in reset(client, email, expired, new_password).data

    superseded = issue_code(app, admin_password)
    current = issue_code(app, admin_password)
    assert message in reset(client, email, superseded, new_password).data
    assert (
        message in reset(client, "different@example.test", current, new_password).data
    )
    assert sign_in(client, email, password).status_code == 303


def test_only_active_system_admin_with_current_password_can_issue(recovery_accounts):
    app, _, _, student_password, admin_password = recovery_accounts

    with app.app_context(), db.session.begin():
        assert (
            issue_recovery("S-001", "S-001", student_password, datetime.now(UTC))
            is None
        )
        assert (
            issue_recovery("ADMIN-1", "S-001", token_urlsafe(20), datetime.now(UTC))
            is None
        )
        assert db.session.scalar(select(PasswordResetToken)) is None
        admin = db.session.scalar(select(User).where(User.university_id == "ADMIN-1"))
        admin.status = "disabled"

    assert issue_code(app, admin_password) is None


def test_changing_password_invalidates_unused_recovery_code(recovery_accounts):
    app, _, email, password, admin_password = recovery_accounts
    code = issue_code(app, admin_password)
    client = app.test_client()
    assert sign_in(client, email, password).status_code == 303
    new_password = token_urlsafe(20)
    data = {
        "csrf_token": csrf(client.get("/account/password")),
        "current_password": password,
        "new_password": new_password,
        "confirm_password": new_password,
    }
    assert client.post("/account/password", data=data).status_code == 303
    assert reset(client, email, code, token_urlsafe(20)).status_code == 400


def test_recovery_rechecks_account_status_after_locking(recovery_accounts):
    app, user_id, email, _, admin_password = recovery_accounts
    code = issue_code(app, admin_password)

    with app.app_context(), db.session.begin():
        user = db.session.get(User, user_id)
        assert user.status == "active"
        with db.engine.begin() as connection:
            connection.execute(
                update(User).where(User.id == user_id).values(status="disabled")
            )

        assert (
            redeem_recovery(email, code, token_urlsafe(20), datetime.now(UTC)) is None
        )
        assert user.status == "disabled"


def test_reset_form_requires_csrf_and_is_rate_limited(recovery_accounts):
    app, _, email, _, _ = recovery_accounts
    client = app.test_client()
    assert client.post("/account/reset").status_code == 400
    token = csrf(client.get("/account/reset"))
    new_password = token_urlsafe(20)
    for number in range(6):
        response = client.post(
            "/account/reset",
            data={
                "csrf_token": token,
                "email": email,
                "code": token_urlsafe(24),
                "new_password": new_password,
                "confirm_password": new_password,
            },
        )
        assert response.status_code == (400 if number < 5 else 429)


def test_issue_command_refuses_redirected_terminal(recovery_accounts):
    app, _, _, _, admin_password = recovery_accounts
    result = app.test_cli_runner().invoke(
        args=["issue-password-reset", "--system-id", "ADMIN-1", "--user-id", "S-001"],
        input=admin_password + "\n",
    )

    assert result.exit_code == 1
    assert "private interactive terminal" in result.output
    assert admin_password not in result.output
    with app.app_context():
        assert db.session.scalar(select(PasswordResetToken)) is None
