# openrole (core)

The OpenRole service. See the [project README](../README.md) for what it does and how it's built.

```bash
uv sync                          # install dependencies
cp config.example.yaml config.yaml   # companies, users, filters (gitignored)
cp .env.example .env             # SMTP settings (gitignored)

uv run openrole fetch mtu        # fetch one company, store and print its roles (no email)
uv run openrole list mtu         # stored open roles of one company
uv run openrole run --once       # one run: fetch all, match, send emails
uv run openrole run              # service: a run every 3 hours + web UI on :8000

uv run pytest                    # tests
uv run ruff format . && uv run ruff check --fix .   # format and lint
```
