from datetime import UTC, datetime

from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy import select

from .files import InvalidPDF, save_upload
from .forms import PDFForm
from .models import Assignment, Course, Grade, Submission, db
from .permissions import (
    current_user,
    deny_access,
    enrolled_courses,
    has_permission,
    is_active_enrolment,
    login_required,
    record_id,
)

student = Blueprint("student", __name__)


def own_submission(assignment_id, user):
    return db.session.scalar(
        select(Submission).where(
            Submission.assignment_id == assignment_id, Submission.student_id == user.id
        )
    )


def submission_block_reason(course, assignment, submission, now):
    if course.status != "active":
        return "This course is archived."
    if now >= assignment.due_at:
        return "The submission deadline has passed."
    if (
        submission is not None
        and db.session.scalar(
            select(Grade.id).where(Grade.submission_id == submission.id)
        )
        is not None
    ):
        return "This submission has already been graded."
    return None


@student.route("/assignments/<assignment_id>/submit", methods=["GET", "POST"])
@login_required
def submit_assignment(assignment_id):
    user = current_user()
    assignment_id = record_id(assignment_id)
    if assignment_id is None or not has_permission(
        user, "submission.create", role_code="STU"
    ):
        deny_access("assignment", assignment_id)

    course_query = (
        select(Course)
        .join(Assignment)
        .where(Assignment.id == assignment_id, Course.id.in_(enrolled_courses(user)))
    )
    if request.method == "POST":
        course_query = course_query.with_for_update(of=Course)
    course = db.session.scalar(course_query)
    if (
        course is None
        or not is_active_enrolment(user, course.id)
        or not has_permission(user, "submission.create", role_code="STU")
    ):
        deny_access("assignment", assignment_id)

    assignment = db.session.get(Assignment, assignment_id)
    submission = own_submission(assignment.id, user)
    replacing = submission is not None
    now = datetime.now(UTC)
    error = submission_block_reason(course, assignment, submission, now)
    form = None if error else PDFForm()
    status = 409 if error else 200
    if form is not None and form.validate_on_submit():
        details = {"assignment_id": assignment.id}
        if replacing:
            details["previous_size"] = submission.file_size
            details["previous_submitted_at"] = submission.submitted_at.isoformat()
        else:
            submission = Submission(
                assignment_id=assignment.id, student_id=user.id, status="submitted"
            )
        try:
            save_upload(
                submission,
                form.document.data,
                event="submission_replaced" if replacing else "submission_created",
                target_type="submission",
                details=details,
                submitted_at=now,
            )
        except InvalidPDF as exc:
            error, status = str(exc), 400
        else:
            return redirect(
                url_for("courses.assignment_detail", assignment_id=assignment.id),
                code=303,
            )
    elif form is not None and form.errors:
        status = 400
    label = "Replace PDF" if replacing else "Submit a PDF"
    return render_template(
        "upload_pdf.html",
        heading=label,
        name=assignment.title,
        form=form,
        action_label=label,
        error=error,
        back_url=url_for("courses.assignment_detail", assignment_id=assignment.id),
    ), status


@student.get("/my/grades")
@login_required
def grades():
    user = current_user()
    if not has_permission(user, "grade.read", role_code="STU"):
        deny_access("grade", status=403)
    rows = db.session.execute(
        select(
            Course.name,
            Assignment.title,
            Grade.grade_value,
            Assignment.max_grade,
            Grade.feedback,
        )
        .join(Assignment, Assignment.course_id == Course.id)
        .join(Submission, Submission.assignment_id == Assignment.id)
        .join(Grade, Grade.submission_id == Submission.id)
        .where(Submission.student_id == user.id, Course.id.in_(enrolled_courses(user)))
        .order_by(Course.name, Assignment.title, Assignment.id)
    ).all()
    return render_template("student_grades.html", rows=rows)
