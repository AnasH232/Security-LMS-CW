from datetime import UTC, datetime
from decimal import Decimal

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .audit import record_event
from .files import InvalidPDF, save_upload
from .forms import AssignmentForm, GradeForm, MaterialForm
from .models import Assignment, Course, CourseMaterial, Grade, Submission, User, db
from .permissions import (
    can_grade_submission,
    can_teach_course,
    current_user,
    deny_access,
    has_permission,
    instructor_courses,
    is_assigned_instructor,
    login_required,
    record_id,
)

instructor = Blueprint("instructor", __name__, url_prefix="/instructor")


def teaching_course(raw_id, permission, *, target_type="course", target_id=None):
    user = current_user()
    course_id = record_id(str(raw_id))
    if target_type == "course":
        target_id = course_id
    if course_id is None or not has_permission(user, permission, role_code="INS"):
        deny_access(target_type, target_id)

    query = select(Course).where(
        Course.id == course_id, Course.id.in_(instructor_courses(user))
    )
    if request.method == "POST":
        query = query.with_for_update()
    course = db.session.scalar(query)
    if course is None or not can_teach_course(user, course_id, permission):
        deny_access(target_type, target_id)
    if request.method == "POST" and course.status != "active":
        abort(409, "Archived courses are read-only.")
    return course


def teaching_assignment(raw_id, permission):
    assignment_id = record_id(raw_id)
    course_id = (
        db.session.scalar(
            select(Assignment.course_id).where(Assignment.id == assignment_id)
        )
        if assignment_id
        else None
    )
    if course_id is None:
        deny_access("assignment", assignment_id)
    course = teaching_course(
        course_id, permission, target_type="assignment", target_id=assignment_id
    )
    return db.session.get(Assignment, assignment_id), course


@instructor.get("/courses/<course_id>")
@login_required
def course_page(course_id):
    course = teaching_course(course_id, "course.read")
    user = current_user()
    assignments = []
    if can_teach_course(user, course.id, "assignment.read"):
        assignments = db.session.scalars(
            select(Assignment)
            .where(Assignment.course_id == course.id)
            .order_by(Assignment.due_at, Assignment.id)
        ).all()
    return render_template(
        "instructor_course.html",
        course=course,
        assignments=assignments,
        can_upload=course.status == "active"
        and can_teach_course(user, course.id, "material.write"),
        can_edit=course.status == "active"
        and can_teach_course(user, course.id, "assignment.write"),
        can_review=can_teach_course(user, course.id, "submission.read"),
    )


def assignment_form(course, assignment=None):
    form = AssignmentForm(obj=assignment)
    previous_due = assignment.due_at.astimezone(UTC) if assignment else None
    if request.method == "GET" and previous_due is not None:
        form.due_at.data = previous_due.replace(tzinfo=None)
    error = None
    status = 200
    if form.validate_on_submit():
        due_at = form.due_at.data.replace(tzinfo=UTC)
        if previous_due is not None and due_at == previous_due.replace(
            second=0, microsecond=0
        ):
            due_at = previous_due
        if due_at != previous_due and due_at <= datetime.now(UTC):
            error, status = "Choose a future deadline in UTC.", 400
        elif (
            assignment is not None
            and form.max_grade.data != assignment.max_grade
            and db.session.scalar(
                select(Grade.id)
                .join(Submission)
                .where(Submission.assignment_id == assignment.id)
                .limit(1)
            )
            is not None
        ):
            error, status = "Maximum marks cannot change after grading.", 409
        else:
            event = "assignment_created" if assignment is None else "assignment_updated"
            if assignment is None:
                assignment = Assignment(
                    course_id=course.id, created_by=current_user().id
                )
                db.session.add(assignment)
            assignment.title = form.title.data
            assignment.description = form.description.data
            assignment.due_at = due_at
            assignment.max_grade = form.max_grade.data
            db.session.flush()
            record_event(
                event,
                "success",
                actor_id=current_user().id,
                target_type="assignment",
                target_id=assignment.id,
                details={"course_id": course.id},
            )
            db.session.commit()
            return redirect(
                url_for("instructor.course_page", course_id=course.id), code=303
            )
    elif form.errors:
        status = 400
    return render_template(
        "instructor_assignment_form.html",
        course=course,
        assignment=assignment,
        form=form,
        error=error,
    ), status


@instructor.route("/courses/<course_id>/assignments/new", methods=["GET", "POST"])
@login_required
def add_assignment(course_id):
    return assignment_form(teaching_course(course_id, "assignment.write"))


