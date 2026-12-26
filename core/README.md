# openrole (core)

The OpenRole service. See the [project README](../README.md) for what it does and how it's built.

```bash
uv sync                          # install dependencies
cp config.example.yaml config.yaml   # companies, users, filters (gitignored)
cp .env.example .env             # SMTP settings (gitignored)

uv run openrole fetch mtu        # fetch one company, store and print its roles (no email)
uv run openrole list mtu         # stored open roles of one company
uv run openrole run --once       # one run: fetch all, match, send emails
uv run openrole run              # service: a run every 3 hours + web UI on :6767

uv run pytest                    # tests
uv run ruff format . && uv run ruff check --fix .   # format and lint
```

## Docker

```bash
mkdir -p data && cp config.yaml data/   # the container reads /data/config.yaml and writes /data/openrole.db
docker compose up -d --build            # build and start (restarts automatically)
docker compose logs -f                  # logs
docker compose ps                       # status incl. health check
git pull && docker compose up -d --build   # update to a new version
```

SMTP settings come from `.env`; the paths are set by `compose.yaml`. The container runs as uid 1000:
on Linux, `data/` must be writable for that user (`sudo chown 1000 data` if not). Backup: copy `data/`.

## Deploy

Running the prebuilt image on a server (releases, automatic deploy, first setup, updates): [deploy/README.md](../deploy/README.md).
