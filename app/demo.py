import json
import os
import re
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

from sqlalchemy import select, text
from werkzeug.datastructures import FileStorage

from .demo_pdf import example_pdf
from .files import remove_file, save_pdf, storage_directory
from .models import (
    Assignment,
    Course,
    CourseMaterial,
    CourseStaff,
    Department,
    Enrolment,
    Grade,
    Submission,
    User,
    UserRole,
    db,
)
from .passwords import valid_password
from .seed import SeedError, create_user, seed_roles

ACCOUNTS = {
    "student1": ("Student 1", "STU"),
    "student2": ("Student 2", "STU"),
    "instructor1": ("Instructor 1", "INS"),
    "instructor2": ("Instructor 2", "INS"),
    "departmentadmin": ("Department Admin", "DAD"),
    "auditofficer": ("Audit Officer", "SEC"),
    "admin": ("System Admin", "SYS"),
}
COURSES = (
    (1, "instructor1", ("student1", "student2")),
    (2, "instructor1", ("student1",)),
    (3, "instructor2", ("student2",)),
)


def demo_email(username):
    return username + "@securelms.edu.eg"


def read_credentials(filename):
    path = Path(filename).resolve()
    project = Path(__file__).resolve().parents[1]
    try:
        if (
            path.is_relative_to(project)
            or not path.is_file()
            or path.stat().st_uid != os.geteuid()
            or path.stat().st_mode & 0o077
        ):
            raise SeedError(
                "Keep the credentials outside the repo in an owner-only file."
            )
        passwords = json.loads(path.read_text())
    except (OSError, ValueError):
        raise SeedError("Unable to read the private credentials file.") from None
    if not isinstance(passwords, dict) or any(
        not isinstance(passwords.get(email), str)
        or not valid_password(passwords[email])
        for email in map(demo_email, ACCOUNTS)
    ):
        raise SeedError("Set a password of 12 to 256 characters for each demo account.")
    tunnel = passwords.get("tunnel")
    if not isinstance(tunnel, str) or not re.fullmatch(r"[0-9a-f]{32}", tunnel):
        raise SeedError("Set the tunnel password using openssl rand -hex 16.")
    if tunnel in (passwords[demo_email(user)] for user in ACCOUNTS):
        raise SeedError("Use a separate password for the tunnel.")
    return passwords


def seed_assessment_demo(passwords):
    directory = storage_directory()
    saved_files = []

    def upload(label, name):
        pdf = save_pdf(
            FileStorage(
                stream=BytesIO(example_pdf(label)),
                filename=name,
                content_type="application/pdf",
            )
        )
        saved_files.append(directory / pdf.key)
        return {
            "storage_key": pdf.key,
            "original_filename": pdf.filename,
            "file_size": pdf.size,
            "mime_type": "application/pdf",
        }

    try:
        with db.session.begin():
            roles = seed_roles()
            db.session.execute(
                text(
                    "LOCK TABLE users, courses, departments IN SHARE ROW EXCLUSIVE MODE"
                )
            )
            if any(
                db.session.scalar(select(model.id).limit(1))
                for model in (User, Course, Department)
            ):
                raise SeedError(
                    "Use an empty demo database. Existing records were kept."
                )

            department = Department(
                code="DEMO-COMP", name="Computing", faculty_name="Demo Faculty"
            )
            db.session.add(department)
            db.session.flush()
            people = {}
            for username, (name, role) in ACCOUNTS.items():
                person = create_user(
                    "DEMO-" + username.upper(),
                    name,
                    demo_email(username),
                    passwords[demo_email(username)],
                )
                people[username] = person.id
                db.session.add(
                    UserRole(
                        user_id=person.id,
                        role_id=roles[role].id,
                        department_id=department.id if role == "DAD" else None,
                    )
                )

            due = datetime.now(UTC) + timedelta(days=30)
            for number, instructor, students in COURSES:
                course = Course(
                    code=f"C{number}",
                    name=f"course {number}",
                    department_id=department.id,
                )
                db.session.add(course)
                db.session.flush()
                instructor_id = people[instructor]
                db.session.add(
                    CourseStaff(
                        course_id=course.id, user_id=instructor_id, can_grade=True
                    )
                )
                for student in students:
                    db.session.add(
                        Enrolment(
                            course_id=course.id,
                            student_id=people[student],
                            status="active",
                        )
                    )
                assignment = Assignment(
                    course_id=course.id,
                    created_by=instructor_id,
                    title=f"Assignment {number}",
                    description=f"Read the notes for {course.name} and submit a short PDF.",
                    due_at=due,
                    max_grade=100,
                )
                db.session.add_all(
                    [
                        assignment,
                        CourseMaterial(
                            course_id=course.id,
                            uploaded_by=instructor_id,
                            title=f"Course {number} notes",
                            **upload(
                                f"Course {number} notes", f"course-{number}-notes.pdf"
                            ),
                        ),
                    ]
                )
                db.session.flush()

                if number == 3:
                    continue
                for student in students:
                    submission = Submission(
                        assignment_id=assignment.id,
                        student_id=people[student],
                        status="submitted",
                        **upload(
                            f"{student} coursework",
                            f"assignment-{number}-{student}.pdf",
                        ),
                    )
                    db.session.add(submission)
                    if number == 1 and student == "student1":
                        db.session.flush()
                        db.session.add(
                            Grade(
                                submission_id=submission.id,
                                graded_by=instructor_id,
                                grade_value=82,
                                feedback="Clear explanation and good use of the course notes.",
                            )
                        )
    except Exception:
        for path in saved_files:
            remove_file(path)
        raise
