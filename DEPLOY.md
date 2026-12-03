# Deploying TradeDesk on a Linux home server

These steps run TradeDesk with Docker Compose on a Linux host that already has a reverse
proxy (nginx, Caddy, Traefik, …) terminating TLS. The API publishes its port on
`127.0.0.1` only, so the proxy is the only way in. No domain is configured anywhere in
this repo. You choose it in your proxy.

## 1. Prerequisites

- Docker Engine 24+ with the Compose plugin (`docker compose version`)
- git
- A reverse proxy on the same host, and a hostname that points at it

## 2. Get the code

```bash
sudo mkdir -p /opt/tradedesk && sudo chown "$USER" /opt/tradedesk
git clone <your-repo-url> /opt/tradedesk     # or copy the directory over with rsync/scp
cd /opt/tradedesk
```

## 3. Configure

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

| Variable            | Set to                                                                  |
|---------------------|-------------------------------------------------------------------------|
| `APP_ENV`           | `production`                                                            |
| `JWT_SECRET`        | output of `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `POSTGRES_PASSWORD` | output of `openssl rand -hex 24` (hex is URL-safe; see note)            |
| `POSTGRES_USER/DB`  | leave as `tradedesk` unless you have a reason                           |
| `API_PORT`          | optional. Host port for the API (default `8000`). Change it if 8000 is taken. |

`DATABASE_URL` and `REDIS_URL` in `.env` are ignored under Compose, because
`docker-compose.yml` builds them from the `POSTGRES_*` values and the service names.
Because the password goes into a URL, use a URL-safe value such as hex.

## 4. Build and start

```bash
docker compose up -d --build
docker compose ps            # all three services should become "healthy"
docker compose logs -f api   # JSON logs; Ctrl-C to stop following
```

When the API container starts it runs `alembic upgrade head`, then starts uvicorn. A
restart is safe because migrations that have already run are skipped.

Check it from the server:

```bash
curl -s http://127.0.0.1:8000/health
# {"status":"ok","checks":{"database":"ok","redis":"ok"}}
```

## 5. Seed demo data

```bash
# Optional: choose the demo passwords; otherwise random ones are printed.
docker compose exec -e DEMO_TRADER_PASSWORD='pick-one' -e DEMO_VIEWER_PASSWORD='pick-another' \
  api python -m scripts.seed
```

This creates `demo_trader` (trader) and `demo_viewer` (viewer) and books nine sample trades.
Running it again changes nothing. Save the printed passwords, because they aren't shown
again.

## 6. Point the reverse proxy at it

Forward your chosen hostname to `http://127.0.0.1:8000` (or your `API_PORT`). Pass the
usual forwarding headers. Uvicorn runs with `--proxy-headers`, so it honours
`X-Forwarded-For` and `X-Forwarded-Proto`.

nginx:

```nginx
location / {
    proxy_pass         http://127.0.0.1:8000;
    proxy_set_header   Host              $host;
    proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header   X-Forwarded-Proto $scheme;
    proxy_set_header   X-Request-ID      $request_id;
}
```

Caddy:

```
your.hostname.example {
    reverse_proxy 127.0.0.1:8000
}
```

If the proxy runs in Docker on the same host and can't reach the host's `127.0.0.1`, you
have two options. You can set `API_BIND_ADDRESS` in `.env` to the Docker bridge gateway
(often `172.17.0.1`). Or you can attach the `api` service to the proxy's Docker network
and forward to `http://api:8000`. Either way, don't bind to `0.0.0.0` unless a firewall
blocks port 8000 from outside.

Then open `https://<your hostname>/docs`.

## Operations

```bash
docker compose pull db redis && docker compose up -d --build   # update after git pull
docker compose restart api
docker compose down              # stop (data stays in named volumes)

# Backup / restore Postgres
docker compose exec -T db pg_dump -U tradedesk tradedesk | gzip > tradedesk-$(date +%F).sql.gz
gunzip -c tradedesk-YYYY-MM-DD.sql.gz | docker compose exec -T db psql -U tradedesk tradedesk
```

The data lives in the named volumes `pgdata` (Postgres) and `redisdata` (the price cache,
which is safe to lose). `docker compose down -v` deletes both, so use it only to wipe
everything.

All services use `restart: unless-stopped`, so they come back after a reboot once the
Docker daemon starts (`sudo systemctl enable docker`).
