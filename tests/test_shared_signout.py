from auth_helpers import csrf, sign_in


def test_sign_out_from_course_page(academic_data):
    app, password, _, courses, _, _ = academic_data
    browser = app.test_client()

    assert b"Sign out" not in browser.get("/login").data
    assert sign_in(browser, "stu-a@securelms.example.test", password).status_code == 303
    course = f"/courses/{courses['DEMO101']}"
    page = browser.get(course)
    assert page.status_code == 200 and b'action="/logout"' in page.data
    assert browser.get("/dashboard").data.count(b"Sign out") == 1
    assert browser.post("/logout").status_code == 400
    assert browser.get("/logout").status_code == 405

    assert browser.post("/logout", data={"csrf_token": csrf(page)}).status_code == 303
    assert browser.get(course).location == "/login"
