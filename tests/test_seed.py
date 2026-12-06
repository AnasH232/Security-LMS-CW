import json
from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex, token_urlsafe
from threading import Barrier

from argon2 import PasswordHasher
from sqlalchemy import func, select

from app import create_app, db
from app.models import (
    Assignment,
    AuditLog,
    Course,
    CourseMaterial,
    CourseStaff,
    Department,
    Enrolment,
    Grade,
    Permission,
    Role,
    RolePermission,
    Submission,
    User,
    UserRole,
)
from app.seed import SeedError, bootstrap_admin

ADMIN_ARGS = [
    "bootstrap-admin",
    "--university-id",
    " test-admin ",
    "--full-name",
    "Test Operator",
    "--email",
    " OPERATOR@EXAMPLE.TEST ",
]


def password_input(password):
    return f"{password}\n{password}\n"


def count(model):
    return db.session.scalar(select(func.count()).select_from(model))


def test_seed_roles_is_idempotent_and_matches_permissions(migrated_app):
    runner = migrated_app.test_cli_runner()
    for _ in range(2):
        result = runner.invoke(args=["seed-roles"])
        assert result.exit_code == 0, result.output

    with migrated_app.app_context():
        names = dict(db.session.execute(select(Role.code, Role.name)).all())
        assert names == {
            "STU": "Student",
            "INS": "Instructor",
            "DAD": "Department Administrator",
            "SYS": "System Administrator",
            "SEC": "Security/Audit Officer",
        }
        permissions = {key: set() for key in names}
        grants = db.session.execute(
            select(Role.code, Permission.code)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
        )
        for role, permission in grants:
            permissions[role].add(permission)

        assert permissions == {
            "STU": {
                "course.read",
                "material.read",
                "assignment.read",
                "submission.read",
                "submission.create",
                "grade.read",
            },
            "INS": {
                "course.read",
                "course.edit",
                "material.read",
                "material.write",
                "assignment.read",
                "assignment.write",
                "submission.read",
                "grade.read",
                "grade.write",
            },
            "DAD": {
                "course.read",
                "course.create",
                "course.edit",
                "course.archive",
                "course.staff.manage",
                "enrolment.manage",
                "material.read",
                "report.department.read",
            },
            "SYS": {"user.manage", "role.manage", "health.read"},
            "SEC": {"audit.read", "health.read"},
        }
        assert count(Permission) == 19
        assert count(User) == 0


def test_bootstrap_creates_one_admin_with_a_hidden_hashed_password(migrated_app):
    runner = migrated_app.test_cli_runner()
    password = token_urlsafe(24)
    result = runner.invoke(args=ADMIN_ARGS, input=password_input(password))
    assert result.exit_code == 0, result.output
    assert password not in result.output

    with migrated_app.app_context():
        account = db.session.scalars(select(User)).one()
        role_assignment = db.session.scalars(select(UserRole)).one()
        role = db.session.get(Role, role_assignment.role_id)
        assert (account.university_id, account.email) == (
            "TEST-ADMIN",
            "operator@example.test",
        )
        assert (role_assignment.user_id, role.code, role_assignment.department_id) == (
            account.id,
            "SYS",
            None,
        )
        assert account.password_hash.startswith("$argon2id$")
        assert PasswordHasher().verify(account.password_hash, password)

        audit = db.session.scalars(select(AuditLog)).one()
        assert (audit.event_type, audit.target_id, audit.details) == (
            "system_admin_bootstrapped",
            account.id,
            {},
        )
        assert audit.actor_user_id is None
        account.status = "disabled"
        db.session.commit()

    result = runner.invoke(args=ADMIN_ARGS, input=password_input(token_urlsafe(24)))
    assert result.exit_code == 1
    assert "A System Administrator already exists" in result.output

    with migrated_app.app_context():
        assert count(User) == count(UserRole) == count(AuditLog) == 1


def test_bootstrap_rejects_short_password_and_leaves_database_empty(migrated_app):
    result = migrated_app.test_cli_runner().invoke(
        args=ADMIN_ARGS, input=password_input("x")
    )
    assert result.exit_code == 1
    assert "12 to 256 characters" in result.output
    with migrated_app.app_context():
        assert count(User) == count(Role) == 0


def test_two_bootstrap_attempts_create_only_one_admin(migrated_app):
    start = Barrier(2)

    def create_first_admin(number):
        with migrated_app.app_context():
            start.wait(timeout=10)
            try:
                with db.session.begin():
                    bootstrap_admin(
                        f"OP-{number}",
                        "Test Operator",
                        f"op-{number}@example.test",
                        token_urlsafe(24),
                    )
            except SeedError as error:
                return str(error)
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = set(executor.map(create_first_admin, (1, 2)))

    assert outcomes == {"created", "A System Administrator already exists."}
    with migrated_app.app_context():
        assert count(User) == count(UserRole) == count(AuditLog) == 1


