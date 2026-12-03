from auth_helpers import csrf, sign_in
from sqlalchemy import select

from app import db
from app.models import AuditLog, Enrolment


def sign_in_as(app, key, password):
    client = app.test_client()
    response = sign_in(client, f"{key.lower()}@securelms.example.test", password)
    assert response.status_code == 303
    return client


def test_anonymous_course_and_assignment_requests_redirect_to_sign_in(academic_data):
    app, _, _, courses, assignments, _ = academic_data
    client = app.test_client()
    for path in (
        "/courses",
        f"/courses/{courses['DEMO101']}",
        f"/assignments/{assignments['DEMO101']}",
    ):
        assert client.get(path).location == "/login"


def test_student_sees_only_enrolled_courses_and_related_details(academic_data):
    app, password, _, courses, assignments, _ = academic_data
    student = sign_in_as(app, "STU-A", password)

    assert b'href="/courses"' in student.get("/dashboard").data
    listing = student.get("/courses")
    assert listing.status_code == 200
    assert listing.headers["Cache-Control"] == "no-store"
    assert b"Demo Computing" in listing.data
    assert b"Demo Design" not in listing.data

    course = student.get(f"/courses/{courses['DEMO101']}")
    assert course.status_code == 200
    assert b"Computing reading" in course.data
    assert b"Computing exercise" in course.data
    assert b"Design reading" not in course.data
    assert b"private-example.pdf" not in course.data
    assert b"Private example feedback" not in course.data

    assignment = student.get(f"/assignments/{assignments['DEMO101']}")
    assert assignment.status_code == 200
    assert b"Computing practice instructions" in assignment.data
    assert b"Maximum marks" in assignment.data
    assert student.get(f"/assignments/{assignments['DEMO201']}").status_code == 404


def test_instructor_only_sees_assigned_course_and_assignments(academic_data):
    app, password, _, courses, assignments, _ = academic_data
    instructor = sign_in_as(app, "INS-B", password)

    listing = instructor.get("/courses")
    assert b"Demo Design" in listing.data
    assert b"Demo Computing" not in listing.data
    assert instructor.get(f"/courses/{courses['DEMO101']}").status_code == 404
    assert instructor.get(f"/courses/{courses['DEMO201']}").status_code == 200
    assert instructor.get(f"/assignments/{assignments['DEMO101']}").status_code == 404
    assert instructor.get(f"/assignments/{assignments['DEMO201']}").status_code == 200


def test_department_administrator_sees_only_department_courses_and_material_titles(
    academic_data,
):
    app, password, _, courses, assignments, _ = academic_data
    administrator = sign_in_as(app, "DAD-A", password)

    listing = administrator.get("/courses")
    assert b"Demo Computing" in listing.data
    assert b"Demo Design" not in listing.data
    course = administrator.get(f"/courses/{courses['DEMO101']}")
    assert course.status_code == 200
    assert b"Computing reading" in course.data
    assert b"Computing exercise" not in course.data
    assert administrator.get(f"/courses/{courses['DEMO201']}").status_code == 404
    assert (
        administrator.get(f"/assignments/{assignments['DEMO101']}").status_code == 404
    )


def test_technical_roles_have_no_academic_access_from_their_role(academic_data):
    app, password, _, courses, assignments, _ = academic_data
    for account in ("SYS", "SEC"):
        client = sign_in_as(app, account, password)
        assert b'href="/courses"' not in client.get("/dashboard").data
        assert client.get("/courses").status_code == 403
        assert client.get(f"/courses/{courses['DEMO101']}").status_code == 404
        assert client.get(f"/assignments/{assignments['DEMO101']}").status_code == 404


def test_denied_and_missing_objects_are_indistinguishable_and_audited(academic_data):
    app, password, users, courses, assignments, _ = academic_data
    client = sign_in_as(app, "STU-A", password)
    wrong_course = courses["DEMO201"]
    wrong_assignment = assignments["DEMO201"]
    for section, number in (
        ("courses", wrong_course),
        ("assignments", wrong_assignment),
    ):
        denied = client.get(f"/{section}/{number}")
        missing = client.get(f"/{section}/{number + 100}")
        assert denied.status_code == missing.status_code == 404
        denied_page = denied.data.replace(csrf(denied).encode(), b"CSRF token")
        missing_page = missing.data.replace(csrf(missing).encode(), b"CSRF token")
        assert denied_page == missing_page
        assert denied.headers["Cache-Control"] == "no-store"
        assert b"Design" not in denied.data

    assert client.get("/courses/invalid-id").status_code == 404
    assert client.get("/courses/" + "9" * 5000).status_code == 404
    with app.app_context():
        events = db.session.scalars(
            select(AuditLog)
            .where(AuditLog.event_type == "access_denied")
            .order_by(AuditLog.id)
        ).all()
        assert len(events) == 6
        assert [(record.target_type, record.target_id) for record in events] == [
            ("course", wrong_course),
            ("course", wrong_course + 100),
            ("assignment", wrong_assignment),
            ("assignment", wrong_assignment + 100),
            ("course", None),
            ("course", None),
        ]
        assert all(event.actor_user_id == users["STU-A"] for event in events)
        assert all(
            event.outcome == "denied" and event.details == {} for event in events
        )


def test_withdrawal_removes_course_and_assignment_access_from_existing_session(
    academic_data,
):
    app, password, users, courses, assignments, _ = academic_data
    student = sign_in_as(app, "STU-A", password)
    assert student.get(f"/assignments/{assignments['DEMO101']}").status_code == 200

    with app.app_context(), db.session.begin():
        enrolment = db.session.scalar(
            select(Enrolment).where(
                Enrolment.student_id == users["STU-A"],
                Enrolment.course_id == courses["DEMO101"],
            )
        )
        enrolment.status = "withdrawn"

    assert b"No courses are available to you." in student.get("/courses").data
    assert student.get(f"/courses/{courses['DEMO101']}").status_code == 404
    assert student.get(f"/assignments/{assignments['DEMO101']}").status_code == 404
