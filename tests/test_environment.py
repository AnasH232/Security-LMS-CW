from sqlalchemy import text

from app import db


def test_app_connects_to_the_dedicated_postgresql_database(app):
    with app.app_context(), db.engine.connect() as connection:
        database_name = connection.scalar(text("SELECT current_database()"))

    assert database_name == "securelms_test"


def test_upload_directory_is_temporary_and_private(app, tmp_path):
    upload_dir = app.config["UPLOAD_DIR"]

    assert upload_dir.parent == tmp_path
    assert upload_dir.is_dir()
    assert upload_dir.stat().st_mode & 0o777 == 0o700


def test_post_route_requires_csrf_token(app, client):
    app.add_url_rule("/test-form", view_func=lambda: "", methods=["POST"])

    response = client.post("/test-form")

    assert response.status_code == 400
    assert b"The CSRF token is missing." in response.data
