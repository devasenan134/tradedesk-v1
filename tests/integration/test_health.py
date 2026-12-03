from redis.exceptions import ConnectionError as RedisConnectionError


async def test_health_ok(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
    assert response.headers["X-Request-ID"]


async def test_health_reports_redis_failure(client, app):
    class DeadRedis:
        async def ping(self):
            raise RedisConnectionError("connection refused")

    app.state.redis = DeadRedis()
    response = await client.get("/health")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "ok", "redis": "error"}
