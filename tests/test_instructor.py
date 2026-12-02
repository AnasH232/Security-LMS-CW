from datetime import UTC, datetime
from decimal import Decimal

from auth_helpers import csrf, sign_in
from sqlalchemy import select

from app import db
from app.models import Assignment, AuditLog, Course


def teaching_client(data, account):
    app, password, *_ = data
    client = app.test_client()
    assert (
        sign_in(client, f"{account}@securelms.example.test", password).status_code
        == 303
    )
    return client


def assignment_fields(token, **changes):
    return {
        "csrf_token": token,
        "title": "Lab exercise",
        "description": "Write a short report.",
        "due_at": "2030-05-10T14:20",
        "max_grade": "90.50",
        **changes,
    }


def test_instructor_creates_assignment_for_assigned_course(academic_data):
    app, _, users, courses, _, _ = academic_data
    course = courses["DEMO101"]
    instructor = teaching_client(academic_data, "ins-a")
    student = teaching_client(academic_data, "stu-a")
    target = f"/instructor/courses/{course}/assignments/new"

    assert b"Teaching page" in instructor.get(f"/courses/{course}").data
    assert b"Teaching page" not in student.get(f"/courses/{course}").data
    form = instructor.get(target)
    assert form.status_code == 200 and b"Due date and time (UTC)" in form.data
    assert instructor.post(target, data={"title": "No token"}).status_code == 400
    result = instructor.post(
        target, data=assignment_fields(csrf(form), title=" Lab exercise ")
    )
    assert result.status_code == 303

    with app.app_context():
        assignment = db.session.scalars(
            select(Assignment).where(Assignment.title == "Lab exercise")
        ).one()
        assert (
            assignment.course_id == course and assignment.created_by == users["INS-A"]
        )
        assert assignment.due_at == datetime(2030, 5, 10, 14, 20, tzinfo=UTC)
        assert assignment.max_grade == Decimal("90.50")
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "assignment_created")
        ).one()
        assert event.target_id == assignment.id and event.details == {
            "course_id": course
        }


def test_assignment_validation_scope_and_graded_maximum(academic_data):
    app, _, _, courses, assignments, _ = academic_data
    instructor = teaching_client(academic_data, "ins-a")
    administrator = teaching_client(academic_data, "dad-a")
    own = f"/instructor/assignments/{assignments['DEMO101']}/edit"
    other = f"/instructor/assignments/{assignments['DEMO201']}/edit"
    token = csrf(instructor.get(own))
    assert instructor.get(other).status_code == 404
    assert instructor.post(other, data=assignment_fields(token)).status_code == 404
    assert administrator.get(own).status_code == 404

    for changes in (
        {"title": " "},
        {"description": " "},
        {"due_at": "2020-01-01T00:00"},
        {"due_at": "not-a-date"},
        {"max_grade": "NaN"},
        {"max_grade": "0"},
        {"max_grade": "10.001"},
        {"max_grade": "1000000"},
    ):
        bad = instructor.post(own, data=assignment_fields(token, **changes))
        assert bad.status_code == 400

    assert instructor.post(own, data=assignment_fields(token)).status_code == 409
    assert (
        instructor.post(own, data=assignment_fields(token, max_grade="100")).status_code
        == 303
    )

    with app.app_context():
        course = db.session.get(Course, courses["DEMO101"])
        course.status = "archived"
        db.session.commit()
    assert (
        instructor.post(own, data=assignment_fields(token, max_grade="100")).status_code
        == 409
    )
    assert (
        instructor.post(
            f"/instructor/courses/{courses['DEMO101']}/assignments/new",
            data=assignment_fields(token),
        ).status_code
        == 409
    )
