def test_home_page_and_stylesheet_are_available(client):
    response = client.get("/")
    stylesheet = client.get("/static/style.css")

    assert response.status_code == 200
    assert b"Learning Management System" in response.data
    assert b'/static/style.css' in response.data
    assert "Set-Cookie" not in response.headers
    assert stylesheet.status_code == 200
    assert stylesheet.mimetype == "text/css"


def test_unknown_page_has_a_safe_404(client):
    response = client.get("/unknown-test-page")

    assert response.status_code == 404
    assert b"Page not found" in response.data
    assert b"unknown-test-page" not in response.data
    assert b"Traceback" not in response.data


def test_home_page_rejects_post(client):
    assert client.post("/").status_code == 405
