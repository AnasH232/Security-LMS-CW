from decimal import Decimal
from importlib import import_module

from auth_helpers import csrf
from sqlalchemy import select
from test_instructor import teaching_client

from app import db
from app.models import AuditLog, Course, CourseStaff, Enrolment, Grade


def test_only_owners_and_assigned_instructors_can_read_grades(academic_data):
    app, _, users, courses, assignments, submissions = academic_data
    teacher = teaching_client(academic_data, "ins-a")
    student = teaching_client(academic_data, "stu-a")
    peer = teaching_client(academic_data, "stu-b")
    own = submissions["DEMO101", "STU-A"]
    path = f"/instructor/submissions/{own}/grade"
    other = submissions["DEMO201", "STU-B"]
    table = teacher.get(f"/instructor/assignments/{assignments['DEMO101']}/submissions")
    assert table.status_code == 200 and b"75.50" in table.data
    assert teacher.get(f"/instructor/submissions/{other}/grade").status_code == 404
    assert teaching_client(academic_data, "ins-b").get(path).status_code == 404
    for account in ("sys", "sec", "dad-a"):
        client = teaching_client(academic_data, account)
        assert client.get("/my/grades").status_code == 403
        assert client.get(path).status_code == 404
    assert app.test_client().get("/my/grades").location == "/login"

    with app.app_context():
        grade = db.session.scalar(select(Grade).where(Grade.submission_id == own))
        grade.feedback = '<img src=x onerror="alert(1)">'
        db.session.commit()
    page = student.get("/my/grades")
    assert b"75.50 / 100.00" in page.data and b"&lt;img" in page.data
    assert b"<img src" not in page.data
    assert b"&lt;img" not in peer.get("/my/grades?student_id=1").data

    with app.app_context():
        enrolment = db.session.scalar(
            select(Enrolment).where(
                Enrolment.student_id == users["STU-A"],
                Enrolment.course_id == courses["DEMO101"],
            )
        )
        enrolment.status = "withdrawn"
        db.session.commit()
    assert b"No grades" in student.get("/my/grades").data


def test_grade_create_edit_validation_and_atomic_audit(academic_data, monkeypatch):
    app, _, users, courses, _, submissions = academic_data
    teacher = teaching_client(academic_data, "ins-a")
    submission = submissions["DEMO101", "STU-A"]
    url = f"/instructor/submissions/{submission}/grade"

    with app.app_context():
        grade = db.session.scalar(
            select(Grade).where(Grade.submission_id == submission)
        )
        db.session.delete(grade)
        db.session.commit()
    token = csrf(teacher.get(url))
    values = {"csrf_token": token, "feedback": "Private marking notes"}
    assert teacher.post(url, data={"grade_value": "0"}).status_code == 400
    for marks in ("-1", "100.01", "1.111", "NaN", "Infinity"):
        assert (
            teacher.post(url, data={**values, "grade_value": marks}).status_code == 400
        )
    assert teacher.post(url, data={**values, "grade_value": "0"}).status_code == 303
    assert teacher.post(url, data={**values, "grade_value": "84.5"}).status_code == 303

    module = import_module("app.instructor")
    event = module.record_event

    def reject_audit(event_type, outcome, *args, **kwargs):
        event(event_type, "invalid", *args, **kwargs)

    with monkeypatch.context() as editing:
        editing.setattr(module, "record_event", reject_audit)
        assert (
            teacher.post(url, data={**values, "grade_value": "90"}).status_code == 503
        )

    with app.app_context():
        grade = db.session.scalar(
            select(Grade).where(Grade.submission_id == submission)
        )
        assert (
            grade.grade_value == Decimal("84.50") and grade.graded_by == users["INS-A"]
        )
        rows = db.session.scalars(
            select(AuditLog)
            .where(AuditLog.target_type == "grade")
            .order_by(AuditLog.id)
        ).all()
        assert [(row.event_type, row.details) for row in rows] == [
            ("grade_created", {"previous_grade": None, "new_grade": "0.00"}),
            ("grade_updated", {"previous_grade": "0.00", "new_grade": "84.50"}),
        ]
        staff = db.session.scalar(
            select(CourseStaff).where(CourseStaff.course_id == courses["DEMO101"])
        )
        staff.can_grade = False
        db.session.commit()
    assert teacher.post(url, data={**values, "grade_value": "90"}).status_code == 404

    with app.app_context():
        course = db.session.get(Course, courses["DEMO101"])
        course.status = "archived"
        db.session.commit()
    assert teacher.post(url, data={**values, "grade_value": "90"}).status_code == 409
