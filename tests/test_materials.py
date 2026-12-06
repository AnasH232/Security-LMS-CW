from io import BytesIO

from auth_helpers import csrf
from sqlalchemy import select
from test_instructor import teaching_client

from app import db
from app.config import MAX_PDF_BYTES
from app.demo_pdf import example_pdf
from app.models import AuditLog, CourseMaterial


def material_form(token, payload, filename="lesson.pdf", media_type="application/pdf"):
    return {
        "csrf_token": token,
        "title": "Lecture notes",
        "document": (BytesIO(payload), filename, media_type),
    }


def test_material_is_private_attachment_for_authorized_course_members(academic_data):
    app, _, _, courses, _, _ = academic_data
    tech, arts = courses["DEMO101"], courses["DEMO201"]
    teacher = teaching_client(academic_data, "ins-a")
    student = teaching_client(academic_data, "stu-a")
    assigned_admin = teaching_client(academic_data, "dad-a")
    other_instructor = teaching_client(academic_data, "ins-b")
    path = f"/instructor/courses/{tech}/materials/new"
    token = csrf(teacher.get(path))
    file = example_pdf()
    assert (
        teacher.post(
            path, data=material_form(token, file, "../../lesson.PDF")
        ).status_code
        == 303
    )

    with app.app_context():
        row = db.session.scalars(
            select(CourseMaterial).where(CourseMaterial.title == "Lecture notes")
        ).one()
        material_id, key = row.id, row.storage_key
        assert row.original_filename == "lesson.pdf"
        assert row.file_size == len(file)
        stored = app.config["UPLOAD_DIR"] / key
        assert len(key) == 64 and stored.read_bytes() == file
        assert stored.stat().st_mode & 0o777 == 0o600
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "material_uploaded")
        ).one()
        assert event.target_id == material_id and event.details == {"course_id": tech}

    url = f"/courses/{tech}/materials/{material_id}/download"
    for client in (teacher, student, assigned_admin):
        response = client.get(url)
        assert response.status_code == 200 and response.data == file
        assert response.mimetype == "application/pdf"
        assert (
            response.headers["Content-Disposition"] == "attachment; filename=lesson.pdf"
        )
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert (
            "private" in response.headers["Cache-Control"]
            and "no-store" in response.headers["Cache-Control"]
        )

    assert url.encode() in student.get(f"/courses/{tech}").data
    assert app.test_client().get(url).location == "/login"
    assert other_instructor.get(url).status_code == 404
    assert (
        teacher.get(f"/courses/{arts}/materials/{material_id}/download").status_code
        == 404
    )
    assert student.get(f"/static/{key}").status_code == 404
    assert student.get(f"/materials/{key}").status_code == 404


def test_pdf_validation_and_request_limits_leave_no_partial_files(academic_data):
    app, _, _, courses, _, _ = academic_data
    instructor = teaching_client(academic_data, "ins-a")
    path = f"/instructor/courses/{courses['DEMO101']}/materials/new"
    token = csrf(instructor.get(path))
    pdf = example_pdf()

    for content, name, kind in (
        (pdf, "lecture.txt", "application/pdf"),
        (pdf, "lecture.pdf", "text/plain"),
        (b"Plain text", "lecture.pdf", "application/pdf"),
        (pdf + b" " * (MAX_PDF_BYTES + 1 - len(pdf)), "large.pdf", "application/pdf"),
    ):
        assert (
            instructor.post(
                path, data=material_form(token, content, name, kind)
            ).status_code
            == 400
        )
    assert (
        instructor.post(
            path, data=material_form(token, b"x" * (MAX_PDF_BYTES + 65536))
        ).status_code
        == 413
    )
    assert list(app.config["UPLOAD_DIR"].iterdir()) == []

    limit = pdf + b" " * (MAX_PDF_BYTES - len(pdf))
    assert instructor.post(path, data=material_form(token, limit)).status_code == 303
    assert len(list(app.config["UPLOAD_DIR"].iterdir())) == 1
