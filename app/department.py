from flask import Blueprint, abort, redirect, render_template, request, url_for
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .audit import record_event
from .forms import CourseForm, CourseStaffForm, EnrolmentForm, NewCourseForm
from .models import (
    Assignment,
    Course,
    CourseStaff,
    Department,
    Enrolment,
    Role,
    Submission,
    User,
    UserRole,
    db,
)
from .permissions import (
    current_user,
    deny_access,
    department_ids,
    has_department_scope,
    login_required,
    record_id,
)

department = Blueprint("department", __name__, url_prefix="/department")
DUPLICATE_CODE = "This course code is already in use."
ARCHIVED_COURSE = "This course is archived and can no longer be changed."


def scoped_course(raw_id, permission):
    user = current_user()
    course_id = record_id(raw_id)
    departments = department_ids(user, permission)
    if course_id is None or not departments:
        deny_access("course", course_id)

    query = select(Course).where(
        Course.id == course_id, Course.department_id.in_(departments)
    )
    if request.method == "POST":
        query = query.with_for_update()
    course = db.session.scalar(query)
    if course is None or not has_department_scope(
        user, course.department_id, permission
    ):
        deny_access("course", course_id)
    return course


def code_in_use(code, course_id=None):
    query = select(Course.id).where(func.upper(Course.code) == code)
    if course_id is not None:
        query = query.where(Course.id != course_id)
    return db.session.scalar(query.limit(1)) is not None


def record_course_event(course, event_type, details=None):
    record_event(
        event_type,
        "success",
        actor_id=current_user().id,
        target_type="course",
        target_id=course.id,
        details=details,
    )


def save_course(course, event_type):
    try:
        db.session.add(course)
        db.session.flush()
        record_course_event(course, event_type)
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if error.orig.diag.constraint_name != "courses_code_key":
            raise
        return False
    return True


@department.get("/courses")
@login_required
def course_list():
    user = current_user()
    departments = department_ids(user, "course.read")
    if not departments:
        deny_access("department", status=403)

    records = db.session.execute(
        select(Course, Department.name)
        .join(Department)
        .where(Course.department_id.in_(departments))
        .order_by(Department.name, Course.code)
    ).all()
    return render_template(
        "department_courses.html",
        records=records,
        can_create=bool(department_ids(user, "course.create")),
        editable_departments=department_ids(user, "course.edit"),
        staff_departments=department_ids(user, "course.staff.manage"),
        enrolment_departments=department_ids(user, "enrolment.manage"),
        can_report=bool(department_ids(user, "report.department.read")),
    )


@department.route("/courses/new", methods=["GET", "POST"])
@login_required
def create_course():
    user = current_user()
    departments = department_ids(user, "course.create")
    if not departments:
        deny_access("department", status=403)
    form = NewCourseForm()
    department_choices = db.session.execute(
        select(Department.id, Department.name)
        .where(Department.id.in_(departments))
        .order_by(Department.name)
    )
    form.department_id.choices = [(number, name) for number, name in department_choices]

    if request.method == "POST":
        selected = record_id(request.form.get("department_id", ""))
        if not has_department_scope(user, selected, "course.create"):
            deny_access("department", selected)

    if form.validate_on_submit():
        course = Course(
            code=form.code.data,
            name=form.name.data,
            description=form.description.data,
            department_id=form.department_id.data,
        )
        if code_in_use(course.code) or not save_course(course, "course_created"):
            return render_template(
                "department_course_form.html", form=form, error=DUPLICATE_CODE
            ), 409
        return redirect(url_for("department.course_list"), code=303)

    return render_template(
        "department_course_form.html", form=form
    ), 400 if form.errors else 200


@department.route("/courses/<course_id>/edit", methods=["GET", "POST"])
@login_required
def edit_course(course_id):
    action = request.form.get("action", "save") if request.method == "POST" else "save"
    permission = "course.archive" if action == "archive" else "course.edit"
    course = scoped_course(course_id, permission)
    form = CourseForm(obj=course)
    can_archive = has_department_scope(
        current_user(), course.department_id, "course.archive"
    )

    if request.method == "POST":
        if course.status == "archived":
            return render_template(
                "department_course_form.html",
                form=form,
                course=course,
                error=ARCHIVED_COURSE,
            ), 409
        if "department_id" in request.form or action not in ("save", "archive"):
            abort(400)
        if action == "archive":
            course.status = "archived"
            save_course(course, "course_archived")
            return redirect(url_for("department.course_list"), code=303)
        if form.validate():
            if not code_in_use(form.code.data, course.id):
                course.code = form.code.data
                course.name = form.name.data
                course.description = form.description.data
                if save_course(course, "course_updated"):
                    return redirect(url_for("department.course_list"), code=303)
            return render_template(
                "department_course_form.html",
                form=form,
                course=course,
                can_archive=can_archive,
                error=DUPLICATE_CODE,
            ), 409

    return render_template(
        "department_course_form.html", form=form, course=course, can_archive=can_archive
    ), 400 if form.errors else 200


def eligible_accounts(role_code):
    return (
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role)
        .where(User.status == "active", Role.code == role_code)
    )


def member_choices(role_code):
    accounts = db.session.scalars(
        eligible_accounts(role_code).order_by(User.full_name, User.id)
    )
    return [
        (account.id, f"{account.full_name} ({account.university_id})")
        for account in accounts
    ]


def eligible_member(user_id, role_code):
    return db.session.scalar(
        eligible_accounts(role_code)
        .where(User.id == user_id)
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )


