from functools import wraps

from flask import abort, g, redirect, url_for
from sqlalchemy import false, or_, select

from .audit import record_event
from .models import (
    Assignment,
    Course,
    CourseStaff,
    Enrolment,
    Permission,
    Role,
    RolePermission,
    UserRole,
    db,
)

COURSE_READ_PERMISSIONS = {"course.read", "material.read", "assignment.read"}


def current_user():
    return g.get("user")


def record_id(value):
    if len(value) > 10 or not value.isascii() or not value.isdecimal():
        return None
    number = int(value)
    return number if 1 <= number <= 2_147_483_647 else None


def deny_access(target_type, target_id=None, *, status=404):
    record_event(
        "access_denied",
        "denied",
        actor_id=current_user().id,
        target_id=target_id,
        target_type=target_type,
    )
    db.session.commit()
    abort(status)


def login_required(view):
    @wraps(view)
    def protected_view(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return protected_view


def permission_scopes(user, permission):
    if user is None or user.status != "active":
        return set()

    grants = (
        select(Role.code, UserRole.department_id)
        .select_from(UserRole)
        .join(Role)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission)
        .where(UserRole.user_id == user.id, Permission.code == permission)
    )
    return set(db.session.execute(grants))


def has_permission(user, permission, *, role_code=None, department_id=None):
    return any(
        scope == department_id and (role_code is None or code == role_code)
        for code, scope in permission_scopes(user, permission)
    )


def has_department_scope(user, department_id, permission):
    return department_id is not None and has_permission(
        user, permission, role_code="DAD", department_id=department_id
    )


def department_ids(user, permission):
    return {
        scope
        for code, scope in permission_scopes(user, permission)
        if code == "DAD" and scope is not None
    }


def instructor_courses(user, *, can_grade=False):
    courses = select(CourseStaff.course_id).where(CourseStaff.user_id == user.id)
    if can_grade:
        courses = courses.where(CourseStaff.can_grade.is_(True))
    return courses


def enrolled_courses(user):
    return select(Enrolment.course_id).where(
        Enrolment.student_id == user.id, Enrolment.status == "active"
    )


def is_assigned_instructor(user, course_id, *, can_grade=False):
    if user is None or user.status != "active":
        return False
    courses = instructor_courses(user, can_grade=can_grade)
    return (
        db.session.scalar(courses.where(CourseStaff.course_id == course_id)) is not None
    )


def is_active_enrolment(user, course_id):
    if user is None or user.status != "active":
        return False
    return (
        db.session.scalar(
            enrolled_courses(user).where(Enrolment.course_id == course_id)
        )
        is not None
    )


def can_teach_course(user, course_id, permission):
    return has_permission(user, permission, role_code="INS") and is_assigned_instructor(
        user, course_id
    )


def course_scope_filters(user, permission):
    if permission not in COURSE_READ_PERMISSIONS:
        return []

    grants = permission_scopes(user, permission)
    filters = []
    if ("STU", None) in grants:
        filters.append(Course.id.in_(enrolled_courses(user)))
    if ("INS", None) in grants:
        filters.append(Course.id.in_(instructor_courses(user)))

    departments = [
        scope for code, scope in grants if code == "DAD" and scope is not None
    ]
    if departments:
        filters.append(Course.department_id.in_(departments))
    return filters


def can_list_courses(user):
    return bool(course_scope_filters(user, "course.read"))


def visible_courses(user, permission="course.read"):
    return select(Course).where(or_(false(), *course_scope_filters(user, permission)))


def can_view_course(user, course, permission="course.read"):
    query = visible_courses(user, permission).with_only_columns(Course.id)
    return db.session.scalar(query.where(Course.id == course.id)) is not None


def owns_submission(user, submission):
    return (
        user is not None
        and user.status == "active"
        and user.id == submission.student_id
    )


def submission_course(submission):
    return db.session.scalar(
        select(Course).join(Assignment).where(Assignment.id == submission.assignment_id)
    )


def can_read_student_work(user, submission, permission):
    grants = permission_scopes(user, permission)
    if ("STU", None) not in grants and ("INS", None) not in grants:
        return False

    course = submission_course(submission)
    if course is None:
        return False

    if ("INS", None) in grants and is_assigned_instructor(user, course.id):
        return True
    return (
        ("STU", None) in grants
        and owns_submission(user, submission)
        and is_active_enrolment(user, course.id)
    )


def can_view_submission(user, submission):
    return can_read_student_work(user, submission, "submission.read")


def can_view_grade(user, submission):
    return can_read_student_work(user, submission, "grade.read")


def can_grade_submission(user, submission):
    if not has_permission(user, "grade.write", role_code="INS"):
        return False

    course = submission_course(submission)
    return (
        course is not None
        and course.status == "active"
        and is_assigned_instructor(user, course.id, can_grade=True)
    )
