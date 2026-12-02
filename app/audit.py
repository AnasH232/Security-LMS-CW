from uuid import uuid4

from flask import g, has_request_context

from .models import AuditLog, db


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
            details=details or {},
        )
    )
