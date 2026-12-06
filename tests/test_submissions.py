from datetime import UTC, datetime, timedelta
from importlib import import_module
from io import BytesIO

import pytest
from auth_helpers import csrf
from sqlalchemy import select
from test_instructor import teaching_client

from app import db
from app.demo_pdf import example_pdf
from app.models import Assignment, AuditLog, Course, Enrolment, Grade, Submission


@pytest.fixture()
def upload_assignment(academic_data):
    app, _, users, courses, _, _ = academic_data
    with app.app_context():
        assignment = Assignment(
            course_id=courses["DEMO101"],
            created_by=users["INS-A"],
            title="Project report",
            description="Submit your report as a PDF.",
            due_at=datetime.now(UTC) + timedelta(days=1),
            max_grade=100,
        )
        db.session.add(assignment)
        db.session.commit()
        return assignment.id


def submission_form(token, content, filename="report.pdf", **fields):
    return {
        "csrf_token": token,
        "document": (BytesIO(content), filename, "application/pdf"),
        **fields,
    }


def test_student_replaces_own_pdf_and_assigned_instructor_downloads(
    academic_data, upload_assignment
):
    app, _, users, _, _, _ = academic_data
    student = teaching_client(academic_data, "stu-a")
    classmate = teaching_client(academic_data, "stu-b")
    teacher = teaching_client(academic_data, "ins-a")
    other_teacher = teaching_client(academic_data, "ins-b")
    administrator = teaching_client(academic_data, "dad-a")
    assignment = f"/assignments/{upload_assignment}"
    path = f"{assignment}/submit"
    roster = f"/instructor/assignments/{upload_assignment}/submissions"
    assert b"Submit a PDF" in student.get(assignment).data
    assert b"No submissions yet" in teacher.get(roster).data
    assert other_teacher.get(roster).status_code == 404

    assert student.post(path, data={}).status_code == 400
    token = csrf(student.get(path))
    first = example_pdf()
    assert (
        student.post(
            path, data=submission_form(token, first, student_id=users["STU-B"])
        ).status_code
        == 303
    )
    with app.app_context():
        row = db.session.scalars(
            select(Submission).where(Submission.assignment_id == upload_assignment)
        ).one()
        assert row.student_id == users["STU-A"]
        submission_id, old_key = row.id, row.storage_key
        old_time = row.submitted_at.isoformat()

    download = f"/submissions/{submission_id}/download"
    assert download.encode() in student.get(assignment).data
    assert download.encode() not in classmate.get(assignment).data
    assert download.encode() in teacher.get(roster).data
    for client in (classmate, other_teacher, administrator):
        assert client.get(download).status_code == 404
    assert app.test_client().get(download).location == "/login"

    storage = app.config["UPLOAD_DIR"]
    assert (storage / old_key).read_bytes() == first
    assert student.get(download).data == first

    updated = first + b"\n% Revised PDF\n"
    assert (
        student.post(
            path, data=submission_form(token, updated, "revision.pdf")
        ).status_code
        == 303
    )
    with app.app_context():
        row = db.session.scalars(
            select(Submission).where(Submission.assignment_id == upload_assignment)
        ).one()
        assert row.id == submission_id and row.storage_key != old_key
        assert row.original_filename == "revision.pdf" and row.file_size == len(updated)
        assert not (storage / old_key).exists()
        audit = db.session.scalars(
            select(AuditLog)
            .where(AuditLog.target_type == "submission", AuditLog.target_id == row.id)
            .where(AuditLog.outcome == "success")
            .order_by(AuditLog.id)
        ).all()
        assert [entry.event_type for entry in audit] == [
            "submission_created",
            "submission_replaced",
        ]
        assert audit[-1].details == {
            "assignment_id": upload_assignment,
            "previous_size": len(first),
            "previous_submitted_at": old_time,
        }

    response = teacher.get(download)
    assert response.status_code == 200 and response.data == updated
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert (
        response.headers["Content-Disposition"] == "attachment; filename=revision.pdf"
    )


