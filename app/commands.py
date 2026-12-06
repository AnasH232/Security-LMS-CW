import re
import sys
from datetime import UTC, datetime

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

from .demo import read_credentials, seed_assessment_demo
from .models import db
from .passwords import PASSWORD_ERROR, valid_password
from .recovery import issue_recovery
from .seed import SeedError, bootstrap_admin, seed_demo, seed_roles


def prompt_password():
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if not valid_password(password):
        raise click.ClickException(PASSWORD_ERROR)
    return password


def run_setup(operation, *args):
    try:
        with db.session.begin():
            return operation(*args)
    except SeedError as error:
        raise click.ClickException(str(error)) from None
    except SQLAlchemyError:
        raise click.ClickException(
            "Database setup failed. Check the connection and migration."
        ) from None


@click.command("seed-roles", help="Install the five roles and their permissions.")
@with_appcontext
def seed_roles_command():
    run_setup(seed_roles)
    click.echo("Role and permission catalogue ready.")


@click.command("bootstrap-admin", help="Create the first System Administrator.")
@click.option("--university-id", required=True)
@click.option("--full-name", required=True)
@click.option("--email", required=True)
@with_appcontext
def bootstrap_admin_command(university_id, full_name, email):
    university_id = university_id.strip().upper()
    full_name = full_name.strip()
    email = email.strip().lower()
    if not re.fullmatch(
        r"[A-Z0-9][A-Z0-9-]{0,39}", university_id
    ) or university_id.startswith("DEMO-"):
        raise click.ClickException(
            "Enter a valid university ID outside the reserved DEMO- prefix."
        )
    if not 1 <= len(full_name) <= 150:
        raise click.ClickException("Enter a full name of 1 to 150 characters.")
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise click.ClickException("Enter a valid university email address.")

    run_setup(bootstrap_admin, university_id, full_name, email, prompt_password())
    click.echo("First System Administrator created.")


@click.command(
    "seed-demo", help="Add fictional users and courses to a development database."
)
@with_appcontext
def seed_demo_command():
    if current_app.config["SECURELMS_MODE"] not in ("development", "testing"):
        raise click.ClickException(
            "Demo data can only be seeded in development or testing."
        )
    run_setup(seed_demo, prompt_password())
    click.echo("Fictional demo data ready.")


@click.command("seed-assessment-demo", help="Build the assessment demo in an empty database.")
@click.option("--credentials", type=click.Path(dir_okay=False), required=True)
@with_appcontext
def seed_assessment_demo_command(credentials):
    if current_app.config["SECURELMS_MODE"] not in ("development", "testing"):
        raise click.ClickException("Assessment data can only be seeded in development or testing.")
    try:
        seed_assessment_demo(read_credentials(credentials))
    except SeedError as error:
        raise click.ClickException(str(error)) from None
    except HTTPException:
        raise click.ClickException("Check that the private upload directory is ready.") from None
    except SQLAlchemyError:
        raise click.ClickException("Assessment setup failed. Check the database and migration.") from None
    click.echo("Assessment demo data ready.")


@click.command(
    "issue-password-reset",
    help="Issue a one-time recovery code as a System Administrator.",
)
@click.option("--system-id", required=True)
@click.option("--user-id", required=True)
@with_appcontext
def issue_reset_command(system_id, user_id):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise click.ClickException(
            "Use a private interactive terminal to issue a recovery code."
        )
    system_id, user_id = system_id.strip().upper(), user_id.strip().upper()
    if not all(
        re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,39}", value)
        for value in (system_id, user_id)
    ):
        raise click.ClickException("Enter valid university IDs.")

    password = click.prompt("Your administrator password", hide_input=True)
    if not valid_password(password):
        raise click.ClickException("Unable to issue a recovery code.")
    code = run_setup(issue_recovery, system_id, user_id, password, datetime.now(UTC))
    if code is None:
        raise click.ClickException("Unable to issue a recovery code.")
    click.echo("Share the code privately with the account holder for /account/reset.")
    click.echo(code)
