from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from sqlalchemy import delete, select

from .audit import record_event
from .models import PasswordResetToken, Role, User, UserRole, db
from .passwords import hasher, matches_password

RESET_LIFETIME = timedelta(minutes=15)


def token_hash(token):
    return sha256(token.encode()).hexdigest()


def replace_password(user, password):
    user.password_hash = hasher.hash(password)
    user.session_version += 1
    discard_unused_tokens(user.id)


def discard_unused_tokens(user_id):
    db.session.execute(
        delete(PasswordResetToken).where(
            PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None)
        )
    )


def issue_recovery(system_id, target_id, password, now):
    users = {
        user.university_id: user
        for user in db.session.scalars(
            select(User)
            .where(User.university_id.in_((system_id, target_id)))
            .order_by(User.id)
            .with_for_update()
        )
    }
    actor, target = users.get(system_id), users.get(target_id)
    if not matches_password(actor, password) or actor.status != "active":
        record_event("password_reset_issued", "denied")
        return None

    admin_role = db.session.scalar(
        select(UserRole.id)
        .join(Role)
        .where(UserRole.user_id == actor.id, Role.code == "SYS")
    )
    if admin_role is None or target is None or target.status != "active":
        record_event("password_reset_issued", "denied", actor_id=actor.id)
        return None

    return create_reset_token(actor, target, now)


def create_reset_token(actor, target, now):
    discard_unused_tokens(target.id)
    code = token_urlsafe(32)
    db.session.add(
        PasswordResetToken(
            user_id=target.id,
            token_hash=token_hash(code),
            created_at=now,
            expires_at=now + RESET_LIFETIME,
        )
    )
    record_event(
        "password_reset_issued", "success", actor_id=actor.id, target_id=target.id
    )
    return code


def redeem_recovery(email, code, new_password, now):
    digest = token_hash(code)
    user_id = db.session.scalar(
        select(PasswordResetToken.user_id).where(
            PasswordResetToken.token_hash == digest
        )
    )
    if user_id is None:
        return None

    user = db.session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    token = db.session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == digest)
    )
    if (
        user is None
        or user.status != "active"
        or user.email != email
        or token is None
        or token.used_at is not None
        or not token.created_at <= now < token.expires_at
    ):
        return None

    token.used_at = now
    db.session.flush()
    replace_password(user, new_password)
    return user
