import re

from auth_helpers import csrf, sign_in
from sqlalchemy import select

from app import db
from app.models import AuditLog, Course, CourseStaff, Enrolment, Role, User, UserRole


def department_client(data, account="dad-a"):
    app, password, *_ = data
    client = app.test_client()
    result = sign_in(client, f"{account}@securelms.example.test", password)
    assert result.status_code == 303
    return client


def course_departments(app, course_ids):
    with app.app_context():
        return {
            code: db.session.get(Course, course_id).department_id
            for code, course_id in course_ids.items()
        }


def test_create_course_checks_scope_validation_and_uniqueness(academic_data):
    app, _, _, courses, _, _ = academic_data
    client = department_client(academic_data)
    departments = course_departments(app, courses)
    path = "/department/courses/new"
    page = client.get(path)
    assert page.status_code == 200
    assert b"Demo Technology" in page.data
    assert b"Demo Arts" not in page.data

    fields = {
        "csrf_token": csrf(page),
        "department_id": departments["DEMO101"],
        "code": " room101 ",
        "name": " New course ",
        "description": " Example description ",
    }
    assert client.post(path, data={**fields, "code": " "}).status_code == 400
    assert (
        client.post(
            path, data={**fields, "department_id": departments["DEMO201"]}
        ).status_code
        == 404
    )
    created = client.post(path, data=fields)
    assert created.status_code == 303
    assert created.location == "/department/courses"
    assert b"New course" in client.get(created.location).data

    duplicate = client.post(path, data={**fields, "name": "Duplicate course"})
    assert duplicate.status_code == 409
    assert b"This course code is already in use." in duplicate.data
    with app.app_context():
        record = db.session.scalars(
            select(Course).where(Course.code == "ROOM101")
        ).one()
        assert (record.name, record.description, record.department_id) == (
            "New course",
            "Example description",
            departments["DEMO101"],
        )
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_created")
        ).one()
        assert event.target_id == record.id and event.outcome == "success"


def test_edit_cannot_target_another_department_or_move_the_course(academic_data):
    app, _, _, courses, _, _ = academic_data
    client = department_client(academic_data)
    departments = course_departments(app, courses)
    own = f"/department/courses/{courses['DEMO101']}/edit"
    other = f"/department/courses/{courses['DEMO201']}/edit"
    page = client.get(own)
    assert page.status_code == 200
    assert b'name="department_id"' not in page.data
    fields = {"csrf_token": csrf(page), "code": "DEMO101", "name": "Updated course"}

    assert client.get(other).status_code == 404
    assert client.post(other, data=fields).status_code == 404
    assert (
        client.post(
            own, data={**fields, "department_id": departments["DEMO201"]}
        ).status_code
        == 400
    )
    assert client.post(own, data={**fields, "code": "demo201"}).status_code == 409
    assert client.post(own, data=fields).status_code == 303
    with app.app_context():
        own_course = db.session.get(Course, courses["DEMO101"])
        other_course = db.session.get(Course, courses["DEMO201"])
        assert (own_course.name, own_course.department_id) == (
            "Updated course",
            departments["DEMO101"],
        )
        assert other_course.name == "Demo Design"
        event = db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_updated")
        ).one()
        assert event.target_id == own_course.id


def test_archive_requires_post_and_csrf_and_preserves_read_only_course(academic_data):
    app, _, _, courses, _, _ = academic_data
    course_id = courses["DEMO101"]
    client = department_client(academic_data)
    path = f"/department/courses/{course_id}/edit"

    form = client.get(path + "?action=archive")
    assert form.status_code == 200
    assert b"Archive course" in form.data
    assert client.post(path, data={"action": "archive"}).status_code == 400
    token = csrf(form)
    assert (
        client.post(path, data={"csrf_token": token, "action": "archive"}).status_code
        == 303
    )
    assert (
        client.post(
            path, data={"csrf_token": token, "code": "NEW", "name": "Name"}
        ).status_code
        == 409
    )
    assert (
        client.post(path, data={"csrf_token": token, "action": "archive"}).status_code
        == 409
    )
    page = client.get(f"/courses/{course_id}")
    assert page.status_code == 200 and b"Archived" in page.data
    with app.app_context():
        course = db.session.get(Course, course_id)
        assert (course.status, course.code) == ("archived", "DEMO101")
        assert db.session.scalars(
            select(AuditLog).where(AuditLog.event_type == "course_archived")
        ).one()


def test_department_pages_require_department_role(academic_data):
    app, _, _, courses, _, _ = academic_data
    index = "/department/courses"
    assert app.test_client().get(index).location == "/login"
    administrator = department_client(academic_data)
    listing = administrator.get(index)
    assert listing.status_code == 200 and listing.headers["Cache-Control"] == "no-store"
    assert b"Demo Computing" in listing.data and b"Demo Design" not in listing.data
    assert b"Department courses" in administrator.get("/dashboard").data
    for account in ("stu-a", "ins-a", "sys", "sec"):
        client = department_client(academic_data, account)
        assert client.get(index).status_code == 403
        assert client.get(index + "/new").status_code == 403
        assert client.get(f"{index}/{courses['DEMO101']}/edit").status_code == 404
        assert b"Department courses" not in client.get("/dashboard").data


