from datetime import UTC, datetime

from flask_session.base import ServerSideSessionInterface
from flask_session.defaults import Defaults
from flask_session.sqlalchemy import SqlAlchemySessionInterface
from flask_session.sqlalchemy.sqlalchemy import create_session_model
from sqlalchemy import update

from .models import db

session_model = create_session_model(db, Defaults.SESSION_SQLALCHEMY_TABLE)


class PostgreSQLSessions(SqlAlchemySessionInterface):
    def __init__(self, app):
        self.client = db
        self.sql_session_model = session_model
        # Alembic owns table creation.
        ServerSideSessionInterface.__init__(self, app, permanent=False)

    def open_session(self, app, request):
        session = super().open_session(app, request)
        supplied_id = request.cookies.get(self.get_cookie_name(app))
        session.loaded_sid = supplied_id if session.sid == supplied_id else None
        return session

    def _upsert_session(self, session_lifetime, session, store_id):
        if getattr(session, "loaded_sid", None) != session.sid:
            super()._upsert_session(session_lifetime, session, store_id)
            return

        now = datetime.now(UTC).replace(tzinfo=None)
        # A revoked session can no longer be saved.
        self.client.session.execute(
            update(self.sql_session_model)
            .where(
                self.sql_session_model.session_id == store_id,
                self.sql_session_model.expiry > now,
            )
            .values(data=self.serializer.encode(session), expiry=now + session_lifetime)
        )
        self.client.session.commit()
