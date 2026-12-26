# Deploy

Runs OpenRole on a server from the prebuilt image, without source code. Back to the [project README](../README.md).

| File | Purpose |
|---|---|
| [`compose.yaml`](compose.yaml) | Starts the image `ghcr.io/enessosa/openrole`, mounts `./data` as `/data` |
| [`.env.example`](.env.example) | SMTP settings and optional image version; copy to `.env` |

For a local build from source, use [`core/compose.yaml`](../core/compose.yaml) instead (see [core/README.md](../core/README.md#docker)).

## Release and automatic deploy

Every release is published as a prebuilt image on the GitHub Container Registry (`ghcr.io/enessosa/openrole`, `amd64`).

1. Bump `version` in `core/pyproject.toml` and commit.
2. Publish a GitHub release with a tag `v*`, e.g. `gh release create v0.1.8 --generate-notes`.
3. The workflow `docker-publish.yml` runs lint and tests, pushes the image (`0.1.8` and `latest`) and deploys it to the home server through a self-hosted runner: it backs up the database to `/srv/openrole/backups/`, pulls the image, restarts the container in `/srv/openrole` and waits for the health check.

The workflow can also be started by hand under *Actions → Docker Publish → Run workflow*.
Once after the first release: on GitHub under *Packages → openrole → Package settings*, set the visibility to **Public**, otherwise the server needs `docker login ghcr.io`.

## First setup on a server

Via SSH on the server (Docker commands may need `sudo`):

```bash
mkdir -p /srv/openrole/data && cd /srv/openrole
curl -L -o compose.yaml https://raw.githubusercontent.com/enessosa/OpenRole/main/deploy/compose.yaml
curl -L -o .env https://raw.githubusercontent.com/enessosa/OpenRole/main/deploy/.env.example
nano .env                    # SMTP settings (e.g. Gmail account with an app password)
nano data/config.yaml        # companies, users, filters (see core/config.example.yaml)
sudo chown -R 1000 data      # the container runs as uid 1000
docker compose up -d
```

The first run starts right away and sends all currently open matching roles. Web UI: `http://<server-ip>:6767`.

## Operations

- **Update by hand:** `docker compose pull && docker compose up -d`. Stay on a version with `OPENROLE_VERSION=0.1.7` in `.env`.
- **Backup:** copy `data/` (`config.yaml` and `openrole.db`).
- **Access from outside:** VPN only, no port forwarding. The web UI has no login, and its Settings page can change users and filters.
- **Settings in the web UI** rewrite `data/config.yaml`: comments are not kept, the previous file is saved as `config.yaml.bak`, manual edits made while the service runs are kept, and an invalid file is never overwritten. The container therefore needs write access to `data/`.
