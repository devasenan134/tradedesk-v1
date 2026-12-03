#!/bin/sh
# Apply database migrations, then start the API. Extra arguments are passed to uvicorn.
set -e

alembic upgrade head

exec uvicorn app.asgi:app \
    --host 0.0.0.0 \
    --port 8000 \
    --proxy-headers \
    --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
    --no-server-header \
    "$@"
