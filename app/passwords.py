from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe(32))
PASSWORD_ERROR = "Use 12 to 256 characters, including some non-whitespace text."


def valid_password(password):
    return 12 <= len(password) <= 256 and bool(password.strip())


def matches_password(user, password):
    stored_hash = user.password_hash if user is not None else dummy_hash
    try:
        return hasher.verify(stored_hash, password) and user is not None
    except (InvalidHashError, VerificationError):
        return False
