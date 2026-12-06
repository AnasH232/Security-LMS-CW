import os

from flask import Flask, abort, g, redirect, render_template, request, url_for
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy.exc import SQLAlchemyError

from .auth import auth
from .commands import (
    bootstrap_admin_command,
    issue_reset_command,
    seed_assessment_demo_command,
    seed_demo_command,
    seed_roles_command,
)
from .config import MAX_FORM_BYTES, MAX_PDF_BYTES, configure_app
from .courses import courses
from .department import department
from .files import files
from .instructor import instructor
from .models import db
from .rate_limit import limiter, trust_loopback_proxy
from .security import security
from .session_store import PostgreSQLSessions
from .student import student
from .system_admin import system_admin

csrf = CSRFProtect()
migrate = Migrate(render_as_batch=False)


def create_app(environment=None):
    if environment is None:
        environment = os.environ.get("SECURELMS_ENV", "production")
        if environment == "testing":
            raise RuntimeError("Select the testing configuration explicitly.")

    app = Flask(__name__)
    configure_app(app, environment)
    if app.config["TRUST_LOOPBACK_PROXY"]:
        trust_loopback_proxy(app)

    @app.before_request
    def require_https():
        if environment == "production" and not request.is_secure:
            abort(400, "HTTPS is required.")

    @app.before_request
    def allow_pdf_upload():
        pdf_endpoints = ("instructor.add_material", "student.submit_assignment")
        if request.method == "POST" and request.endpoint in pdf_endpoints:
            request.max_content_length = MAX_PDF_BYTES + MAX_FORM_BYTES

    @app.get("/")
    def home():
        return redirect(url_for("auth.dashboard" if g.user else "auth.login"))

    @app.errorhandler(404)
    def page_not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(403)
    def forbidden(error):
        return render_template(
            "request_error.html",
            title="Access denied",
            message="You do not have access to this page.",
        ), 403

    @app.errorhandler(CSRFError)
    def invalid_form(error):
        return render_template(
            "request_error.html",
            title="Invalid form",
            message="Open the form again and resubmit it.",
        ), 400

    @app.errorhandler(500)
    def server_error(error):
        return render_template(
            "request_error.html",
            title="Server error",
            message="The request could not be completed.",
        ), 500

    @app.errorhandler(SQLAlchemyError)
    def database_error(error):
        db.session.rollback()
        app.logger.warning("Database request failed.")
        return server_error(error)[0], 503

    @app.after_request
    def protect_responses(response):
        if g.get("user") is not None or request.blueprint in ("auth", "files"):
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    db.init_app(app)
    migrate.init_app(app, db)
    app.session_interface = PostgreSQLSessions(app)
    csrf.init_app(app)
    limiter.init_app(app)
    app.register_blueprint(auth)
    app.register_blueprint(courses)
    app.register_blueprint(department)
    app.register_blueprint(instructor)
    app.register_blueprint(files)
    app.register_blueprint(student)
    app.register_blueprint(system_admin)
    app.register_blueprint(security)
    app.cli.add_command(seed_roles_command)
    app.cli.add_command(bootstrap_admin_command)
    app.cli.add_command(seed_demo_command)
    app.cli.add_command(seed_assessment_demo_command)
    app.cli.add_command(issue_reset_command)
    return app
