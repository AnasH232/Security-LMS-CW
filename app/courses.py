from datetime import UTC, datetime

from flask import Blueprint, render_template
from sqlalchemy import select

from .models import Assignment, Course, CourseMaterial, db
from .permissions import (
    can_list_courses,
    can_teach_course,
    can_view_course,
    current_user,
    deny_access,
    has_permission,
    is_active_enrolment,
    login_required,
    record_id,
    visible_courses,
)
from .student import own_submission, submission_block_reason

courses = Blueprint("courses", __name__)


@courses.get("/courses")
@login_required
def course_list():
    user = current_user()
    if not can_list_courses(user):
        deny_access("course", status=403)
    records = db.session.scalars(visible_courses(user).order_by(Course.code)).all()
    return render_template("course_list.html", courses=records)


@courses.get("/courses/<course_id>")
@login_required
def course_detail(course_id):
    user = current_user()
    course_id = record_id(course_id)
    if course_id is None:
        deny_access("course")

    course = db.session.scalar(visible_courses(user).where(Course.id == course_id))
    if course is None:
        deny_access("course", course_id)

    materials = []
    if can_view_course(user, course, "material.read"):
        materials = db.session.execute(
            select(CourseMaterial.id, CourseMaterial.title)
            .where(CourseMaterial.course_id == course.id)
            .order_by(CourseMaterial.title)
        ).all()

    assignments = []
    if can_view_course(user, course, "assignment.read"):
        assignments = db.session.execute(
            select(Assignment.id, Assignment.title)
            .where(Assignment.course_id == course.id)
            .order_by(Assignment.due_at, Assignment.id)
        ).all()

    return render_template(
        "course_detail.html",
        course=course,
        materials=materials,
        assignments=assignments,
        can_teach=can_teach_course(user, course.id, "course.read"),
    )


@courses.get("/assignments/<assignment_id>")
@login_required
def assignment_detail(assignment_id):
    user = current_user()
    assignment_id = record_id(assignment_id)
    if assignment_id is None:
        deny_access("assignment")

    course_ids = visible_courses(user, "assignment.read").with_only_columns(Course.id)
    assignment = db.session.scalar(
        select(Assignment).where(
            Assignment.id == assignment_id, Assignment.course_id.in_(course_ids)
        )
    )
    if assignment is None:
        deny_access("assignment", assignment_id)

    submission = None
    can_submit = False
    block_reason = None
    may_create = has_permission(user, "submission.create", role_code="STU")
    may_read = has_permission(user, "submission.read", role_code="STU")
    if (may_create or may_read) and is_active_enrolment(user, assignment.course_id):
        submission = own_submission(assignment.id, user)
        if may_create:
            course = db.session.get(Course, assignment.course_id)
            block_reason = submission_block_reason(
                course, assignment, submission, datetime.now(UTC)
            )
            can_submit = block_reason is None

    return render_template(
        "assignment_detail.html",
        assignment=assignment,
        download_id=submission.id if submission is not None and may_read else None,
        replacing=submission is not None,
        can_submit=can_submit,
        block_reason=block_reason,
    )
