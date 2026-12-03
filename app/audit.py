import re
from uuid import uuid4

from flask import g, has_request_context

from .models import AuditLog, db

NUMBER_FIELDS = {
    "assignment_id",
    "course_id",
    "department_id",
    "instructor_id",
    "previous_size",
    "student_id",
}
TEXT_FIELDS = {
    "role": r"STU|INS|DAD|SYS|SEC",
    "previous_status": r"active|disabled",
    "new_status": r"active|disabled",
    "previous_grade": r"\d{1,6}\.\d{2}",
    "new_grade": r"\d{1,6}\.\d{2}",
    "previous_submitted_at": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?[+-]\d{2}:\d{2}",
}


def approved_details(details):
    safe = {}
    for key, value in (details if isinstance(details, dict) else {}).items():
        if (
            key in NUMBER_FIELDS
            and type(value) is int
            and value > 0
            or key == "can_grade"
            and isinstance(value, bool)
        ):
            safe[key] = value
        elif key in ("department_id", "previous_grade") and value is None:
            safe[key] = None
        elif (
            key in TEXT_FIELDS
            and isinstance(value, str)
            and re.fullmatch(TEXT_FIELDS[key], value)
        ):
            safe[key] = value
    return safe


def record_event(
    event_type,
    outcome,
    actor_id=None,
    target_id=None,
    *,
    target_type=None,
    details=None,
):
    if has_request_context():
        if "audit_request_id" not in g:
            g.audit_request_id = str(uuid4())
        request_id = g.audit_request_id
    else:
        request_id = str(uuid4())

    db.session.add(
        AuditLog(
            event_type=event_type,
            outcome=outcome,
            actor_user_id=actor_id,
            target_type=target_type or ("user" if target_id is not None else None),
            target_id=target_id,
            request_id=request_id,
            details=approved_details(details),
        )
    )
