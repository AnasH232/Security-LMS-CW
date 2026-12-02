import pytest

from app import create_app, db


@pytest.fixture
def app(tmp_path):
    application = create_app("testing")
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(mode=0o700)
    application.config["UPLOAD_DIR"] = upload_dir
    yield application

    with application.app_context():
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def schema_app(app, monkeypatch):
    from secrets import token_hex

    from sqlalchemy import text
    from sqlalchemy.schema import CreateSchema, DropSchema

    schema = f"test_{token_hex(8)}"
    with app.app_context(), db.engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")) == "securelms_test"
        test_url = db.engine.url.update_query_dict(
            {"options": f"-csearch_path={schema}"}
        )
        connection.execute(CreateSchema(schema))

    try:
        monkeypatch.setenv(
            "SECURELMS_TEST_DATABASE_URL",
            test_url.render_as_string(hide_password=False),
        )
        isolated_app = create_app("testing")
        isolated_app.config["UPLOAD_DIR"] = app.config["UPLOAD_DIR"]
        try:
            yield isolated_app
        finally:
            with isolated_app.app_context():
                db.engine.dispose()
    finally:
        with app.app_context(), db.engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))


@pytest.fixture
def migrated_app(schema_app):
    result = schema_app.test_cli_runner().invoke(args=["db", "upgrade"])
    assert result.exit_code == 0, result.output
    return schema_app


@pytest.fixture
def auth_account(migrated_app):
    from secrets import token_urlsafe

    from app.models import UserRole
    from app.seed import create_user, seed_roles

    password = token_urlsafe(20)
    with migrated_app.app_context(), db.session.begin():
        roles = seed_roles()
        user = create_user("S-001", "Example Student", "student@example.test", password)
        db.session.add(UserRole(user_id=user.id, role_id=roles["STU"].id))
        return migrated_app, user.id, user.email, password


@pytest.fixture
def academic_data(migrated_app):
    from datetime import UTC, datetime
    from decimal import Decimal
    from secrets import token_urlsafe

    from sqlalchemy import select

    from app.models import (
        Assignment,
        Course,
        CourseMaterial,
        Enrolment,
        Grade,
        Submission,
        User,
    )
    from app.seed import seed_demo

    password = token_urlsafe(20)
    with migrated_app.app_context(), db.session.begin():
        seed_demo(password)
        users = {
            user.university_id.removeprefix("DEMO-"): user.id
            for user in db.session.scalars(select(User))
        }
        courses = dict(db.session.execute(select(Course.code, Course.id)).all())
        db.session.add(
            Enrolment(
                course_id=courses["DEMO101"], student_id=users["STU-B"], status="active"
            )
        )
        assignments = {}
        for code, name, instructor in (
            ("DEMO101", "Computing", "INS-A"),
            ("DEMO201", "Design", "INS-B"),
        ):
            assignment = Assignment(
                course_id=courses[code],
                created_by=users[instructor],
                title=f"{name} exercise",
                description=f"{name} practice instructions",
                due_at=datetime(2030, 1, 1, tzinfo=UTC),
                max_grade=Decimal(100),
            )
            db.session.add(assignment)
            db.session.add(
                CourseMaterial(
                    course_id=courses[code],
                    uploaded_by=users[instructor],
                    title=f"{name} reading",
                    original_filename="private-example.pdf",
                    storage_key=f"test-material-{code}",
                    file_size=100,
                    mime_type="application/pdf",
                )
            )
            db.session.flush()
            assignments[code] = assignment.id

        submissions = {}
        for course_code, student, instructor in (
            ("DEMO101", "STU-A", "INS-A"),
            ("DEMO101", "STU-B", "INS-A"),
            ("DEMO201", "STU-B", "INS-B"),
        ):
            submission = Submission(
                assignment_id=assignments[course_code],
                student_id=users[student],
                storage_key=f"test-submission-{course_code}-{student}",
                original_filename="submission.pdf",
                file_size=120,
                mime_type="application/pdf",
                status="submitted",
            )
            db.session.add(submission)
            db.session.flush()
            submissions[course_code, student] = submission.id
            db.session.add(
                Grade(
                    submission_id=submission.id,
                    graded_by=users[instructor],
                    grade_value=Decimal("75.50"),
                    feedback="Private example feedback",
                )
            )
    return migrated_app, password, users, courses, assignments, submissions
