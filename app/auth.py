from datetime import UTC, datetime
from time import time

from flask import Blueprint, current_app, g, redirect, render_template, session, url_for
from sqlalchemy import select

from .audit import record_event
from .forms import ChangePasswordForm, LoginForm, ResetPasswordForm
from .models import Role, User, UserRole, db
from .passwords import matches_password
from .permissions import (
    can_list_courses,
    department_ids,
    has_permission,
    login_required,
)
from .rate_limit import account_bucket, limiter
from .recovery import redeem_recovery, replace_password

auth = Blueprint("auth", __name__)
LOGIN_ERROR = "The email or password is incorrect."
IDLE_SECONDS = 30 * 60
ABSOLUTE_SECONDS = 8 * 60 * 60


def now_seconds():
    return current_app.config.get("AUTH_CLOCK", time)()


@auth.before_app_request
def load_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return

    now = now_seconds()
    user = db.session.get(User, user_id)
    if (
        user is None
        or user.status != "active"
        or user.session_version != session.get("session_version")
        or now - session.get("authenticated_at", 0) >= ABSOLUTE_SECONDS
        or now - session.get("last_activity_at", 0) >= IDLE_SECONDS
    ):
        record_event("session_revoked", "denied", target_id=user.id if user else None)
        db.session.commit()
        session.clear()
        return

    session["last_activity_at"] = now
    g.user = user


@auth.route("/login", methods=["GET", "POST"])
@limiter.limit("20 per minute", methods=["POST"])
@limiter.limit("5 per minute", methods=["POST"], key_func=account_bucket)
def login():
    if g.user is not None:
        return redirect(url_for("auth.dashboard"))

    form = LoginForm()
    error = None
    if form.is_submitted():
        user = None
        accepted = False
        if form.validate():
            user = db.session.scalar(
                select(User).where(User.email == form.email.data.strip().lower())
            )
            password_matches = matches_password(user, form.password.data)
            accepted = user is not None and user.status == "active" and password_matches

        if accepted:
            user_id, version = user.id, user.session_version
            record_event("login", "success", actor_id=user_id)
            db.session.commit()
            session.clear()
            now = now_seconds()
            session.update(
                user_id=user_id,
                session_version=version,
                authenticated_at=now,
                last_activity_at=now,
            )
            session.permanent = True
            current_app.session_interface.regenerate(session)
            return redirect(url_for("auth.dashboard"), code=303)

        record_event("login", "denied")
        db.session.commit()
        error = LOGIN_ERROR

    return render_template("login.html", form=form, error=error), 401 if error else 200


@auth.errorhandler(429)
def too_many_attempts(error):
    record_event("rate_limit", "denied")
    db.session.commit()
    return render_template("rate_limit.html"), 429


@auth.get("/dashboard")
@login_required
def dashboard():
    roles = db.session.scalars(
        select(Role.name)
        .join(UserRole)
        .where(UserRole.user_id == g.user.id)
        .distinct()
        .order_by(Role.name)
    ).all()
    return render_template(
        "dashboard.html",
        roles=roles,
        show_courses=can_list_courses(g.user),
        show_audit=has_permission(g.user, "audit.read", role_code="SEC"),
        show_health=has_permission(g.user, "health.read"),
        show_admin=has_permission(g.user, "user.manage", role_code="SYS"),
        show_grades=has_permission(g.user, "grade.read", role_code="STU"),
        show_department=bool(department_ids(g.user, "course.read")),
    )


@auth.post("/logout")
def logout():
    if g.user is not None:
        record_event("logout", "success", actor_id=g.user.id)
        db.session.commit()
    session.clear()
    return redirect(url_for("auth.login"), code=303)


@auth.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    error = None
    if form.validate_on_submit():
        user = db.session.scalar(
            select(User)
            .where(User.id == g.user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            user.status != "active"
            or user.session_version != session["session_version"]
            or not matches_password(user, form.current_password.data)
        ):
            error = "Unable to change your password. Check your current password."
            record_event("password_change", "denied", actor_id=user.id)
            db.session.commit()
        else:
            replace_password(user, form.new_password.data)
            record_event("password_change", "success", actor_id=user.id)
            db.session.commit()
            session.clear()
            return redirect(url_for("auth.login"), code=303)

    return render_template(
        "change_password.html", form=form, error=error
    ), 400 if error or form.errors else 200


@auth.route("/account/reset", methods=["GET", "POST"])
@limiter.limit("20 per minute", methods=["POST"])
@limiter.limit("5 per minute", methods=["POST"], key_func=account_bucket)
def reset_password():
    form = ResetPasswordForm()
    error = None
    if form.validate_on_submit():
        user = redeem_recovery(
            form.email.data.strip().lower(),
            form.code.data.strip(),
            form.new_password.data,
            datetime.fromtimestamp(now_seconds(), UTC),
        )
        if user is not None:
            record_event("password_reset", "success", target_id=user.id)
            db.session.commit()
            session.clear()
            return redirect(url_for("auth.login"), code=303)
        record_event("password_reset", "denied")
        db.session.commit()
        error = "The email or code is incorrect or the code has expired."

    return render_template(
        "reset_password.html", form=form, error=error
    ), 400 if error or form.errors else 200
