import pytest

from app import create_app, db


@pytest.fixture
def app(tmp_path):
    application = create_app("testing")
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(mode=0o700)
    application.config["UPLOAD_DIR"] = upload_dir
    yield application

    with application.app_context():
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def schema_app(app, monkeypatch):
    from secrets import token_hex

    from sqlalchemy import text
    from sqlalchemy.schema import CreateSchema, DropSchema

    schema = f"test_{token_hex(8)}"
    with app.app_context(), db.engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")) == "securelms_test"
        test_url = db.engine.url.update_query_dict(
            {"options": f"-csearch_path={schema}"}
        )
        connection.execute(CreateSchema(schema))

    try:
        monkeypatch.setenv(
            "SECURELMS_TEST_DATABASE_URL",
            test_url.render_as_string(hide_password=False),
        )
        isolated_app = create_app("testing")
        try:
            yield isolated_app
        finally:
            with isolated_app.app_context():
                db.engine.dispose()
    finally:
        with app.app_context(), db.engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))


@pytest.fixture
def migrated_app(schema_app):
    result = schema_app.test_cli_runner().invoke(args=["db", "upgrade"])
    assert result.exit_code == 0, result.output
    return schema_app


@pytest.fixture
def auth_account(migrated_app):
    from secrets import token_urlsafe

    from app.models import UserRole
    from app.seed import create_user, seed_roles

    password = token_urlsafe(20)
    with migrated_app.app_context(), db.session.begin():
        roles = seed_roles()
        user = create_user("S-001", "Example Student", "student@example.test", password)
        db.session.add(UserRole(user_id=user.id, role_id=roles["STU"].id))
        return migrated_app, user.id, user.email, password
