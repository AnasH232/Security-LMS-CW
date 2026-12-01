from datetime import UTC, datetime
from decimal import Decimal

import pytest
from flask_session.defaults import Defaults
from flask_session.sqlalchemy.sqlalchemy import create_session_model
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import (
    Assignment,
    Course,
    CourseStaff,
    Department,
    Enrolment,
    Grade,
    Role,
    Submission,
    User,
    UserRole,
)


def test_migration_upgrade_downgrade_upgrade(schema_app):
    runner = schema_app.test_cli_runner()

    with schema_app.app_context():
        assert inspect(db.engine).get_table_names() == []

    for args in (["upgrade"], ["check"], ["downgrade", "base"], ["upgrade"], ["check"]):
        result = runner.invoke(args=["db", *args])
        assert result.exit_code == 0, result.output
        with schema_app.app_context():
            tables = set(inspect(db.engine).get_table_names()) - {"alembic_version"}
        if args[0] == "downgrade":
            assert tables == set()
        else:
            assert tables == set(db.metadata.tables) | {"sessions"}
            assert len(tables) == 16


def test_session_table_matches_pinned_library_model(migrated_app):
    library_model = create_session_model(
        SQLAlchemy(), Defaults.SESSION_SQLALCHEMY_TABLE
    )
    with migrated_app.app_context():
        database = inspect(db.engine)
        columns = database.get_columns("sessions")
        assert database.get_pk_constraint("sessions")["constrained_columns"] == ["id"]
        assert database.get_unique_constraints("sessions")[0]["column_names"] == [
            "session_id"
        ]

        for actual, expected in zip(
            columns, library_model.__table__.columns, strict=True
        ):
            assert actual["name"] == expected.name
            assert actual["nullable"] == expected.nullable
            dialect = db.engine.dialect
            assert actual["type"].compile(dialect) == expected.type.compile(dialect)


def insert(connection, model, **values):
    return connection.scalar(
        model.__table__.insert()
        .values(**values)
        .returning(*model.__table__.primary_key)
    )


@pytest.fixture
def academic_records(migrated_app):
    with migrated_app.app_context(), db.engine.begin() as connection:
        records = {}
        records["user"] = {
            "university_id": "TEST-1",
            "full_name": "Test User",
            "email": "user@example.test",
            "password_hash": "schema-test-placeholder",
        }
        user_id = insert(connection, User, **records["user"])
        department_id = insert(
            connection, Department, code="TEST", name="Test", faculty_name="Test"
        )
        records["department_id"] = department_id
        records["course"] = {
            "code": "TEST101",
            "name": "Test Course",
            "department_id": department_id,
        }
        course_id = insert(connection, Course, **records["course"])
        records["staff"] = {"course_id": course_id, "user_id": user_id}
        connection.execute(CourseStaff.__table__.insert().values(**records["staff"]))
        records["enrolment"] = {
            "course_id": course_id,
            "student_id": user_id,
            "status": "active",
        }
        insert(connection, Enrolment, **records["enrolment"])
        records["assignment"] = {
            "course_id": course_id,
            "created_by": user_id,
            "title": "Test Assignment",
            "description": "Schema test",
            "due_at": datetime(2030, 1, 1, tzinfo=UTC),
            "max_grade": Decimal("50.25"),
        }
        assignment_id = insert(connection, Assignment, **records["assignment"])
        records["submission"] = {
            "assignment_id": assignment_id,
            "student_id": user_id,
            "storage_key": "test-first-file",
            "original_filename": "example.pdf",
            "file_size": 100,
            "mime_type": "application/pdf",
            "status": "submitted",
        }
        submission_id = insert(connection, Submission, **records["submission"])
        records["grade"] = {
            "submission_id": submission_id,
            "graded_by": user_id,
            "grade_value": Decimal("42.50"),
        }
        insert(connection, Grade, **records["grade"])
        yield connection, records


@pytest.mark.parametrize(
    ("model", "record", "changes", "constraint"),
    [
        (User, "user", {"university_id": "TEST-2"}, "users_email_key"),
        (User, "user", {"email": "different@example.test"}, "users_university_id_key"),
        (
            User,
            "user",
            {"university_id": "TEST-2", "email": "USER@example.test"},
            "ck_users_email",
        ),
        (Course, "course", {}, "courses_code_key"),
        (CourseStaff, "staff", {}, "course_staff_pkey"),
        (Enrolment, "enrolment", {}, "uq_enrolments_course_student"),
        (
            Submission,
            "submission",
            {"storage_key": "test-second-file"},
            "uq_submissions_assignment_student",
        ),
        (Grade, "grade", {}, "grades_submission_id_key"),
        (
            Course,
            "course",
            {"code": "TEST102", "department_id": -1},
            "courses_department_id_fkey",
        ),
        (
            Submission,
            "submission",
            {"assignment_id": -1, "storage_key": "test-second-file"},
            "submissions_assignment_id_fkey",
        ),
        (Grade, "grade", {"submission_id": -1}, "grades_submission_id_fkey"),
        (Grade, "grade", {"grade_value": Decimal(-1)}, "ck_grades_grade_value"),
        (Grade, "grade", {"grade_value": Decimal("NaN")}, "ck_grades_grade_value"),
        (
            Assignment,
            "assignment",
            {"max_grade": Decimal(0)},
            "ck_assignments_max_grade",
        ),
        (Submission, "submission", {"file_size": 0}, "ck_submissions_file_size"),
    ],
)
def test_database_rejects_invalid_rows(
    academic_records, model, record, changes, constraint
):
    connection, records = academic_records
    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        insert(connection, model, **(records[record] | changes))
    assert error.value.orig.diag.constraint_name == constraint


def test_valid_rows_have_exact_decimal_and_timezone_aware_timestamp(academic_records):
    connection, _ = academic_records
    grade_value, graded_at = connection.execute(
        text("SELECT grade_value, graded_at FROM grades")
    ).one()
    assert grade_value == Decimal("42.50")
    assert graded_at.tzinfo is not None


def test_department_scope_and_duplicate_global_role(academic_records):
    connection, records = academic_records
    user_id = records["staff"]["user_id"]
    student_id = insert(connection, Role, code="STU", name="Student")
    department_admin_id = insert(
        connection, Role, code="DAD", name="Department Administrator"
    )
    other_department_id = insert(
        connection, Department, code="OTHER", name="Other", faculty_name="Other"
    )
    scope = {"user_id": user_id, "role_id": department_admin_id}
    insert(connection, UserRole, **scope, department_id=records["department_id"])
    insert(connection, UserRole, **scope, department_id=other_department_id)
    global_role_id = insert(connection, UserRole, user_id=user_id, role_id=student_id)

    for values, constraint in (
        (scope, "ck_user_roles_department_scope"),
        (
            {
                "user_id": user_id,
                "role_id": student_id,
                "department_id": other_department_id,
            },
            "ck_user_roles_department_scope",
        ),
        ({"user_id": user_id, "role_id": student_id}, "uq_user_roles_scope"),
    ):
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            insert(connection, UserRole, **values)
        assert error.value.orig.diag.constraint_name == constraint

    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        connection.execute(
            UserRole.__table__.update()
            .where(UserRole.id == global_role_id)
            .values(role_id=department_admin_id)
        )
    assert error.value.orig.diag.constraint_name == "ck_user_roles_department_scope"

    with pytest.raises(IntegrityError) as error, connection.begin_nested():
        connection.execute(
            Role.__table__.update().where(Role.id == student_id).values(code="SYS")
        )
    assert error.value.orig.diag.constraint_name == "ck_roles_code_fixed"
