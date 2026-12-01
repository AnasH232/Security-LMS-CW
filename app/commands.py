import re

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy.exc import SQLAlchemyError

from .models import db
from .seed import SeedError, bootstrap_admin, seed_demo, seed_roles


def prompt_password():
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if not 12 <= len(password) <= 256 or not password.strip():
        raise click.ClickException(
            "Enter a password of 12 to 256 characters with non-whitespace text."
        )
    return password


def run_setup(operation, *args):
    try:
        with db.session.begin():
            operation(*args)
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