def test_deadline_grading_archive_and_withdrawal_block_upload(
    academic_data, upload_assignment
):
    app, _, users, courses, _, _ = academic_data
    student = teaching_client(academic_data, "stu-a")
    teacher = teaching_client(academic_data, "ins-a")
    assignment = f"/assignments/{upload_assignment}"
    path = f"{assignment}/submit"
    token = csrf(student.get(path))
    pdf = example_pdf()
    assert (
        teacher.post(
            path, data=submission_form(csrf(teacher.get("/dashboard")), pdf)
        ).status_code
        == 404
    )
    assert student.post(path, data=submission_form(token, pdf)).status_code == 303

    with app.app_context():
        row = db.session.scalars(
            select(Submission).where(Submission.assignment_id == upload_assignment)
        ).one()
        grade = Grade(submission_id=row.id, graded_by=users["INS-A"], grade_value=10)
        db.session.add(grade)
        db.session.commit()
        original_key = row.storage_key
        submission_id = row.id
    response = student.post(path, data=submission_form(token, pdf))
    assert response.status_code == 409 and b"already been graded" in response.data

    with app.app_context():
        record = db.session.get(Assignment, upload_assignment)
        record.due_at = datetime.now(UTC)
        db.session.commit()
    response = student.post(path, data=submission_form(token, pdf))
    assert response.status_code == 409 and b"deadline has passed" in response.data
    assert b"Replace PDF" not in student.get(assignment).data

    with app.app_context():
        course = db.session.get(Course, courses["DEMO101"])
        course.status = "archived"
        db.session.commit()
    response = student.post(path, data=submission_form(token, pdf))
    assert response.status_code == 409 and b"course is archived" in response.data
    assert student.get(f"/submissions/{submission_id}/download").status_code == 200

    with app.app_context():
        enrolment = db.session.scalars(
            select(Enrolment).where(
                Enrolment.course_id == courses["DEMO101"],
                Enrolment.student_id == users["STU-A"],
            )
        ).one()
        enrolment.status = "withdrawn"
        db.session.commit()
        assert db.session.get(Submission, submission_id).storage_key == original_key
    assert student.post(path, data=submission_form(token, pdf)).status_code == 404
    assert student.get(f"/submissions/{submission_id}/download").status_code == 404
    assert list(app.config["UPLOAD_DIR"].iterdir()) == [
        app.config["UPLOAD_DIR"] / original_key
    ]


def test_failed_audit_write_preserves_previous_submission(
    academic_data, upload_assignment, monkeypatch
):
    app, _, _, _, _, _ = academic_data
    student = teaching_client(academic_data, "stu-a")
    path = f"/assignments/{upload_assignment}/submit"
    token = csrf(student.get(path))
    first = example_pdf()
    assert student.post(path, data=submission_form(token, first)).status_code == 303
    with app.app_context():
        row = db.session.scalars(
            select(Submission).where(Submission.assignment_id == upload_assignment)
        ).one()
        submission_id, key, submitted_at = row.id, row.storage_key, row.submitted_at

    files_module = import_module("app.files")
    real_record_event = files_module.record_event

    def rejected_event(event_type, outcome, *args, **kwargs):
        real_record_event(event_type, "invalid", *args, **kwargs)

    monkeypatch.setattr(files_module, "record_event", rejected_event)
    assert (
        student.post(
            path, data=submission_form(token, first + b"\n% Replacement\n")
        ).status_code
        == 503
    )
    with app.app_context():
        row = db.session.get(Submission, submission_id)
        assert row.storage_key == key and row.submitted_at == submitted_at
        assert (
            db.session.scalar(
                select(AuditLog.id).where(AuditLog.event_type == "submission_replaced")
            )
            is None
        )
    storage = app.config["UPLOAD_DIR"]
    assert list(storage.iterdir()) == [storage / key]
    assert student.get(f"/submissions/{submission_id}/download").data == first
