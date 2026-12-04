"""Anonymous sandbox sessions (ADR 36): no sign-in, the browser holds a secret token in a cookie.

The database stores only sha256(token). Whoever has the token owns the sandbox, like a password without a login;
a leaked database cannot be turned back into working cookies.
"""

import hashlib
import secrets

COOKIE_NAME = "orderdesk_sandbox"
TOKEN_BYTES = 32  # 256 bits of randomness
MAX_TOKEN_CHARS = 128  # anything longer is not one of our tokens: refuse it without a database query


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def looks_like_token(value: str | None) -> bool:
    return value is not None and 0 < len(value) <= MAX_TOKEN_CHARS
