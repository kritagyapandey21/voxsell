"""Password hashing with stdlib PBKDF2 (no extra dependency to explain).

Stored format: pbkdf2_sha256$<iterations>$<salt>$<hex digest>
Keeping the iteration count in the hash lets us raise it later without
invalidating existing passwords.
"""
import hashlib
import hmac
import secrets

_ITERATIONS = 600_000  # OWASP recommendation for PBKDF2-HMAC-SHA256


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _ITERATIONS).hex()
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    _, iterations, salt, digest = stored.split("$")
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations)).hex()
    return hmac.compare_digest(candidate, digest)  # constant-time compare