@instructor.route("/assignments/<assignment_id>/edit", methods=["GET", "POST"])
@login_required
def edit_assignment(assignment_id):
    assignment, course = teaching_assignment(assignment_id, "assignment.write")
    return assignment_form(course, assignment)


@instructor.route("/courses/<course_id>/materials/new", methods=["GET", "POST"])
@login_required
def add_material(course_id):
    course = teaching_course(course_id, "material.write")
    form = MaterialForm()
    error = None
    status = 200
    if form.validate_on_submit():
        material = CourseMaterial(
            course_id=course.id, uploaded_by=current_user().id, title=form.title.data
        )
        try:
            save_upload(
                material,
                form.document.data,
                event="material_uploaded",
                target_type="course_material",
                details={"course_id": course.id},
            )
        except InvalidPDF as exc:
            error, status = str(exc), 400
        else:
            return redirect(
                url_for("instructor.course_page", course_id=course.id), code=303
            )
    elif form.errors:
        status = 400
    return render_template(
        "upload_pdf.html",
        heading="Add course material",
        name=course.name,
        form=form if course.status == "active" else None,
        action_label="Upload material",
        error=error
        or ("This course is archived." if course.status == "archived" else None),
        back_url=url_for("instructor.course_page", course_id=course.id),
    ), status


@instructor.get("/assignments/<assignment_id>/submissions")
@login_required
def list_submissions(assignment_id):
    assignment, course = teaching_assignment(assignment_id, "submission.read")
    user = current_user()
    show_grades = can_teach_course(user, course.id, "grade.read")
    query = select(Submission, User.full_name, User.university_id).join(
        User, User.id == Submission.student_id
    )
    if show_grades:
        query = query.add_columns(Grade.grade_value).outerjoin(
            Grade, Grade.submission_id == Submission.id
        )
    submissions = db.session.execute(
        query.where(Submission.assignment_id == assignment.id).order_by(
            User.full_name, Submission.id
        )
    ).all()
    return render_template(
        "instructor_submissions.html",
        course=course,
        assignment=assignment,
        submissions=submissions,
        show_grades=show_grades,
        can_grade=course.status == "active"
        and has_permission(user, "grade.write", role_code="INS")
        and is_assigned_instructor(user, course.id, can_grade=True),
    )


@instructor.route("/submissions/<submission_id>/grade", methods=["GET", "POST"])
@login_required
def grade_submission(submission_id):
    submission_id = record_id(submission_id)
    assignment_id = (
        db.session.scalar(
            select(Submission.assignment_id).where(Submission.id == submission_id)
        )
        if submission_id
        else None
    )
    if assignment_id is None:
        deny_access("submission", submission_id)
    assignment, _ = teaching_assignment(str(assignment_id), "grade.write")
    submission = db.session.get(Submission, submission_id)
    if not can_grade_submission(current_user(), submission):
        deny_access("submission", submission_id)

    grade = db.session.scalar(select(Grade).where(Grade.submission_id == submission.id))
    form = GradeForm(obj=grade)
    status = 200
    if form.validate_on_submit():
        value = form.grade_value.data
        if (
            value is None
            or not value.is_finite()
            or not 0 <= value <= assignment.max_grade
            or value != value.quantize(Decimal("0.01"))
        ):
            form.grade_value.errors.append(
                f"Enter marks from 0 to {assignment.max_grade} with up to two decimal places."
            )
        else:
            value = abs(value) if value == 0 else value
            previous = str(grade.grade_value) if grade is not None else None
            if grade is None:
                grade = Grade(submission_id=submission.id)
                db.session.add(grade)
            grade.grade_value = value
            grade.feedback = form.feedback.data
            grade.graded_by = current_user().id
            try:
                db.session.flush()
                record_event(
                    "grade_updated" if previous is not None else "grade_created",
                    "success",
                    actor_id=current_user().id,
                    target_type="grade",
                    target_id=grade.id,
                    details={
                        "previous_grade": previous,
                        "new_grade": str(value.quantize(Decimal("0.01"))),
                    },
                )
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.warning(
                    "Could not save a grade and its audit record."
                )
                abort(503, "The grade could not be saved.")
            return redirect(
                url_for("instructor.list_submissions", assignment_id=assignment.id),
                code=303,
            )
    if form.errors:
        status = 400
    return render_template(
        "instructor_grade.html", assignment=assignment, form=form
    ), status
