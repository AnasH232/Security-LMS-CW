from sqlalchemy import delete, select

from app import db
from app.models import (
    Course,
    CourseStaff,
    Enrolment,
    Grade,
    Permission,
    Role,
    RolePermission,
    Submission,
    User,
    UserRole,
)
from app.permissions import (
    can_grade_submission,
    can_view_course,
    can_view_grade,
    can_view_submission,
    has_department_scope,
    has_permission,
    is_active_enrolment,
    is_assigned_instructor,
    owns_submission,
    visible_courses,
)


def test_every_role_and_permission_matches_the_formal_matrix(academic_data):
    app, _, users, courses, _, _ = academic_data
    matrix = {
        "course.read": {"STU", "INS", "DAD"},
        "course.create": {"DAD"},
        "course.edit": {"INS", "DAD"},
        "course.archive": {"DAD"},
        "course.staff.manage": {"DAD"},
        "enrolment.manage": {"DAD"},
        "material.read": {"STU", "INS", "DAD"},
        "material.write": {"INS"},
        "assignment.read": {"STU", "INS"},
        "assignment.write": {"INS"},
        "submission.read": {"STU", "INS"},
        "submission.create": {"STU"},
        "grade.read": {"STU", "INS"},
        "grade.write": {"INS"},
        "report.department.read": {"DAD"},
        "user.manage": {"SYS"},
        "role.manage": {"SYS"},
        "audit.read": {"SEC"},
        "health.read": {"SYS", "SEC"},
        "audit.write": set(),
    }

    with app.app_context():
        tech = db.session.get(Course, courses["DEMO101"])
        for role, key in (
            ("STU", "STU-A"),
            ("INS", "INS-A"),
            ("DAD", "DAD-A"),
            ("SYS", "SYS"),
            ("SEC", "SEC"),
        ):
            account = db.session.get(User, users[key])
            department = tech.department_id if role == "DAD" else None
            for permission, allowed_roles in matrix.items():
                assert has_permission(
                    account, permission, department_id=department
                ) == (role in allowed_roles), (role, permission)
        assert not has_permission(None, "course.read")


def test_course_and_staff_access_are_limited_to_the_right_scope(academic_data):
    app, _, users, courses, _, _ = academic_data
    with app.app_context():
        tech = db.session.get(Course, courses["DEMO101"])
        arts = db.session.get(Course, courses["DEMO201"])
        student = db.session.get(User, users["STU-A"])
        instructor = db.session.get(User, users["INS-B"])
        administrator = db.session.get(User, users["DAD-A"])
        assert is_active_enrolment(student, tech.id)
        assert not is_active_enrolment(student, arts.id)
        assert is_assigned_instructor(instructor, arts.id)
        assert not is_assigned_instructor(instructor, tech.id)
        assert has_department_scope(administrator, tech.department_id, "course.edit")
        assert not has_department_scope(
            administrator, arts.department_id, "course.edit"
        )
        assert not has_department_scope(administrator, None, "course.edit")
        assert can_view_course(student, tech)
        assert not can_view_course(student, arts)
        assert list(db.session.scalars(visible_courses(administrator))) == [tech]
        assert list(db.session.scalars(visible_courses(instructor))) == [arts]
        assert list(db.session.scalars(visible_courses(None))) == []


def test_flags_and_ownership_control_work_and_grades(academic_data):
    app, _, users, courses, _, submissions = academic_data
    with app.app_context():
        own = db.session.get(Submission, submissions["DEMO101", "STU-A"])
        peer = db.session.get(Submission, submissions["DEMO101", "STU-B"])
        other = db.session.get(Submission, submissions["DEMO201", "STU-B"])
        student = db.session.get(User, users["STU-A"])
        instructor = db.session.get(User, users["INS-A"])
        reader = db.session.get(User, users["INS-B"])
        assert owns_submission(student, own)
        assert not owns_submission(student, peer)
        assert can_view_submission(student, own)
        assert can_view_grade(student, own)
        assert not can_view_submission(student, peer)
        assert not can_view_grade(student, peer)
        assert not can_grade_submission(student, own)
        assert can_view_grade(instructor, peer)
        assert can_grade_submission(instructor, peer)
        assert not can_grade_submission(instructor, other)
        assert can_view_submission(reader, other)
        assert can_view_grade(reader, other)
        assert not can_grade_submission(reader, other)
        for key in ("DAD-A", "SYS", "SEC"):
            account = db.session.get(User, users[key])
            assert not can_view_submission(account, own)
            assert not can_view_grade(account, own)
            assert not can_grade_submission(account, own)

        tech = db.session.get(Course, courses["DEMO101"])
        tech.status = "archived"
        assert can_view_course(student, tech)
        assert not can_grade_submission(instructor, peer)
        enrolment = db.session.scalar(
            select(Enrolment).where(
                Enrolment.student_id == student.id, Enrolment.course_id == tech.id
            )
        )
        enrolment.status = "withdrawn"
        assert not can_view_course(student, tech)
        assert not can_view_grade(student, own)


def test_dual_role_in_one_course_cannot_read_another_students_grade_elsewhere(
    academic_data,
):
    app, _, users, courses, _, submissions = academic_data
    with app.app_context():
        person = db.session.get(User, users["STU-A"])
        instructor_role = db.session.scalar(select(Role.id).where(Role.code == "INS"))
        db.session.add(UserRole(user_id=person.id, role_id=instructor_role))
        db.session.add(
            CourseStaff(course_id=courses["DEMO201"], user_id=person.id, can_grade=True)
        )
        db.session.flush()

        own_tech = db.session.get(Submission, submissions["DEMO101", "STU-A"])
        peer_tech = db.session.get(Submission, submissions["DEMO101", "STU-B"])
        peer_arts = db.session.get(Submission, submissions["DEMO201", "STU-B"])
        assert db.session.scalar(
            select(Grade.id).where(Grade.submission_id == peer_tech.id)
        )
        assert can_view_course(person, db.session.get(Course, courses["DEMO101"]))
        assert can_view_grade(person, own_tech)
        assert can_view_grade(person, peer_arts)
        assert can_grade_submission(person, peer_arts)
        assert not can_view_grade(person, peer_tech)
        assert not can_grade_submission(person, peer_tech)
        assert not can_view_submission(person, peer_tech)


def test_membership_alone_does_not_supply_a_permission(academic_data):
    app, _, users, courses, _, _ = academic_data
    with app.app_context():
        student = db.session.get(User, users["STU-A"])
        course = db.session.get(Course, courses["DEMO101"])
        permission = db.session.scalar(
            select(Permission.id).where(Permission.code == "course.read")
        )
        role = db.session.scalar(select(Role.id).where(Role.code == "STU"))
        db.session.execute(
            delete(RolePermission).where(
                RolePermission.role_id == role,
                RolePermission.permission_id == permission,
            )
        )
        assert is_active_enrolment(student, course.id)
        assert not can_view_course(student, course)
        assert list(db.session.scalars(visible_courses(student))) == []
        student.status = "disabled"
        assert not has_permission(student, "grade.read")
