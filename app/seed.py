from uuid import uuid4

from argon2 import PasswordHasher
from sqlalchemy import or_, select, text

from .models import (
    AuditLog,
    Course,
    CourseStaff,
    Department,
    Enrolment,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
    db,
)

ROLE_NAMES = {
    "STU": "Student",
    "INS": "Instructor",
    "DAD": "Department Administrator",
    "SYS": "System Administrator",
    "SEC": "Security/Audit Officer",
}

ROLE_PERMISSIONS = {
    "STU": (
        "course.read",
        "material.read",
        "assignment.read",
        "submission.read",
        "submission.create",
        "grade.read",
    ),
    "INS": (
        "course.read",
        "course.edit",
        "material.read",
        "material.write",
        "assignment.read",
        "assignment.write",
        "submission.read",
        "grade.read",
        "grade.write",
    ),
    "DAD": (
        "course.read",
        "course.create",
        "course.edit",
        "course.archive",
        "course.staff.manage",
        "enrolment.manage",
        "material.read",
        "report.department.read",
    ),
    "SYS": ("user.manage", "role.manage", "health.read"),
    "SEC": ("audit.read", "health.read"),
}

DEMO_USERS = (
    ("STU-A", "Demo Student A", "STU", None),
    ("STU-B", "Demo Student B", "STU", None),
    ("INS-A", "Demo Instructor A", "INS", None),
    ("INS-B", "Demo Instructor B", "INS", None),
    ("DAD-A", "Demo Department Admin A", "DAD", "DEMO-TECH"),
    ("DAD-B", "Demo Department Admin B", "DAD", "DEMO-ARTS"),
    ("SYS", "Demo System Admin", "SYS", None),
    ("SEC", "Demo Audit Officer", "SEC", None),
)

password_hasher = PasswordHasher()


class SeedError(Exception):
    pass


def seed_roles():
    db.session.execute(text("LOCK TABLE roles IN SHARE ROW EXCLUSIVE MODE"))
    roles = {role.code: role for role in db.session.scalars(select(Role))}
    for code, name in ROLE_NAMES.items():
        if code not in roles:
            roles[code] = Role(code=code, name=name)
            db.session.add(roles[code])
        else:
            roles[code].name = name

    permissions = {item.code: item for item in db.session.scalars(select(Permission))}
    for code in sorted({code for codes in ROLE_PERMISSIONS.values() for code in codes}):
        if code not in permissions:
            permissions[code] = Permission(code=code)
            db.session.add(permissions[code])
    db.session.flush()

    expected = {
        (roles[role_code].id, permissions[code].id)
        for role_code, codes in ROLE_PERMISSIONS.items()
        for code in codes
    }
    current = set(
        db.session.execute(select(RolePermission.role_id, RolePermission.permission_id))
    )
    if current - expected:
        raise SeedError(
            "Unexpected role grants exist. Review the permission catalogue before seeding."
        )
    for role_id, permission_id in sorted(expected - current):
        db.session.add(RolePermission(role_id=role_id, permission_id=permission_id))

    return roles


def find_users(university_id, email):
    return db.session.scalars(
        select(User).where(
            or_(User.university_id == university_id, User.email == email)
        )
    ).all()


def create_user(university_id, full_name, email, password):
    user = User(
        university_id=university_id,
        full_name=full_name,
        email=email,
        password_hash=password_hasher.hash(password),
    )
    db.session.add(user)
    db.session.flush()
    return user


def bootstrap_admin(university_id, full_name, email, password):
    system_role = seed_roles()["SYS"]
    db.session.execute(text("LOCK TABLE user_roles IN SHARE ROW EXCLUSIVE MODE"))
    existing_admin = db.session.scalar(
        select(UserRole.id).where(UserRole.role_id == system_role.id).limit(1)
    )
    if existing_admin is not None:
        raise SeedError("A System Administrator already exists.")
    if find_users(university_id, email):
        raise SeedError("That university ID or email is already in use.")

    user = create_user(university_id, full_name, email, password)
    db.session.add(UserRole(user_id=user.id, role_id=system_role.id))
    db.session.add(
        AuditLog(
            event_type="system_admin_bootstrapped",
            target_type="user",
            target_id=user.id,
            outcome="success",
            request_id=str(uuid4()),
        )
    )


def seed_demo_course(department_code, department_name, course_code, course_name):
    department = db.session.scalar(
        select(Department).where(Department.code == department_code)
    )
    if department is None:
        department = Department(
            code=department_code, name=department_name, faculty_name="Demo Faculty"
        )
        db.session.add(department)
        db.session.flush()
    elif (department.name, department.faculty_name) != (
        department_name,
        "Demo Faculty",
    ):
        raise SeedError("A demo department code is already in use.")

    course = db.session.scalar(select(Course).where(Course.code == course_code))
    if course is None:
        course = Course(code=course_code, name=course_name, department_id=department.id)
        db.session.add(course)
        db.session.flush()
    elif (course.name, course.department_id) != (course_name, department.id):
        raise SeedError("A demo course code is already in use.")
    return department, course


def seed_demo_user(code, name, role_id, department_id, password):
    university_id = f"DEMO-{code}"
    email = f"{code.lower()}@securelms.example.test"
    existing = find_users(university_id, email)

    if not existing:
        user = create_user(university_id, name, email, password)
        db.session.add(
            UserRole(user_id=user.id, role_id=role_id, department_id=department_id)
        )
        return user

    user = existing[0]
    if len(existing) != 1 or (user.university_id, user.email, user.full_name) != (
        university_id,
        email,
        name,
    ):
        raise SeedError("A demo user ID or email is already in use.")
    matching_role = db.session.scalar(
        select(UserRole.id).where(
            UserRole.user_id == user.id,
            UserRole.role_id == role_id,
            UserRole.department_id == department_id,
        )
    )
    if matching_role is None:
        raise SeedError("An existing demo account has a different role or scope.")
    return user


def seed_demo_members(course, student, instructor, can_grade):
    enrolment = db.session.scalar(
        select(Enrolment).where(
            Enrolment.course_id == course.id,
            Enrolment.student_id == student.id,
        )
    )
    if enrolment is None:
        if student.status != "active" or course.status != "active":
            raise SeedError(
                "Cannot enrol a disabled student or use an archived course."
            )
        db.session.add(
            Enrolment(course_id=course.id, student_id=student.id, status="active")
        )

    if db.session.get(CourseStaff, (course.id, instructor.id)) is None:
        if instructor.status != "active" or course.status != "active":
            raise SeedError(
                "Cannot assign a disabled instructor or use an archived course."
            )
        db.session.add(
            CourseStaff(course_id=course.id, user_id=instructor.id, can_grade=can_grade)
        )


def seed_demo(password):
    roles = seed_roles()
    tech, tech_course = seed_demo_course(
        "DEMO-TECH", "Demo Technology", "DEMO101", "Demo Computing"
    )
    arts, arts_course = seed_demo_course(
        "DEMO-ARTS", "Demo Arts", "DEMO201", "Demo Design"
    )
    departments = {tech.code: tech.id, arts.code: arts.id}
    users = {}
    for code, name, role_code, department_code in DEMO_USERS:
        users[code] = seed_demo_user(
            code, name, roles[role_code].id, departments.get(department_code), password
        )

    seed_demo_members(tech_course, users["STU-A"], users["INS-A"], can_grade=True)
    seed_demo_members(arts_course, users["STU-B"], users["INS-B"], can_grade=False)
