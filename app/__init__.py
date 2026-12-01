import os

from flask import Flask, abort, render_template, request
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from .commands import bootstrap_admin_command, seed_demo_command, seed_roles_command
from .config import configure_app
from .models import db

csrf = CSRFProtect()
migrate = Migrate(render_as_batch=False)


def create_app(environment=None):
    if environment is None:
        environment = os.environ.get("SECURELMS_ENV", "production")
        if environment == "testing":
            raise RuntimeError("Select the testing configuration explicitly.")

    app = Flask(__name__)
    configure_app(app, environment)

    @app.before_request
    def require_https():
        if environment == "production" and not request.is_secure:
            abort(400, "HTTPS is required.")

    @app.get("/")
    def home():
        return render_template("home.html")

    @app.errorhandler(404)
    def page_not_found(error):
        return render_template("404.html"), 404

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    app.cli.add_command(seed_roles_command)
    app.cli.add_command(bootstrap_admin_command)
    app.cli.add_command(seed_demo_command)
    return app
