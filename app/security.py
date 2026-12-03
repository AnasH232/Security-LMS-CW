import re

from flask import Blueprint, abort, render_template, request
from sqlalchemy import select, text

from .audit import approved_details
from .models import AuditLog, db
from .permissions import (
    current_user,
    deny_access,
    has_permission,
    login_required,
    record_id,
)

security = Blueprint("security", __name__)
PAGE_SIZE = 25
OUTCOMES = ("success", "denied", "failure")
SECURITY_EVENTS = (
    "login",
    "rate_limit",
    "access_denied",
    "session_revoked",
    "password_change",
    "password_reset",
    "password_reset_issued",
    "admin_reauthentication",
)


def audit_page(*, security_only=False):
    if not has_permission(current_user(), "audit.read", role_code="SEC"):
        deny_access("audit", status=403)

    event = request.args.get("event", "").strip()
    outcome = request.args.get("outcome", "")
    page = record_id(request.args.get("page", "1"))
    if (
        (event and not re.fullmatch(r"[a-z_]{1,80}", event))
        or (outcome and outcome not in OUTCOMES)
        or page is None
    ):
        abort(400)

    query = select(AuditLog)
    if security_only:
        query = query.where(
            AuditLog.event_type.in_(SECURITY_EVENTS),
            AuditLog.outcome.in_(("denied", "failure")),
        )
    if event:
        query = query.where(AuditLog.event_type == event)
    if outcome:
        query = query.where(AuditLog.outcome == outcome)
    rows = db.session.scalars(
        query.order_by(AuditLog.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE + 1)
    ).all()
    entries = [
        (
            row,
            {
                key: value
                for key, value in approved_details(row.details).items()
                if key not in ("previous_grade", "new_grade")
            },
        )
        for row in rows[:PAGE_SIZE]
    ]
    return render_template(
        "security_audit.html",
        title="Security events" if security_only else "Audit log",
        entries=entries,
        page=page,
        event=event,
        outcome=outcome,
        outcomes=OUTCOMES,
        next_page=len(rows) > PAGE_SIZE,
    )


@security.get("/security/audit")
@login_required
def audit():
    return audit_page()


@security.get("/security/events")
@login_required
def events():
    return audit_page(security_only=True)


@security.get("/health")
@login_required
def health():
    if not has_permission(current_user(), "health.read"):
        deny_access("health", status=403)
    db.session.scalar(text("SELECT 1"))
    return {"status": "ok"}
