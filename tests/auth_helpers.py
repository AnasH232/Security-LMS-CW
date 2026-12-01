import re


def csrf(response):
    match = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', response.data)
    assert match is not None
    return match[1].decode()


def sign_in(client, email, password, **request_options):
    form = client.get("/login", **request_options)
    assert form.status_code == 200
    return client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf(form)},
        **request_options,
    )
