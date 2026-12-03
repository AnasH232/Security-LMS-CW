from datetime import UTC, datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    session,
    url_for,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .audit import record_event
from .auth import now_seconds
from .forms import AccountRoleForm, AccountStatusForm, AdminPasswordForm, NewAccountForm
from .models import Department, Role, User, UserRole, db
from .passwords import hasher, matches_password
from .permissions import (
    current_user,
    deny_access,
    has_permission,
    login_required,
    record_id,
)
from .recovery import create_reset_token, discard_unused_tokens

system_admin = Blueprint("system_admin", __name__, url_prefix="/admin")


def require_sys(permission):
    if not has_permission(current_user(), permission, role_code="SYS"):
        deny_access("user", status=403)


def user_record(raw_id):
    user_id = record_id(raw_id)
    target = db.session.get(User, user_id) if user_id else None
    if target is None:
        deny_access("user", user_id)
    return target


def confirm_admin(form, permission, target=None):
    actor_id = current_user().id
    target_id = target.id if target is not None else None
    if target is not None:
        # Serialize changes that could remove the last active SYS.
        db.session.execute(select(Role.id).where(Role.code == "SYS").with_for_update())
    users = {
        user.id: user
        for user in db.session.scalars(
            select(User)
            .where(User.id.in_((actor_id, target_id)))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    actor = users[actor_id]
    if actor.session_version != session.get("session_version") or not has_permission(
        actor, permission, role_code="SYS"
    ):
        deny_access("user", target_id, status=403)
    if not matches_password(actor, form.current_password.data):
        record_event(
            "admin_reauthentication", "denied", actor_id=actor_id, target_id=target_id
        )
        db.session.commit()
        form.current_password.errors.append("Check your current password.")
        return False
    return True


def last_active_sys(target):
    if target.status != "active":
        return False
    active_sys = set(
        db.session.scalars(
            select(User.id)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.status == "active", Role.code == "SYS")
        )
    )
    return active_sys == {target.id}


def save_account_change(target, event_type, details=None):
    try:
        db.session.flush()
        record_event(
            event_type,
            "success",
            actor_id=current_user().id,
            target_id=target.id,
            details=details,
        )
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        if error.orig.diag.constraint_name in (
            "users_email_key",
            "users_university_id_key",
        ):
            return False
        current_app.logger.warning("Account change could not be saved.")
        abort(503)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning("Account change could not be saved.")
        abort(503)
    return True


def invalidate_access(target):
    target.session_version += 1
    discard_unused_tokens(target.id)


@system_admin.get("/users")
@login_required
def users():
    require_sys("user.manage")
    rows = db.session.scalars(select(User).order_by(User.university_id)).all()
    return render_template(
        "admin_users.html",
        users=rows,
        show_roles=has_permission(current_user(), "role.manage", role_code="SYS"),
    )


@system_admin.route("/users/new", methods=["GET", "POST"])
@login_required
def new_user():
    require_sys("user.manage")
    form = NewAccountForm()
    error = None
    if form.validate_on_submit() and confirm_admin(form, "user.manage"):
        target = User(
            university_id=form.university_id.data,
            full_name=form.full_name.data,
            email=form.email.data,
            password_hash=hasher.hash(form.initial_password.data),
        )
        db.session.add(target)
        if save_account_change(target, "user_created"):
            return redirect(url_for("system_admin.users"), code=303)
        error = "That university ID or email is already in use."
    return render_template(
        "admin_form.html", title="Create account", form=form, error=error
    ), (409 if error else 400 if form.errors else 200)


@system_admin.route("/users/<user_id>/status", methods=["GET", "POST"])
@login_required
def status(user_id):
    require_sys("user.manage")
    target = user_record(user_id)
    form = AccountStatusForm(obj=target)
    error = None
    if form.validate_on_submit() and confirm_admin(form, "user.manage", target):
        old = target.status
        if old != form.status.data:
            if form.status.data == "disabled" and last_active_sys(target):
                error = "The last active System Administrator must stay enabled."
            else:
                target.status = form.status.data
                invalidate_access(target)
                save_account_change(
                    target,
                    "user_status_changed",
                    {
                        "previous_status": old,
                        "new_status": target.status,
                    },
                )
        if error is None:
            return redirect(url_for("system_admin.users"), code=303)
    return render_template(
        "admin_form.html",
        title="Account status",
        form=form,
        error=error,
        target=target,
        reset_form=AdminPasswordForm(),
    ), (409 if error else 400 if form.errors else 200)


@system_admin.route("/users/<user_id>/roles", methods=["GET", "POST"])
@login_required
def roles(user_id):
    require_sys("role.manage")
    target = user_record(user_id)
    form = AccountRoleForm()
    form.role_id.choices = [
        (number, name)
        for number, name in db.session.execute(
            select(Role.id, Role.name).order_by(Role.name)
        )
    ]
    form.department_id.choices = [(0, "No department")] + [
        (number, name)
        for number, name in db.session.execute(
            select(Department.id, Department.name).order_by(Department.name)
        )
    ]
    error = None
    status_code = 200
    if form.validate_on_submit() and confirm_admin(form, "role.manage", target):
        role = db.session.get(Role, form.role_id.data)
        department_id = form.department_id.data or None
        if (role.code == "DAD") != (department_id is not None):
            error, status_code = (
                "Only a Department Administrator needs a department.",
                400,
            )
        else:
            grant = db.session.scalar(
                select(UserRole).where(
                    UserRole.user_id == target.id,
                    UserRole.role_id == role.id,
                    UserRole.department_id == department_id,
                )
            )
            if (
                form.action.data == "revoke"
                and grant is not None
                and role.code == "SYS"
                and last_active_sys(target)
            ):
                error, status_code = (
                    "The last active System Administrator must keep the role.",
                    409,
                )
            elif (form.action.data == "grant") == (grant is not None):
                error, status_code = "That role is already in the requested state.", 409
            else:
                granting = form.action.data == "grant"
                if granting:
                    db.session.add(
                        UserRole(
                            user_id=target.id,
                            role_id=role.id,
                            department_id=department_id,
                            assigned_by=current_user().id,
                        )
                    )
                else:
                    db.session.delete(grant)
                invalidate_access(target)
                save_account_change(
                    target,
                    "role_granted" if granting else "role_revoked",
                    {"role": role.code, "department_id": department_id},
                )
                return redirect(
                    url_for("system_admin.roles", user_id=target.id), code=303
                )
    if form.errors:
        status_code = 400
    assignments = db.session.execute(
        select(Role.name, Department.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .outerjoin(Department, Department.id == UserRole.department_id)
        .where(UserRole.user_id == target.id)
        .order_by(Role.name, Department.name)
    ).all()
    return render_template(
        "admin_form.html",
        title="Manage roles",
        form=form,
        error=error,
        target=target,
        assignments=assignments,
    ), status_code


@system_admin.post("/users/<user_id>/reset-password")
@login_required
def reset_password(user_id):
    require_sys("user.manage")
    target = user_record(user_id)
    form = AdminPasswordForm()
    if not form.validate_on_submit() or not confirm_admin(form, "user.manage", target):
        return render_template(
            "admin_form.html", title="Issue recovery code", target=target, form=form
        ), 400
    if target.status != "active":
        record_event(
            "password_reset_issued",
            "denied",
            actor_id=current_user().id,
            target_id=target.id,
        )
        db.session.commit()
        abort(409, "Enable the account before issuing a recovery code.")

    code = create_reset_token(
        current_user(), target, datetime.fromtimestamp(now_seconds(), UTC)
    )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning("Could not issue a recovery code.")
        abort(503)
    return render_template("admin_reset_code.html", code=code)
