import jwt
import pytest

from app.models import Role
from app.security import create_access_token, decode_access_token, hash_password, verify_password

SECRET = "unit-test-secret-value-at-least-32-bytes"


def test_password_hash_round_trip():
    hashed = hash_password("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert verify_password("s3cret-pass", hashed)
    assert not verify_password("wrong-pass", hashed)


def test_token_round_trip():
    token = create_access_token(
        username="alice", role=Role.TRADER, secret=SECRET, algorithm="HS256", expires_minutes=5
    )
    claims = decode_access_token(token, secret=SECRET, algorithm="HS256")
    assert claims["sub"] == "alice"
    assert claims["role"] == "trader"


def test_expired_token_is_rejected():
    token = create_access_token(
        username="alice", role=Role.TRADER, secret=SECRET, algorithm="HS256", expires_minutes=-1
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token, secret=SECRET, algorithm="HS256")


def test_token_signed_with_other_secret_is_rejected():
    token = create_access_token(
        username="alice",
        role=Role.TRADER,
        secret="another-secret-value-at-least-32-bytes",
        algorithm="HS256",
        expires_minutes=5,
    )
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token, secret=SECRET, algorithm="HS256")