def test_staff_assignment_updates_grading_and_course_visibility(academic_data):
    app, _, users, courses, _, _ = academic_data
    administrator = department_client(academic_data)
    instructor = department_client(academic_data, "ins-b")
    course_id = courses["DEMO101"]
    user_id = users["INS-B"]
    path = f"/department/courses/{course_id}/staff"
    page = administrator.get(path)
    token = csrf(page)
    fields = {"csrf_token": token, "user_id": user_id, "action": "save"}

    assert b"Demo Instructor A" in page.data
    assert b"Demo Student" not in page.data
    assert b"Demo Computing" not in instructor.get("/courses").data
    assert administrator.post(path, data=fields).status_code == 303
    assert b"Demo Computing" in instructor.get("/courses").data

    with app.app_context():
        assert db.session.get(CourseStaff, (course_id, user_id)).can_grade is False
    assert (
        administrator.post(path, data={**fields, "can_grade": "y"}).status_code == 303
    )
    with app.app_context():
        assert db.session.get(CourseStaff, (course_id, user_id)).can_grade is True
    assert (
        administrator.post(path, data={**fields, "action": "remove"}).status_code == 303
    )
    assert instructor.get(f"/courses/{course_id}").status_code == 404

    with app.app_context():
        assert db.session.get(CourseStaff, (course_id, user_id)) is None
        events = db.session.scalars(
            select(AuditLog)
            .where(
                AuditLog.target_type == "course",
                AuditLog.target_id == course_id,
                AuditLog.outcome == "success",
            )
            .order_by(AuditLog.id)
        ).all()
        assert [event.event_type for event in events] == [
            "course_instructor_assigned",
            "course_grading_permission_changed",
            "course_instructor_removed",
        ]
        assert [event.details for event in events] == [
            {"instructor_id": user_id, "can_grade": False},
            {"instructor_id": user_id, "can_grade": True},
            {"instructor_id": user_id},
        ]


def test_staff_rejects_wrong_scope_invalid_instructors_and_archived_changes(
    academic_data,
):
    app, _, users, courses, _, _ = academic_data
    client = department_client(academic_data)
    course_id = courses["DEMO101"]
    path = f"/department/courses/{course_id}/staff"
    foreign = f"/department/courses/{courses['DEMO201']}/staff"
    token = csrf(client.get(path))
    fields = {"csrf_token": token, "user_id": users["INS-B"], "action": "save"}

    assert client.get(foreign).status_code == 404
    assert client.post(foreign, data=fields).status_code == 404
    assert (
        client.post(
            path, data={"user_id": users["INS-B"], "action": "save"}
        ).status_code
        == 400
    )
    assert (
        client.post(path, data={**fields, "user_id": users["STU-A"]}).status_code == 400
    )
    assert client.post(path, data={**fields, "action": "remove"}).status_code == 400
    with app.app_context():
        db.session.get(User, users["INS-B"]).status = "disabled"
        db.session.commit()
    assert client.post(path, data=fields).status_code == 400

    edit = f"/department/courses/{course_id}/edit"
    assert (
        client.post(edit, data={"csrf_token": token, "action": "archive"}).status_code
        == 303
    )
    assert client.post(path, data=fields).status_code == 409
    assert (
        client.post(
            path, data={**fields, "action": "remove", "user_id": users["INS-A"]}
        ).status_code
        == 409
    )
    with app.app_context():
        assert db.session.get(CourseStaff, (course_id, users["INS-B"])) is None
        assert (
            db.session.get(CourseStaff, (course_id, users["INS-A"])).can_grade is True
        )


def test_enrol_withdraw_and_reenrol_updates_an_existing_student_session(academic_data):
    app, _, users, courses, _, _ = academic_data
    course_id = courses["DEMO201"]
    student_id = users["STU-A"]
    administrator = department_client(academic_data, "dad-b")
    student = department_client(academic_data, "stu-a")
    path = f"/department/courses/{course_id}/enrolments"
    page = administrator.get(path)
    fields = {"csrf_token": csrf(page), "user_id": student_id, "action": "enrol"}
    query = select(Enrolment).where(
        Enrolment.course_id == course_id, Enrolment.student_id == student_id
    )

    assert page.status_code == 200
    assert b"Demo Student" in page.data and b"Demo Instructor" not in page.data
    assert student.get(f"/courses/{course_id}").status_code == 404
    assert administrator.post(path, data=fields).status_code == 303
    assert student.get(f"/courses/{course_id}").status_code == 200
    with app.app_context():
        enrolment = db.session.scalars(query).one()
        initial_row = enrolment.id, enrolment.enrolled_at

    assert (
        administrator.post(path, data={**fields, "action": "withdraw"}).status_code
        == 303
    )
    assert student.get(f"/courses/{course_id}").status_code == 404
    assert b"Withdrawn" in administrator.get(path).data
    with app.app_context():
        enrolment = db.session.scalars(query).one()
        assert enrolment.status == "withdrawn"
        assert (enrolment.id, enrolment.enrolled_at) == initial_row

    assert administrator.post(path, data=fields).status_code == 303
    assert b"Demo Design" in student.get("/courses").data
    with app.app_context():
        enrolment = db.session.scalars(query).one()
        assert (enrolment.id, enrolment.enrolled_at) == initial_row
        assert enrolment.status == "active"
        events = db.session.scalars(
            select(AuditLog)
            .where(
                AuditLog.target_type == "course",
                AuditLog.target_id == course_id,
                AuditLog.outcome == "success",
            )
            .order_by(AuditLog.id)
        ).all()
        assert [event.event_type for event in events] == [
            "student_enrolled",
            "student_withdrawn",
            "student_reenrolled",
        ]
        assert all(event.details == {"student_id": student_id} for event in events)


