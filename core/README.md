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

## Deploy on the NAS

Every release is published as a prebuilt image on the GitHub Container Registry
(`ghcr.io/enessosa/openrole`, `amd64`), so the NAS needs no source code.

**Release** (on the Mac): bump `version` in `pyproject.toml`, commit, then
publish a GitHub release with the tag `v0.1.0` (`gh release create v0.1.0 --generate-notes`). The workflow
`docker-publish.yml` runs lint and tests, pushes the image (`0.1.0` and `latest`) and deploys it to the home server
via the self-hosted runner (`/srv/openrole`). It can also be started manually under *Actions → Docker Publish → Run workflow*.
Once after the first release: on GitHub under *Packages → openrole → Package settings*, set the visibility to
**Public**, otherwise the NAS needs `docker login ghcr.io`.

**First setup** (via SSH on the NAS; Docker commands may need `sudo`):

```bash
mkdir -p /volume1/docker/openrole/data && cd /volume1/docker/openrole
curl -L -o compose.prod.yaml https://raw.githubusercontent.com/enessosa/OpenRole/main/core/compose.prod.yaml
curl -L -o .env https://raw.githubusercontent.com/enessosa/OpenRole/main/core/.env.example
nano .env                    # SMTP settings (Gmail account, app password)
nano data/config.yaml        # companies, users, filters (copy of the local config.yaml)
sudo chown -R 1000 data      # the container runs as uid 1000
docker compose -f compose.prod.yaml up -d
```

The first run starts right away and sends all currently open matching roles. Web UI: `http://<nas-ip>:6767`.

**Update:** `docker compose -f compose.prod.yaml pull && docker compose -f compose.prod.yaml up -d`
(stay on a version with `OPENROLE_VERSION=0.1.0` in `.env`). **Backup:** copy `data/`.
**Access from outside:** VPN only, no port forwarding (the web UI has no login, and its Settings page can change users and filters).

Users and filters can also be changed in the web UI (Settings). It rewrites `config.yaml` (comments are not kept; the previous file is saved as `config.yaml.bak`; manual edits made while the service runs are kept, and an invalid file is never overwritten), so the container needs write access to `data/`.
