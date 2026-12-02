from flask import Blueprint, abort, render_template
from sqlalchemy import select

from .audit import record_event
from .models import Assignment, Course, CourseMaterial, db
from .permissions import (
    can_list_courses,
    can_view_course,
    current_user,
    login_required,
    visible_courses,
)

courses = Blueprint("courses", __name__)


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
        materials = db.session.scalars(
            select(CourseMaterial.title)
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
    )


@courses.get("/assignments/<assignment_id>")
@login_required
def assignment_detail(assignment_id):
    assignment_id = record_id(assignment_id)
    if assignment_id is None:
        deny_access("assignment")

    course_ids = visible_courses(current_user(), "assignment.read").with_only_columns(
        Course.id
    )
    assignment = db.session.scalar(
        select(Assignment).where(
            Assignment.id == assignment_id, Assignment.course_id.in_(course_ids)
        )
    )
    if assignment is None:
        deny_access("assignment", assignment_id)

    return render_template("assignment_detail.html", assignment=assignment)
