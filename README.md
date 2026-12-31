# Deadline Radar 🎄

A personal agent that lives on a [Fly.io Sprite](https://fly.io/sprites) and
watches my deadlines so I don't have to. Built for
[Hack-mas 2026](https://fly.io/hackmas/).

## What it does

- **Remembers deadlines** in a JSON file on the Sprite's persistent disk —
  they survive sleeps, restarts, and checkpoints.
- **Writes a daily briefing** with countdowns in my timezone (Asia/Jakarta /
  WIB), flagging anything overdue or due within 48 hours as URGENT.
- **Checks my GitHub through a Sprites connector.** The GitHub token is
  stored in my Fly.io organization and attached by the Sprites gateway; it
  never enters the Sprite. The agent discovers the connector with
  `sprite-env connectors find github` and calls the gateway with no
  `Authorization` header.
- Serves a gloriously tacky holiday-sweater web UI (Ugliest Sweater energy)
  plus a JSON API.

## Run it

Python 3 standard library only — nothing to install.

```sh
python3 agent.py serve       # web UI + API on $PORT (default 8080)
python3 agent.py briefing    # print today's briefing and exit
```

Endpoints: `/` (UI), `/api/briefing`, `/api/reminders` (GET/POST), `/health`.

## Put it on a Sprite

```sh
fly auth signup                                   # or: fly auth login
fly sprites create --skip-console deadline-radar
# copy this folder into the Sprite, then inside the Sprite:
sprite-env service register http 8080 -- python3 agent.py serve
```

Then connect GitHub: Fly.io dashboard → your organization → **Connectors** →
**Add connection** → **GitHub**, approve OAuth, and grant the
`deadline-radar` Sprite access on the connector's Access Configuration card.
Make the Sprite URL public so the demo link opens for anyone.

If your Sprite is on Sprites 1, set `GITHUB_CONNECTOR_BASE` to the gateway
base URL shown on the connector detail page
(`https://api.sprites.dev/v1/gateway/github/<connection_id>`).

## Tests

```sh
python3 -m unittest discover -s tests -v
```
