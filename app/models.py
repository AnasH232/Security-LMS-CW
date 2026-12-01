from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import JSONB

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.CheckConstraint("status IN ('active', 'disabled')", name="ck_users_status"),
        db.CheckConstraint("session_version >= 1", name="ck_users_session_version"),
        db.CheckConstraint(
            "email <> '' AND email = lower(btrim(email))", name="ck_users_email"
        ),
        db.CheckConstraint(
            "university_id <> '' AND university_id = upper(btrim(university_id))",
            name="ck_users_university_id",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    university_id = db.Column(db.String(40), nullable=False, unique=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True)
    password_hash = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(8), nullable=False, server_default="active")
    session_version = db.Column(db.Integer, nullable=False, server_default="1")
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )


class Role(db.Model):
    __tablename__ = "roles"
    __table_args__ = (
        db.CheckConstraint(
            "code IN ('STU', 'INS', 'DAD', 'SYS', 'SEC')", name="ck_roles_code"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(8), nullable=False, unique=True)
    name = db.Column(db.String(80), nullable=False)


class Permission(db.Model):
    __tablename__ = "permissions"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(80), nullable=False, unique=True)
    description = db.Column(db.Text)


class RolePermission(db.Model):
    __tablename__ = "role_permissions"

    role_id = db.Column(
        db.ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True
    )
    permission_id = db.Column(
        db.ForeignKey("permissions.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )


class Department(db.Model):
    __tablename__ = "departments"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    name = db.Column(db.String(150), nullable=False)
    faculty_name = db.Column(db.String(150), nullable=False)


class UserRole(db.Model):
    __tablename__ = "user_roles"
    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "role_id",
            "department_id",
            name="uq_user_roles_scope",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    role_id = db.Column(
        db.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    department_id = db.Column(
        db.ForeignKey("departments.id", ondelete="RESTRICT"), index=True
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    assigned_by = db.Column(db.ForeignKey("users.id", ondelete="RESTRICT"), index=True)


class Course(db.Model):
    __tablename__ = "courses"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('active', 'archived')", name="ck_courses_status"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), nullable=False, unique=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, server_default="")
    department_id = db.Column(
        db.ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(8), nullable=False, server_default="active")
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )


class CourseStaff(db.Model):
    __tablename__ = "course_staff"

    course_id = db.Column(
        db.ForeignKey("courses.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    can_grade = db.Column(db.Boolean, nullable=False, server_default=db.false())


class Enrolment(db.Model):
    __tablename__ = "enrolments"
    __table_args__ = (
        db.UniqueConstraint(
            "course_id", "student_id", name="uq_enrolments_course_student"
        ),
        db.CheckConstraint(
            "status IN ('active', 'withdrawn')", name="ck_enrolments_status"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(
        db.ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )
    student_id = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(9), nullable=False)
    enrolled_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )


class CourseMaterial(db.Model):
    __tablename__ = "course_materials"
    __table_args__ = (
        db.CheckConstraint("file_size > 0", name="ck_course_materials_file_size"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(
        db.ForeignKey("courses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    uploaded_by = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    storage_key = db.Column(db.String(120), nullable=False, unique=True)
    file_size = db.Column(db.BigInteger, nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )


class Assignment(db.Model):
    __tablename__ = "assignments"
    __table_args__ = (
        db.CheckConstraint(
            "max_grade > 0 AND max_grade < 'Infinity'::numeric",
            name="ck_assignments_max_grade",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(
        db.ForeignKey("courses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    due_at = db.Column(db.DateTime(timezone=True), nullable=False)
    max_grade = db.Column(db.Numeric(8, 2), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )


class Submission(db.Model):
    __tablename__ = "submissions"
    __table_args__ = (
        db.UniqueConstraint(
            "assignment_id", "student_id", name="uq_submissions_assignment_student"
        ),
        db.CheckConstraint("file_size > 0", name="ck_submissions_file_size"),
        db.CheckConstraint("status = 'submitted'", name="ck_submissions_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(
        db.ForeignKey("assignments.id", ondelete="RESTRICT"), nullable=False
    )
    student_id = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    storage_key = db.Column(db.String(120), nullable=False, unique=True)
    original_filename = db.Column(db.String(255), nullable=False)
    file_size = db.Column(db.BigInteger, nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    submitted_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    status = db.Column(db.String(9), nullable=False)


class Grade(db.Model):
    __tablename__ = "grades"
    __table_args__ = (
        db.CheckConstraint(
            "grade_value >= 0 AND grade_value < 'Infinity'::numeric",
            name="ck_grades_grade_value",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(
        db.ForeignKey("submissions.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    graded_by = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    grade_value = db.Column(db.Numeric(8, 2), nullable=False)
    feedback = db.Column(db.Text, nullable=False, server_default="")
    graded_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    __table_args__ = (
        db.CheckConstraint(
            "outcome IN ('success', 'denied', 'failure')",
            name="ck_audit_logs_outcome",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    actor_user_id = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    event_type = db.Column(db.String(80), nullable=False)
    target_type = db.Column(db.String(80))
    target_id = db.Column(db.BigInteger)
    outcome = db.Column(db.String(7), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    request_id = db.Column(db.String(80), nullable=False)
    details = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"))


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        db.CheckConstraint(
            "expires_at > created_at", name="ck_password_reset_tokens_expiry"
        ),
        db.CheckConstraint(
            "used_at >= created_at AND used_at < expires_at",
            name="ck_password_reset_tokens_used",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(128), nullable=False, unique=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.func.now()
    )
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True))
