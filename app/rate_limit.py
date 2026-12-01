import hmac

from flask import current_app, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix

limiter = Limiter(get_remote_address, storage_uri="memory://", headers_enabled=True)


def account_bucket():
    email = request.form.get("email", "").strip().lower()[:254]
    return hmac.digest(current_app.secret_key.encode(), email.encode(), "sha256").hex()


def trust_loopback_proxy(app):
    direct = app.wsgi_app
    proxied = ProxyFix(direct, x_for=1, x_proto=1)

    def dispatch(environ, start_response):
        backend = (
            proxied if environ.get("REMOTE_ADDR") in ("127.0.0.1", "::1") else direct
        )
        return backend(environ, start_response)

    app.wsgi_app = dispatch
