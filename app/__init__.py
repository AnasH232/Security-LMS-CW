import os

from flask import Flask, abort, render_template, request
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

from .config import configure_app

db = SQLAlchemy()
csrf = CSRFProtect()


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
    csrf.init_app(app)
    return app
