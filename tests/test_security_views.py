from uuid import uuid4

from auth_helpers import csrf
from sqlalchemy import select
from test_instructor import teaching_client

from app import db
from app.audit import record_event
from app.models import AuditLog


def test_audit_is_scoped_filtered_paginated_and_read_only(academic_data):
    app, _, users, _, _, _ = academic_data
    officer = teaching_client(academic_data, "sec")
    sys = teaching_client(academic_data, "sys")
    student = teaching_client(academic_data, "stu-a")

    with app.app_context():
        for number in range(26):
            record_event(
                "access_denied",
                "denied",
                actor_id=users["SYS"],
                target_type="course",
                target_id=9000 + number,
            )
        record_event(
            "grade_updated",
            "success",
            target_type="grade",
            target_id=10,
            details={
                "previous_grade": "22.99",
                "new_grade": "33.99",
                "password": "DiscardMe",
            },
        )
        db.session.add(
            AuditLog(
                event_type="legacy_event",
                outcome="success",
                request_id=str(uuid4()),
                details={
                    "token": "LegacySecret",
                    "role": "AnotherSecret",
                    "course_id": 12,
                },
            )
        )
        db.session.commit()
        grade_log = db.session.scalar(
            select(AuditLog).where(AuditLog.event_type == "grade_updated")
        )
        assert grade_log.details == {"previous_grade": "22.99", "new_grade": "33.99"}
        grade_log_id = grade_log.id

    audit = "/security/audit"
    assert b"Audit log" in officer.get("/dashboard").data
    assert b"Audit log" not in sys.get("/dashboard").data
    assert app.test_client().get(audit).location == "/login"
    for client in (sys, student):
        assert client.get(audit).status_code == 403
        assert client.get("/security/events").status_code == 403
    page = officer.get(audit)
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert b"grade_updated" in page.data
    for private in (
        b"LegacySecret",
        b"AnotherSecret",
        b"DiscardMe",
        b"22.99",
        b"33.99",
    ):
        assert private not in page.data

    filtered = "/security/audit?event=access_denied&outcome=denied"
    first, second = officer.get(filtered), officer.get(filtered + "&page=2")
    assert b"Next page" in first.data and b"Previous page" in second.data
    assert b"#9025" in first.data and b"#9025" not in second.data
    assert b"#9000" in second.data and b"grade_updated" not in second.data
    assert b"grade_updated" not in officer.get("/security/events").data
    assert officer.get(audit + "?page=0").status_code == 400
    assert officer.get(audit + "?event=%27or%271").status_code == 400
    assert (
        officer.post(
            audit, data={"csrf_token": csrf(page), "action": "delete"}
        ).status_code
        == 405
    )
    assert officer.delete(audit).status_code == 405
    with app.app_context():
        assert db.session.get(AuditLog, grade_log_id) is not None


def test_headers_and_role_limited_health(academic_data):
    app, _, _, _, _, _ = academic_data
    assert app.test_client().get("/health").location == "/login"
    student = teaching_client(academic_data, "stu-a")
    assert student.get("/health").status_code == 403
    assert b'id="health-link"' not in student.get("/dashboard").data
    for account in ("sys", "sec"):
        client = teaching_client(academic_data, account)
        dashboard = client.get("/dashboard")
        assert b'id="health-link" href="/health"' in dashboard.data
        assert b'id="health-result" role="status"' in dashboard.data
        assert b'/static/health.js' in dashboard.data
        response = client.get("/health")
        assert response.json == {"status": "ok"}
        assert response.headers["Cache-Control"] == "no-store"

    response = app.test_client().get("/login")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "same-origin"
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "'unsafe-inline'" not in csp
    invalid = app.test_client().post("/login", data={"password": "DontEchoThis"})
    assert invalid.status_code == 400
    assert b"Invalid form" in invalid.data and b"DontEchoThis" not in invalid.data
