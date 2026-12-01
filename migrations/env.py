from logging.config import fileConfig

from alembic import context
from flask import current_app
from flask_session.defaults import Defaults
from flask_session.sqlalchemy.sqlalchemy import create_session_model
from flask_sqlalchemy import SQLAlchemy

fileConfig(context.config.config_file_name)
migration = current_app.extensions["migrate"]
db = migration.db


def target_metadata():
    if Defaults.SESSION_SQLALCHEMY_TABLE in db.metadata.tables:
        return db.metadata

    session_db = SQLAlchemy()
    create_session_model(session_db, Defaults.SESSION_SQLALCHEMY_TABLE)
    return [db.metadata, session_db.metadata]


if context.is_offline_mode():
    context.configure(
        dialect_name=db.engine.dialect.name,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    with db.engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata(),
            **migration.configure_args,
        )
        with context.begin_transaction():
            context.run_migrations()
