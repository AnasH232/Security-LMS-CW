from auth_helpers import csrf, sign_in
from sqlalchemy import select

from app import db
from app.models import AuditLog, Course


def department_client(data, account="dad-a"):
    app, password, *_ = data
    client = app.test_client()
    result = sign_in(client, f"{account}@securelms.example.test", password)
    assert result.status_code == 303
    return client


def course_departments(app, course_ids):
    with app.app_context():
        return {
            code: db.session.get(Course, course_id).department_id
            for code, course_id in course_ids.items()
        }


def test_create_course_checks_scope_validation_and_uniqueness(academic_data):
    app, _, _, courses, _, _ = academic_data
    client = department_client(academic_data)
    departments = course_departments(app, courses)
    path = "/department/courses/new"
    page = client.get(path)
    assert page.status_code == 200
    assert b"Demo Technology" in page.data
    assert b"Demo Arts" not in page.data

    fields = {
        "csrf_token": csrf(page),
        "department_id": departments["DEMO101"],
        "code": " room101 ",
        "name": " New course ",
        "description": " Example description ",
    }
    assert client.post(path, data={**fields, "code": " "}).status_code == 400
    assert (
        client.post(
            path, data={**fields, "department_id": departments["DEMO201"]}
        ).status_code
        == 404
    )
    created = client.post(path, data=fields)
    assert created.status_code == 303
    assert created.location == "/department/courses"
    assert b"New course" in client.get(created.location).data

    duplicate = client.post(path, data={**fields, "name": "Duplicate course"})
    assert duplicate.status_code == 409
    assert b"This course code is already in use." in duplicate.data
    with app.app_context():
        record = db.session.scalars(
            select(Course).where(Course.code == "ROOM101")
        ).one()
        assert (record.name, record.description, record.department_id) == (
            "New course",
            "Example description",
            departments["DEMO101"],
        )
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_created")
        ).one()
        assert event.target_id == record.id and event.outcome == "success"


def test_edit_cannot_target_another_department_or_move_the_course(academic_data):
    app, _, _, courses, _, _ = academic_data
    client = department_client(academic_data)
    departments = course_departments(app, courses)
    own = f"/department/courses/{courses['DEMO101']}/edit"
    other = f"/department/courses/{courses['DEMO201']}/edit"
    page = client.get(own)
    assert page.status_code == 200
    assert b'name="department_id"' not in page.data
    fields = {"csrf_token": csrf(page), "code": "DEMO101", "name": "Updated course"}

    assert client.get(other).status_code == 404
    assert client.post(other, data=fields).status_code == 404
    assert (
        client.post(
            own, data={**fields, "department_id": departments["DEMO201"]}
        ).status_code
        == 400
    )
    assert client.post(own, data={**fields, "code": "demo201"}).status_code == 409
    assert client.post(own, data=fields).status_code == 303
    with app.app_context():
        own_course = db.session.get(Course, courses["DEMO101"])
        other_course = db.session.get(Course, courses["DEMO201"])
        assert (own_course.name, own_course.department_id) == (
            "Updated course",
            departments["DEMO101"],
        )
        assert other_course.name == "Demo Design"
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_updated")
        ).one()
        assert event.target_id == own_course.id


def test_archive_requires_post_and_csrf_and_preserves_read_only_course(academic_data):
    app, _, _, courses, _, _ = academic_data
    course_id = courses["DEMO101"]
    client = department_client(academic_data)
    path = f"/department/courses/{course_id}/edit"

    form = client.get(path + "?action=archive")
    assert form.status_code == 200
    assert b"Archive course" in form.data
    assert client.post(path, data={"action": "archive"}).status_code == 400
    token = csrf(form)
    assert (
        client.post(path, data={"csrf_token": token, "action": "archive"}).status_code
        == 303
    )
    assert (
        client.post(
            path, data={"csrf_token": token, "code": "NEW", "name": "Name"}
        ).status_code
        == 409
    )
    assert (
        client.post(path, data={"csrf_token": token, "action": "archive"}).status_code
        == 409
    )
    page = client.get(f"/courses/{course_id}")
    assert page.status_code == 200 and b"Archived" in page.data
    with app.app_context():
        course = db.session.get(Course, course_id)
        assert (course.status, course.code) == ("archived", "DEMO101")
        assert db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_archived")
        ).one()


def test_department_pages_require_department_role(academic_data):
    app, _, _, courses, _, _ = academic_data
    index = "/department/courses"
    assert app.test_client().get(index).location == "/login"
    administrator = department_client(academic_data)
    listing = administrator.get(index)
    assert listing.status_code == 200 and listing.headers["Cache-Control"] == "no-store"
    assert b"Demo Computing" in listing.data and b"Demo Design" not in listing.data
    assert b"Department courses" in administrator.get("/dashboard").data
    for account in ("stu-a", "ins-a", "sys", "sec"):
        client = department_client(academic_data, account)
        assert client.get(index).status_code == 403
        assert client.get(index + "/new").status_code == 403
        assert client.get(f"{index}/{courses['DEMO101']}/edit").status_code == 404
        assert b"Department courses" not in client.get("/dashboard").data
