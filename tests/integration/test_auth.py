from tests.conftest import auth_headers


async def test_register_returns_user_without_password(client):
    response = await client.post(
        "/auth/register", json={"username": "bob", "password": "longenough", "role": "trader"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["username"] == "bob"
    assert body["role"] == "trader"
    assert "password" not in body and "password_hash" not in body


async def test_duplicate_username_is_a_conflict(client):
    payload = {"username": "bob", "password": "longenough"}
    assert (await client.post("/auth/register", json=payload)).status_code == 201
    response = await client.post("/auth/register", json=payload)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_login_with_wrong_password_is_unauthorized(client):
    await auth_headers(client, "bob", "viewer")
    response = await client.post("/auth/token", data={"username": "bob", "password": "nope-nope"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_token_identifies_the_user(client, viewer):
    response = await client.get("/auth/me", headers=viewer)
    assert response.status_code == 200
    assert response.json()["username"] == "victor"


async def test_missing_or_bad_token_is_unauthorized(client):
    assert (await client.get("/auth/me")).status_code == 401
    response = await client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_validation_errors_use_the_standard_shape(client):
    response = await client.post("/auth/register", json={"username": "x"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert {tuple(d["loc"]) for d in error["details"]} >= {
        ("body", "username"),
        ("body", "password"),
    }
