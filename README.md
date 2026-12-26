# OpenRole

[![CI](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml)

**Get notified when the companies you care about post a role that fits you.**

OpenRole is a small self-hosted service that watches the career pages of a fixed list of companies. Every few hours it collects their open roles, detects which ones are new, matches them against each user's filters and sends a short email with a link to each role.

| | |
|---|---|
| **Status** | MVP done, running on my home server (a mini PC) since v0.1.0 (November 2026) |
| **Scale** | 23 companies (31 career-page searches, some with a second search for internships), 4 users |
| **Notifications** | Email |
| **Learning project** | My first project in Python, and another round of the full lifecycle of a small system: requirements, design, implementation with tests, CI, a Docker image and running it myself |

**Contents:** [Problem](#the-problem) · [How it works](#how-it-works) · [Features](#features) · [Architecture](#architecture) · [Design decisions](#key-design-decisions) · [Tech stack](#tech-stack) · [Fair use](#fair-use) · [Run it yourself](#run-it-yourself) · [Roadmap](ROADMAP.md)

## The problem

- Job portals are noisy.
- The companies you actually want to work for often post new roles only on their own career pages.
- Checking ten career pages by hand every few days is tedious, and good roles for working students fill up quickly.

## How it works

| Step | What happens |
|---|---|
| 1. **Schedule** | A run starts every 3 hours (plus up to 10 minutes of random jitter). |
| 2. **Fetch** | Each company is fetched once per run, no matter how many users follow it. An adapter returns its open roles in one common format: ID, title, location, link. |
| 3. **Detect changes** | New roles are stored, vanished roles are marked as removed. A role that comes back after at least three days is reported again; shorter gaps (e.g. from unstable paging) are ignored. |
| 4. **Match** | Open roles are checked against each user's filters (keywords in the title, location). |
| 5. **Notify** | Matches go into an outbox per user. One email per user and run; nothing is lost and nothing is sent twice. |

An email looks like this (example roles):

```
Subject: OpenRole: 2 new role(s)

OpenRole: Found 2 new role(s):

adesso
Werkstudent (m/w/d) Software Engineering Java
https://jobs.adesso-group.com/…

Rohde & Schwarz
Werkstudent Cloud Platform (w/m/d)
https://www.rohde-schwarz.com/…
```

## Features

**Collecting roles**

| Feature | Details |
|---|---|
| Two adapters, configured in YAML | `html` reads any career page with CSS selectors (optional regex, pagination, result limits, fixed location); `sitemap` reads SAP SuccessFactors job sitemaps. |
| Browser rendering | For pages that load their roles with JavaScript: `render: browser` opens the page in headless Chromium, dismisses a cookie banner and clicks through "load more" or "next page" buttons ([syntax](docs/phases/3.%20Draft.md#browser-rendering-render-browser)). |
| Polite fetching | `robots.txt` checked per site, a delay per company (e.g. `Crawl-delay`), retries with backoff on network errors and 5xx, a user agent that names the project. |
| Health status per company | Zero roles or a probably truncated list mark a run as *suspicious* instead of silently deleting roles; errors are recorded per company. |

**Matching and notifying**

| Feature | Details |
|---|---|
| Change detection | Per company, including roles that disappear and come back. |
| Keyword matcher | Per user: any title keyword, plus any keyword of a second list, plus any location. Ignores case, umlauts and hyphens. |
| Email via an outbox | With retry; failed sends stay pending and go out with the next run. |

**Web UI and CLI**

| Feature | Details |
|---|---|
| Dashboard | Key numbers, every run with its per-company status and the roles that appeared or vanished, all results with search and filters, company status. |
| Job analytics | The most common title words across stored roles and across a user's matches, for open or also removed roles. |
| Settings | Add, edit and remove users (name, email, followed companies, filters) with a live preview of matching roles. Saved to `config.yaml` and applied from the next run without a restart. Companies are still added in `config.yaml`. |
| CLI | Fetch and list one company without sending emails, run once, or run as a service. |

## Architecture

Everything runs in one process:

```
scheduler ──► adapters ──► Fetcher (polite) ──► detector ──► SQLite
                                                               │
            email notifier ◄── outbox (matches per user) ◄─────┘
web UI ── reads the same database
```

<table>
  <tr>
    <td align="center"><a href="docs/diagrams/architecture-component.svg"><img src="docs/diagrams/architecture-component.svg" width="240" alt="Component overview"></a><br>Component overview<br><sub><a href="docs/diagrams/architecture-component.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/run-sequence.svg"><img src="docs/diagrams/run-sequence.svg" width="240" alt="One run"></a><br>Sequence – one run<br><sub><a href="docs/diagrams/run-sequence.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/adapters-class.svg"><img src="docs/diagrams/adapters-class.svg" width="240" alt="Adapters"></a><br>Adapters and fetching<br><sub><a href="docs/diagrams/adapters-class.puml">source</a></sub></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/diagrams/pipeline-class.svg"><img src="docs/diagrams/pipeline-class.svg" width="240" alt="Pipeline"></a><br>Pipeline, matching, notification<br><sub><a href="docs/diagrams/pipeline-class.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/database-er.svg"><img src="docs/diagrams/database-er.svg" width="240" alt="Database schema"></a><br>Database schema (ER)<br><sub><a href="docs/diagrams/database-er.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/docker-deployment.svg"><img src="docs/diagrams/docker-deployment.svg" width="240" alt="Deployment"></a><br>Deployment<br><sub><a href="docs/diagrams/docker-deployment.puml">source</a></sub></td>
  </tr>
</table>

Click a diagram to open it in full size. Overview of all diagrams: [docs/diagrams/README.md](docs/diagrams/README.md).

### Key design decisions

| Decision | Why |
|---|---|
| **Adapters per source type, not per company** | One configurable `html` adapter covers custom career pages; companies on the same system (e.g. SuccessFactors) share an adapter. Adding a company usually means adding YAML, not code. |
| **No LLM** | Titles, locations and links are extracted with plain, deterministic code. |
| **Outbox instead of a message broker** | Pending notifications are rows in SQLite: reliable delivery per user without extra infrastructure. |
| **Suspicious beats silent** | Zero roles or a full result page usually mean broken selectors or a truncated list. Such runs keep existing roles instead of marking them as removed, and show up in the web UI. |
| **One container, one volume** | Scheduler, pipeline, notifier and web UI share one process; configuration and database live in `/data`. |
| **Prebuilt images** | The server pulls a versioned image from GHCR instead of building from source, as in [MediaSystem](https://github.com/enessosa/MediaSystem). |
| **Server-rendered web UI** | FastAPI renders Jinja2 templates with one hand-written stylesheet (light and dark): no frontend project, no JSON API, no build step. |

The design was written down before the code, phase by phase:

| Phase | Document |
|---|---|
| 1 | [Requirements](docs/phases/1.%20Requirements.md) |
| 2 | [Specification](docs/phases/2.%20Specification.md) |
| 3 | [Draft](docs/phases/3.%20Draft.md) |
| 4 | [Implementation](docs/phases/4.%20Implementation.md) |
| 5 | [Tests](docs/phases/5.Test%20Integration.md) |
| 6 | [Hosting](docs/phases/6.%20Hosting.md) |

## Tech stack

| Area | Technology |
|---|---|
| Language | Python 3.14, uv |
| HTTP and parsing | httpx, selectolax (HTML), Playwright + headless Chromium (JavaScript pages), standard library (XML, robots.txt) |
| Models and config | Pydantic, pydantic-settings, YAML |
| Database | SQLite, SQLAlchemy 2, Alembic migrations |
| Scheduling | APScheduler |
| Web UI | FastAPI, Jinja2, plain CSS (no build step) |
| CLI | Typer |
| Tests and quality | pytest, respx, Ruff |
| CI/CD | GitHub Actions (lint, tests, Docker build, deploy), images on GitHub Container Registry |
| Deployment | Docker, Docker Compose, self-hosted runner on the home server |

## Project structure

| Path | Content |
|---|---|
| `core/` | The service (Python package `openrole`) |
| `core/src/openrole/` | Adapters, pipeline, detector, matcher, outbox, notifiers, db, web UI, CLI |
| `core/tests/` | pytest suite with HTML/XML fixtures of the real pages (invented roles) |
| `core/Dockerfile` | Image; `compose.yaml` (local build), `compose.prod.yaml` (prebuilt image) |
| `docs/phases/` | Requirements, specification, draft, implementation, tests, hosting |
| `docs/diagrams/` | PlantUML sources and rendered diagrams |
| `.github/workflows/` | CI, image publishing and deploy |

## Fair use

OpenRole only reads public career pages and is meant for personal use.

| Rule | |
|---|---|
| Prefer feeds | Official job feeds and APIs of applicant tracking systems over HTML pages. |
| Ask first | Respect `robots.txt` and each site's terms of use before adding a company. |
| Fetch rarely | Every few hours, with an honest, descriptive user agent. |
| No bypassing | Never bypass logins, captchas or blocks. If a site blocks access, it is removed. |
| No republishing | This repository contains code, not data; test fixtures copy only the page structure, the roles in them are invented. |
| No personal data | No recruiter names or contact details are stored. |
| No job portals | LinkedIn, Indeed, StepStone and the like are out of scope. |

## Run it yourself

All commands run in `core/`. Configuration lives in two files that are never committed:

```bash
cp config.example.yaml config.yaml   # companies, users, filters
cp .env.example .env                 # SMTP settings (e.g. a Gmail account with an app password)
```

### Configuration

Companies, users and filters live in `config.yaml` ([full example](core/config.example.yaml)). Secrets (SMTP credentials) come from environment variables or `.env`, never from the config file.

```yaml
companies:
  - id: adesso
    name: adesso
    source: html
    url: https://jobs.adesso-group.com/search/?q=Werkstudent&locationsearch=M%C3%BCnchen
    item: tr.data-row
    fields:
      source_id: { selector: a.jobTitle-link, attr: href, pattern: '/(\d+)/?$' }
      title: { selector: a.jobTitle-link }
      url: { selector: a.jobTitle-link, attr: href }
    fixed_location: München   # the search already filters by location
    max_results: 25

  - id: man
    name: MAN Truck & Bus
    source: sitemap
    url: https://jobs.man.eu/sitemap.xml

users:
  - id: user-a
    name: User A
    email: user-a@example.com
    companies: [adesso, man]
    filters:
      title_any: [Werkstudent, Working Student, Praktik]
      title_also_any: [Software, Cloud, DevOps, Java]
      location_any: [München, Munich]
```

### Run locally

Prerequisite: [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run openrole fetch adesso    # fetch one company, store and print its roles (no email)
uv run openrole run --once      # one run: fetch all, match, send emails
uv run openrole run             # service: a run every 3 hours + web UI on http://localhost:6767
```

### Run with Docker

```bash
mkdir -p data && cp config.yaml data/
docker compose up -d --build
docker compose logs -f
```

The first run starts right away and sends all currently open matching roles.

### Deploy on a server

Every published GitHub release (tag `v*`) is built by GitHub Actions and published as `ghcr.io/enessosa/openrole` (`amd64`). A self-hosted runner on the home server then backs up the database and starts the new image automatically. Without a runner, the server only needs `compose.prod.yaml`, a `.env` and `data/config.yaml`; nothing is built there:

```bash
docker compose -f compose.prod.yaml up -d                                         # start
docker compose -f compose.prod.yaml pull && docker compose -f compose.prod.yaml up -d   # update
```

Step-by-step setup, backups and updates: [core/README.md](core/README.md#deploy-on-the-nas). The web UI has no login: keep it inside your home network and use a VPN from outside, no port forwarding.

### Running the checks

```bash
uv run playwright install chromium   # once, for the browser tests (skipped without it)
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## License

[MIT](LICENSE) © 2026 Enes Sadi