@department.route("/courses/<course_id>/staff", methods=["GET", "POST"])
@login_required
def course_staff(course_id):
    course = scoped_course(course_id, "course.staff.manage")
    form = CourseStaffForm()
    form.user_id.choices = member_choices("INS")
    error = None
    status = 200

    if request.method == "POST":
        action = request.form.get("action")
        if course.status != "active":
            error, status = ARCHIVED_COURSE, 409
        elif action == "remove":
            user_id = record_id(request.form.get("user_id", ""))
            member = (
                db.session.get(CourseStaff, (course.id, user_id)) if user_id else None
            )
            if member is not None:
                db.session.delete(member)
                record_course_event(
                    course, "course_instructor_removed", {"instructor_id": user_id}
                )
                db.session.commit()
                return redirect(
                    url_for("department.course_staff", course_id=course.id), code=303
                )
            error, status = "That instructor is not assigned to this course.", 400
        elif action != "save":
            abort(400)
        elif form.validate() and eligible_member(form.user_id.data, "INS") is not None:
            user_id = form.user_id.data
            member = db.session.get(CourseStaff, (course.id, user_id))
            if member is None:
                db.session.add(
                    CourseStaff(
                        course_id=course.id,
                        user_id=user_id,
                        can_grade=form.can_grade.data,
                    )
                )
                record_course_event(
                    course,
                    "course_instructor_assigned",
                    {"instructor_id": user_id, "can_grade": form.can_grade.data},
                )
            elif member.can_grade != form.can_grade.data:
                member.can_grade = form.can_grade.data
                record_course_event(
                    course,
                    "course_grading_permission_changed",
                    {"instructor_id": user_id, "can_grade": member.can_grade},
                )
            db.session.commit()
            return redirect(
                url_for("department.course_staff", course_id=course.id), code=303
            )
        else:
            error, status = "Choose an active Instructor.", 400

    records = db.session.execute(
        select(CourseStaff, User.full_name, User.university_id)
        .join(User, User.id == CourseStaff.user_id)
        .where(CourseStaff.course_id == course.id)
        .order_by(User.full_name, User.id)
    ).all()
    return render_template(
        "department_course_staff.html",
        course=course,
        records=records,
        form=form,
        error=error,
    ), status


@department.route("/courses/<course_id>/enrolments", methods=["GET", "POST"])
@login_required
def course_enrolments(course_id):
    course = scoped_course(course_id, "enrolment.manage")
    form = EnrolmentForm()
    form.user_id.choices = member_choices("STU")
    error = None
    status = 200

    if request.method == "POST":
        action = request.form.get("action")
        if course.status != "active":
            error, status = ARCHIVED_COURSE, 409
        elif action == "withdraw":
            user_id = record_id(request.form.get("user_id", ""))
            enrolment = find_enrolment(course.id, user_id)
            if enrolment is not None and enrolment.status == "active":
                enrolment.status = "withdrawn"
                record_course_event(
                    course, "student_withdrawn", {"student_id": user_id}
                )
                db.session.commit()
                return redirect(
                    url_for("department.course_enrolments", course_id=course.id),
                    code=303,
                )
            error, status = (
                "That student does not have an active enrolment in this course.",
                400,
            )
        elif action != "enrol":
            abort(400)
        elif form.validate() and eligible_member(form.user_id.data, "STU") is not None:
            user_id = form.user_id.data
            enrolment = find_enrolment(course.id, user_id)
            if enrolment is not None and enrolment.status == "active":
                error, status = "That student already has an active enrolment.", 409
            else:
                if enrolment is None:
                    db.session.add(
                        Enrolment(
                            course_id=course.id, student_id=user_id, status="active"
                        )
                    )
                    event = "student_enrolled"
                else:
                    enrolment.status = "active"
                    event = "student_reenrolled"
                record_course_event(course, event, {"student_id": user_id})
                db.session.commit()
                return redirect(
                    url_for("department.course_enrolments", course_id=course.id),
                    code=303,
                )
        else:
            error, status = "Choose an active Student.", 400

    records = db.session.execute(
        select(Enrolment, User.full_name, User.university_id)
        .join(User, User.id == Enrolment.student_id)
        .where(Enrolment.course_id == course.id)
        .order_by(User.full_name, User.id)
    ).all()
    return render_template(
        "department_course_enrolments.html",
        course=course,
        records=records,
        form=form,
        error=error,
    ), status


def find_enrolment(course_id, user_id):
    if user_id is None:
        return None
    return db.session.scalar(
        select(Enrolment).where(
            Enrolment.course_id == course_id, Enrolment.student_id == user_id
        )
    )


def department_counts(department_id):
    courses = select(Course.id).where(Course.department_id == department_id)
    assignments = select(Assignment.id).where(Assignment.course_id.in_(courses))
    return (
        db.session.scalar(select(func.count()).select_from(courses.subquery())),
        db.session.scalar(
            select(func.count(Enrolment.id)).where(
                Enrolment.course_id.in_(courses), Enrolment.status == "active"
            )
        ),
        db.session.scalar(select(func.count()).select_from(assignments.subquery())),
        db.session.scalar(
            select(func.count(Submission.id)).where(
                Submission.assignment_id.in_(assignments)
            )
        ),
    )


@department.get("/reports")
@login_required
def reports():
    user = current_user()
    scope = department_ids(user, "report.department.read")
    if not scope:
        deny_access("department", status=403)

    departments = db.session.scalars(
        select(Department)
        .where(Department.id.in_(scope))
        .order_by(Department.name, Department.id)
    ).all()
    rows = [(item.name, *department_counts(item.id)) for item in departments]
    return render_template(
        "department_reports.html",
        rows=rows,
        show_courses=bool(department_ids(user, "course.read")),
    )