def test_demo_seed_preserves_existing_data_when_rerun(migrated_app):
    runner = migrated_app.test_cli_runner()
    password = token_urlsafe(24)
    result = runner.invoke(args=["seed-demo"], input=password_input(password))
    assert result.exit_code == 0, result.output
    assert password not in result.output

    with migrated_app.app_context():
        original_users = dict(
            db.session.execute(select(User.id, User.password_hash)).all()
        )
        assert len(set(original_users.values())) == 8
        assert all(
            PasswordHasher().verify(value, password)
            for value in original_users.values()
        )
        enrolment = db.session.scalars(select(Enrolment).order_by(Enrolment.id)).first()
        enrolment.status = "withdrawn"
        db.session.commit()

    result = runner.invoke(args=["seed-demo"], input=password_input(token_urlsafe(24)))
    assert result.exit_code == 0, result.output

    with migrated_app.app_context():
        assert (
            count(Department)
            == count(Course)
            == count(Enrolment)
            == count(CourseStaff)
            == 2
        )
        assert count(User) == count(UserRole) == 8
        assert count(Role) == 5
        assert (
            dict(db.session.execute(select(User.id, User.password_hash)).all())
            == original_users
        )
        assert set(db.session.scalars(select(Enrolment.status))) == {
            "active",
            "withdrawn",
        }
        assert set(db.session.scalars(select(CourseStaff.can_grade))) == {False, True}
        scopes = dict(
            db.session.execute(
                select(User.university_id, Department.code)
                .join(UserRole, UserRole.user_id == User.id)
                .join(Department, Department.id == UserRole.department_id)
            ).all()
        )
        assert scopes == {"DEMO-DAD-A": "DEMO-TECH", "DEMO-DAD-B": "DEMO-ARTS"}


def test_demo_seed_rolls_back_after_identity_collision(migrated_app):
    with migrated_app.app_context():
        db.session.add(
            User(
                university_id="EXISTING-1",
                full_name="Existing Account",
                email="sys@securelms.example.test",
                password_hash="schema-test-placeholder",
            )
        )
        db.session.commit()

    result = migrated_app.test_cli_runner().invoke(
        args=["seed-demo"], input=password_input(token_urlsafe(24))
    )
    assert result.exit_code == 1
    assert "A demo user ID or email is already in use" in result.output
    with migrated_app.app_context():
        assert count(User) == 1
        assert count(Department) == count(Course) == count(Role) == count(UserRole) == 0


def test_demo_seed_is_blocked_in_production(monkeypatch):
    monkeypatch.setenv("SECURELMS_DATABASE_URL", "postgresql+psycopg:///securelms")
    monkeypatch.setenv("SECURELMS_SECRET_KEY", token_urlsafe(32))
    monkeypatch.setenv("SECURELMS_HTTPS_HOST", "securelms.example")
    result = create_app("production").test_cli_runner().invoke(args=["seed-demo"])

    assert result.exit_code == 1
    assert "only be seeded in development or testing" in result.output
    assert "Password" not in result.output


def test_assessment_seed_creates_courses_and_submissions_in_an_empty_database(
    migrated_app, tmp_path
):
    accounts = {
        "student1": "STU",
        "student2": "STU",
        "instructor1": "INS",
        "instructor2": "INS",
        "departmentadmin": "DAD",
        "auditofficer": "SEC",
        "admin": "SYS",
    }
    passwords = {f"{name}@securelms.edu.eg": token_urlsafe(24) for name in accounts}
    credentials = tmp_path / "credentials.json"
    credentials.touch(mode=0o600)
    command = ["seed-assessment-demo", "--credentials", str(credentials)]
    runner = migrated_app.test_cli_runner()

    credentials.write_text(json.dumps(dict(passwords, tunnel="guessable")))
    result = runner.invoke(args=command)
    assert result.exit_code == 1
    assert "openssl rand -hex 16" in result.output

    credentials.write_text(json.dumps(dict(passwords, tunnel=token_hex(16))))
    result = runner.invoke(args=command)
    assert result.exit_code == 0, result.output
    with migrated_app.app_context():
        roles = dict(
            db.session.execute(
                select(User.email, Role.code)
                .join(UserRole, UserRole.user_id == User.id)
                .join(Role, Role.id == UserRole.role_id)
            ).all()
        )
        assert roles == {
            f"{name}@securelms.edu.eg": role for name, role in accounts.items()
        }
        for user in db.session.scalars(select(User)):
            assert PasswordHasher().verify(user.password_hash, passwords[user.email])
        courses = db.session.scalars(select(Course).order_by(Course.code)).all()
        assert [course.name for course in courses] == [
            "course 1",
            "course 2",
            "course 3",
        ]
        staff = db.session.execute(
            select(Course.name, User.email)
            .join(CourseStaff, CourseStaff.course_id == Course.id)
            .join(User, User.id == CourseStaff.user_id)
            .order_by(Course.code)
        ).all()
        assert staff == [
            ("course 1", "instructor1@securelms.edu.eg"),
            ("course 2", "instructor1@securelms.edu.eg"),
            ("course 3", "instructor2@securelms.edu.eg"),
        ]
        for course, expected_students in zip(
            courses, ({"student1", "student2"}, {"student1"}, {"student2"}), strict=True
        ):
            emails = db.session.scalars(
                select(User.email)
                .join(Enrolment, Enrolment.student_id == User.id)
                .where(Enrolment.course_id == course.id)
            )
            assert {email.split("@", 1)[0] for email in emails} == expected_students
        assert count(Assignment) == count(CourseMaterial) == 3
        submissions = db.session.execute(
            select(Course.name, Submission.original_filename, Grade.grade_value)
            .join(Assignment, Assignment.course_id == Course.id)
            .join(Submission, Submission.assignment_id == Assignment.id)
            .outerjoin(Grade, Grade.submission_id == Submission.id)
        ).all()
        assert set(submissions) == {
            ("course 1", "assignment-1-student1.pdf", 82),
            ("course 1", "assignment-1-student2.pdf", None),
            ("course 2", "assignment-2-student1.pdf", None),
        }
        uploads = list(migrated_app.config["UPLOAD_DIR"].iterdir())
        assert len(uploads) == 6
        assert all(path.read_bytes().startswith(b"%PDF-") for path in uploads)

    result = runner.invoke(args=command)
    assert result.exit_code == 1
    assert "Existing records were kept" in result.output
    assert set(migrated_app.config["UPLOAD_DIR"].iterdir()) == set(uploads)
