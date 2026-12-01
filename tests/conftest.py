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
