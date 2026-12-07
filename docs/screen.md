# Desk screen feed

`pplan.screen` is a small read-only HTTP service that lets a trusted device on the home network draw the parenting calendar, for example the Raspberry Pi desk screen in [ufiberry](https://github.com/ufian/ufiberry). It is optional and off the public path: the Telegram Mini App proxy never reaches it.

## Endpoint

```text
GET /screen/calendar?weeks=6
Authorization: Bearer <token>
```

Returns JSON for whole weeks that start on this week's Monday (`weeks` is 1-12, default 6):

- `today`, `timezone`, `weeks`, `handover_confirmed`;
- `parents` and `children` (ID to display name), and `parent_colors` (ID to `#rrggbb`);
- `days`: for each date, `before` and `after` mapping every child to a parent ID or `null` before the plan starts, so a handover day can show two colors, and `events`, the colors of special events on that date;
- `upcoming_events`: special events that overlap the next 20 days, each with `start`, `end`, `title` and `color`. Descriptions are never included.

`GET /health` returns `{"status": "ok"}` without a token and without family data. Every other path returns 404, and a missing or wrong token returns 401. Responses use `Cache-Control: no-store`; requests are not logged.

## Security

The token is a shared secret, and the feed uses plain HTTP, so use it only on a network you trust. Anyone who has the token and a route to the port can read assignments, parent and child names, and the titles of upcoming events. The service opens the database read-only and cannot change anything.

The container is read-only, runs as UID 1000 without capabilities, and mounts the configuration read-only. It must write to the database directory only because SQLite readers in WAL mode need the shared-memory file; the connection itself is `mode=ro` with `query_only`.

## NAS setup

```sh
cd /home/ufian/pplan
umask 077
openssl rand -hex 32 > secrets/screen_token
```

Add the Compose file and the NAS LAN address to the private `.env`. Without `PPLAN_SCREEN_BIND` the port is published on `127.0.0.1` only.

```dotenv
COMPOSE_FILE=compose.yaml:compose.dev.yaml:compose.miniapp.yaml:compose.google-service-account.yaml:compose.screen.yaml
PPLAN_SCREEN_BIND=192.168.1.99
```

Then run `docker compose up -d --no-deps screen`. Check it from another machine:

```sh
curl http://192.168.1.99:8090/health
curl -H "Authorization: Bearer $(cat secrets/screen_token)" 'http://192.168.1.99:8090/screen/calendar?weeks=2'
```

To rotate the token, write a new `secrets/screen_token`, run `docker compose up -d --force-recreate --no-deps screen`, and give the new value to the client. The service refuses tokens shorter than 32 characters. Port 8090 avoids the other service already using 8082 on the NAS.
