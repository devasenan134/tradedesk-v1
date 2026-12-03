from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.models import Role


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        # e.g. password longer than bcrypt's 72-byte limit: treat as a failed login.
        return False


def create_access_token(
    *, username: str, role: Role, secret: str, algorithm: str, expires_minutes: int
) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": username,
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(claims, secret, algorithm=algorithm)


def decode_access_token(token: str, *, secret: str, algorithm: str) -> dict:
    """Raises jwt.PyJWTError (including ExpiredSignatureError) if the token is invalid."""
    return jwt.decode(token, secret, algorithms=[algorithm], options={"require": ["sub", "exp"]})
