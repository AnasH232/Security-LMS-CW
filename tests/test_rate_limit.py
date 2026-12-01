from auth_helpers import csrf
from sqlalchemy import select

from app import db
from app.models import AuditLog


def attempt_login(client, token, email, address, headers=None):
    return client.post(
        "/login",
        data={"email": email, "csrf_token": token},
        environ_overrides={"REMOTE_ADDR": address},
        headers=headers,
    )


def test_account_limit_applies_across_addresses_and_email_case(auth_account):
    app, _, email, _ = auth_account
    client = app.test_client()
    token = csrf(client.get("/login"))

    for number in range(5):
        response = attempt_login(client, token, email.upper(), f"192.0.2.{number + 1}")
        assert response.status_code == 401
    response = attempt_login(client, token, email, "192.0.2.20")
    assert response.status_code == 429
    assert b"Too many attempts" in response.data
    assert "Retry-After" in response.headers

    with app.app_context():
        audit = db.session.scalar(
            select(AuditLog).where(AuditLog.event_type == "rate_limit")
        )
        assert audit.details == {}
        assert audit.target_id is None


def test_ip_limit_applies_across_accounts_and_ignores_untrusted_headers(auth_account):
    app, _, _, _ = auth_account
    client = app.test_client()
    token = csrf(client.get("/login"))

    for number in range(21):
        response = attempt_login(
            client,
            token,
            f"candidate-{number}@example.test",
            "192.0.2.10",
            headers={"X-Forwarded-For": f"198.51.100.{number + 1}"},
        )
        assert response.status_code == (401 if number < 20 else 429)
