import re
from secrets import token_urlsafe

from auth_helpers import csrf, sign_in
from sqlalchemy import select
from test_instructor import teaching_client

from app import db
from app.models import AuditLog, Course, PasswordResetToken, Role, User, UserRole
from app.passwords import matches_password
from app.recovery import token_hash


def test_sys_provisions_and_manages_scoped_roles(academic_data):
    app, password, users, courses, _, _ = academic_data
    operator = teaching_client(academic_data, "sys")
    officer = teaching_client(academic_data, "sec")
    endpoint = "/admin/users/new"
    page = operator.get(endpoint)
    assert page.status_code == 200 and b"Create account" in page.data
    assert b"Manage accounts" in operator.get("/dashboard").data
    for client in (officer, teaching_client(academic_data, "dad-a")):
        assert client.get(endpoint).status_code == 403
        assert (
            client.post(
                endpoint, data={"csrf_token": csrf(client.get("/dashboard"))}
            ).status_code
            == 403
        )
    assert app.test_client().get(endpoint).location == "/login"

    initial = token_urlsafe(20)
    fields = {
        "csrf_token": csrf(page),
        "current_password": password,
        "university_id": " new-123 ",
        "full_name": "<strong>Fictional User</strong>",
        "email": " New.User@securelms.example.test ",
        "initial_password": initial,
    }
    assert (
        operator.post(
            endpoint, data={**fields, "current_password": "wrong"}
        ).status_code
        == 400
    )
    assert (
        operator.post(endpoint, data={**fields, "email": "bad-email"}).status_code
        == 400
    )
    assert operator.post(endpoint, data=fields).status_code == 303
    assert operator.post(endpoint, data=fields).status_code == 409

    email = "new.user@securelms.example.test"
    with app.app_context():
        target = db.session.scalar(select(User).where(User.email == email))
        assert target.university_id == "NEW-123" and matches_password(target, initial)
        assert target.password_hash != initial
        user_id = target.id
        department = db.session.get(Course, courses["DEMO101"]).department_id
        role_ids = dict(db.session.execute(select(Role.code, Role.id)).all())

    listing = operator.get("/admin/users").data
    assert b"&lt;strong&gt;" in listing and b"<strong>Fictional User" not in listing
    assert initial.encode() not in listing
    new_browser = app.test_client()
    assert sign_in(new_browser, email, initial).status_code == 303
    roles = f"/admin/users/{user_id}/roles"
    grant = {
        **fields,
        "action": "grant",
        "role_id": role_ids["DAD"],
        "department_id": department,
    }
    assert operator.post(roles, data={**grant, "department_id": 0}).status_code == 400
    assert (
        operator.post(roles, data={**grant, "role_id": role_ids["STU"]}).status_code
        == 400
    )
    assert operator.post(roles, data=grant).status_code == 303
    assert new_browser.get("/dashboard").location == "/login"
    assert sign_in(new_browser, email, initial).status_code == 303
    assert b"Demo Computing" in new_browser.get("/department/courses").data
    assert b"Demo Design" not in new_browser.get("/department/courses").data

    assert operator.post(roles, data={**grant, "action": "revoke"}).status_code == 303
    assert new_browser.get("/dashboard").location == "/login"
    assert operator.post(roles, data={**grant, "action": "revoke"}).status_code == 409

    last = f"/admin/users/{users['SYS']}"
    assert (
        operator.post(
            last + "/status", data={**fields, "status": "disabled"}
        ).status_code
        == 409
    )
    assert (
        operator.post(
            last + "/roles",
            data={
                **grant,
                "action": "revoke",
                "role_id": role_ids["SYS"],
                "department_id": 0,
            },
        ).status_code
        == 409
    )
    with app.app_context():
        admin = db.session.get(User, users["SYS"])
        assert admin.status == "active"
        assert (
            db.session.scalar(
                select(UserRole).where(
                    UserRole.user_id == admin.id, UserRole.role_id == role_ids["SYS"]
                )
            )
            is not None
        )
        events = db.session.scalars(
            select(AuditLog).where(AuditLog.target_id == user_id)
        ).all()
        assert {"user_created", "role_granted", "role_revoked"} <= {
            e.event_type for e in events
        }
        assert password not in str([e.details for e in events])
        assert initial not in str([e.details for e in events])


def test_sys_status_and_recovery_revoke_only_intended_sessions(academic_data):
    app, password, users, _, _, _ = academic_data
    operator = teaching_client(academic_data, "sys")
    student = teaching_client(academic_data, "stu-a")
    unrelated = teaching_client(academic_data, "stu-b")
    student_id = users["STU-A"]
    prefix = f"/admin/users/{student_id}"
    status_url = prefix + "/status"
    reset_url = prefix + "/reset-password"
    page = operator.get(status_url)
    assert b"Issue recovery code" in page.data
    fields = {"csrf_token": csrf(page), "current_password": password}
    assert (
        operator.post(status_url, data={**fields, "status": "disabled"}).status_code
        == 303
    )
    assert student.get("/dashboard").location == "/login"
    assert unrelated.get("/dashboard").status_code == 200
    assert operator.post(reset_url, data=fields).status_code == 409
    assert (
        operator.post(status_url, data={**fields, "status": "active"}).status_code
        == 303
    )

    assert sign_in(student, "stu-a@securelms.example.test", password).status_code == 303
    assert operator.get(reset_url).status_code == 405
    assert (
        operator.post(reset_url, data={"current_password": password}).status_code == 400
    )
    issued = operator.post(reset_url, data=fields)
    assert issued.status_code == 200 and issued.headers["Cache-Control"] == "no-store"
    code = re.search(rb"<code>([A-Za-z0-9_-]+)</code>", issued.data)[1].decode()
    assert code.encode() not in operator.get(status_url).data
    with app.app_context():
        record = db.session.scalar(
            select(PasswordResetToken).where(PasswordResetToken.user_id == student_id)
        )
        assert record.token_hash == token_hash(code) and record.used_at is None
        event = db.session.scalar(
            select(AuditLog).where(
                AuditLog.event_type == "password_reset_issued",
                AuditLog.outcome == "success",
            )
        )
        assert event.target_id == student_id and event.details == {}

    recovery = app.test_client()
    replacement = token_urlsafe(20)
    response = recovery.post(
        "/account/reset",
        data={
            "csrf_token": csrf(recovery.get("/account/reset")),
            "email": "stu-a@securelms.example.test",
            "code": code,
            "new_password": replacement,
            "confirm_password": replacement,
        },
    )
    assert response.status_code == 303
    assert student.get("/dashboard").location == "/login"
    assert unrelated.get("/dashboard").status_code == 200