def test_enrolments_reject_forged_wrong_role_duplicate_and_archived_changes(
    academic_data,
):
    app, _, users, courses, _, _ = academic_data
    course_id = courses["DEMO101"]
    client = department_client(academic_data)
    path = f"/department/courses/{course_id}/enrolments"
    other = f"/department/courses/{courses['DEMO201']}/enrolments"
    token = csrf(client.get(path))
    fields = {"csrf_token": token, "user_id": users["STU-A"], "action": "enrol"}

    assert client.get(other).status_code == 404
    assert client.post(other, data=fields).status_code == 404
    assert (
        client.post(
            path, data={"user_id": users["STU-A"], "action": "withdraw"}
        ).status_code
        == 400
    )
    assert (
        client.post(path, data={**fields, "user_id": users["INS-A"]}).status_code == 400
    )
    assert client.post(path, data=fields).status_code == 409

    assert client.post(path, data={**fields, "action": "withdraw"}).status_code == 303
    with app.app_context():
        db.session.get(User, users["STU-A"]).status = "disabled"
        db.session.commit()
    assert client.post(path, data=fields).status_code == 400

    assert (
        client.post(
            f"/department/courses/{course_id}/edit",
            data={"csrf_token": token, "action": "archive"},
        ).status_code
        == 303
    )
    assert client.post(path, data=fields).status_code == 409
    assert (
        client.post(
            path, data={**fields, "action": "withdraw", "user_id": users["STU-B"]}
        ).status_code
        == 409
    )
    with app.app_context():
        enrolments = dict(
            db.session.execute(
                select(Enrolment.student_id, Enrolment.status).where(
                    Enrolment.course_id == course_id
                )
            ).all()
        )
        assert enrolments == {users["STU-A"]: "withdrawn", users["STU-B"]: "active"}


def report_counts(response):
    return [int(number) for number in re.findall(rb"<td>([0-9]+)</td>", response.data)]


def test_department_reports_only_include_scoped_counts(academic_data):
    app, *_ = academic_data
    path = "/department/reports"
    assert app.test_client().get(path).location == "/login"
    tech_admin = department_client(academic_data)
    arts_admin = department_client(academic_data, "dad-b")

    tech = tech_admin.get(path)
    arts = arts_admin.get(path)
    assert tech.status_code == arts.status_code == 200
    assert tech.headers["Cache-Control"] == "no-store"
    assert b"Demo Technology" in tech.data and b"Demo Arts" not in tech.data
    assert b"Demo Arts" in arts.data and b"Demo Technology" not in arts.data
    assert report_counts(tech) == [1, 2, 1, 2]
    assert report_counts(arts) == [1, 1, 1, 1]
    assert b"/department/reports" in tech_admin.get("/department/courses").data
    for page in (tech, arts):
        for value in (
            b"Private example feedback",
            b"75.50",
            b"submission.pdf",
            b"Demo Student",
        ):
            assert value not in page.data

    for account in ("stu-a", "ins-a", "sys", "sec"):
        client = department_client(academic_data, account)
        assert client.get(path).status_code == 403


def test_report_counts_multiple_assigned_departments_and_updates_with_withdrawal(
    academic_data,
):
    app, _, users, courses, _, _ = academic_data
    course_id = courses["DEMO101"]
    with app.app_context(), db.session.begin():
        arts = db.session.get(Course, courses["DEMO201"]).department_id
        dad = db.session.scalar(select(Role.id).where(Role.code == "DAD"))
        db.session.add(
            UserRole(user_id=users["DAD-A"], role_id=dad, department_id=arts)
        )

    client = department_client(academic_data)
    before = client.get("/department/reports")
    assert report_counts(before) == [1, 1, 1, 1, 1, 2, 1, 2]
    path = f"/department/courses/{course_id}/enrolments"
    token = csrf(client.get(path))
    assert (
        client.post(
            path,
            data={"csrf_token": token, "user_id": users["STU-B"], "action": "withdraw"},
        ).status_code
        == 303
    )
    assert report_counts(client.get("/department/reports")) == [1, 1, 1, 1, 1, 1, 1, 2]
