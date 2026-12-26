# OpenRole

[![CI](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml)

**Get notified when the companies you care about post a role that fits you.**

OpenRole is a small self-hosted service that watches the career pages of a fixed list of companies. Every few hours it collects their open roles, detects which ones are new, matches them against each user's filters and sends a short email with a link to each role.

> **Status:** MVP done and running on my NAS since v0.1.0 (November 2026). Currently 23 companies (31 career-page searches, some with a second search for internships), four users, email notifications.

This is also a **learning project**: my first project in Python, and another round of practicing the full lifecycle of a small system – requirements, design, implementation with tests, CI, a Docker image and running it myself.

## The problem

Job portals are noisy, and the companies you actually want to work for often post new roles only on their own career pages. Checking ten career pages by hand every few days is tedious, and good roles for working students fill up quickly.

## What it does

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

1. **Schedule:** every 3 hours (plus up to 10 minutes of random jitter), a run starts.
2. **Fetch:** each company is fetched once per run, no matter how many users follow it. An adapter returns its open roles in one common format: ID, title, location, link.
3. **Detect changes:** new roles are stored; roles that disappear are marked as removed, and a role that comes back after at least three days is reported again (shorter gaps, e.g. from unstable paging, are ignored).
4. **Match:** open roles are checked against each user's filters (keywords in the title, location).
5. **Notify:** matches go into an outbox per user. One email per user and run; nothing is lost and nothing is sent twice.

## Features

- **Two adapters, configured in YAML:** `html` reads any career page with CSS selectors (optional regex, pagination, result limits, fixed location); `sitemap` reads SAP SuccessFactors job sitemaps.
- **Browser rendering** for career pages that load their roles with JavaScript: `render: browser` opens the page in headless Chromium, can dismiss a cookie banner and click through "load more" or "next page" buttons ([syntax](docs/phases/3.%20Draft.md#browser-rendering-render-browser)).
- **Polite fetching:** `robots.txt` is checked per site, a delay per company is respected (e.g. `Crawl-delay`), network errors and 5xx are retried with backoff, and the user agent names the project.
- **Change detection** per company, including roles that disappear and come back.
- **Keyword matcher** per user: any of the title keywords, plus any of a second keyword list, plus any of the locations. Case-, umlaut- and hyphen-insensitive.
- **Email via an outbox** with retry; failed sends stay pending and go out with the next run.
- **Health status per company:** a run with zero roles or a probably truncated list is marked *suspicious* instead of silently deleting roles; errors are recorded per company.
- **Web dashboard**: key numbers, every run with its per-company status and the roles that appeared or vanished, all results with search and filters (company, user, open/gone, first seen), company status.
- **Job analytics**: compare the most common title words across stored roles and roles matching saved user filters. Start with open roles or include removed roles, and compare matches for any user or a specific user.
- **Settings in the browser**: add, edit and remove users (name, email, followed companies, keyword and location filters) with a live preview of matching roles; saved to `config.yaml`, applied from the next run without a restart. Companies are still added in `config.yaml`.
- **CLI:** fetch and list one company without sending emails, run once, or run as a service.

## Tech Stack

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
| CI/CD | GitHub Actions (lint, tests, Docker build), images on GitHub Container Registry |
| Deployment | Docker, Docker Compose, self-hosted on a NAS |

## Getting Started

All commands run in `core/`. Configuration lives in two files that are never committed:

```bash
cp config.example.yaml config.yaml   # companies, users, filters
cp .env.example .env                 # SMTP settings (e.g. a Gmail account with an app password)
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

### Deploy on a server or NAS

Every published GitHub release (tag `v*`) is built by GitHub Actions and published as `ghcr.io/enessosa/openrole` (`amd64`). The server only needs `compose.prod.yaml`, a `.env` and `data/config.yaml`; nothing is built there:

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

## Configuration

Companies, users and filters live in `config.yaml` ([full example](core/config.example.yaml)):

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

Secrets (SMTP credentials) come from environment variables or `.env`, never from the config file.

## Project Structure

```
core/                 the service (Python package openrole)
  src/openrole/       adapters, pipeline, detector, matcher, outbox, notifiers, db, web UI, CLI
  tests/              pytest suite with HTML/XML fixtures of the real pages (invented roles)
  Dockerfile          image; compose.yaml (local build), compose.prod.yaml (prebuilt image)
docs/phases/          requirements, specification, draft, implementation, tests, hosting
docs/diagrams/        PlantUML sources and rendered diagrams
.github/workflows/    CI and image publishing
```

## Architecture

Everything runs in one process: the scheduler triggers a run, adapters fetch each company through one polite `Fetcher`, the detector stores changes in SQLite, the outbox matches roles per user and hands them to the email notifier. The web UI reads the same database.

<table>
  <tr>
    <td align="center"><a href="docs/diagrams/architecture-component.svg"><img src="docs/diagrams/architecture-component.svg" width="240" alt="Component overview"></a><br>Component overview<br><sub><a href="docs/diagrams/architecture-component.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/run-sequence.svg"><img src="docs/diagrams/run-sequence.svg" width="240" alt="One run"></a><br>Sequence – one run<br><sub><a href="docs/diagrams/run-sequence.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/adapters-class.svg"><img src="docs/diagrams/adapters-class.svg" width="240" alt="Adapters"></a><br>Adapters and fetching<br><sub><a href="docs/diagrams/adapters-class.puml">source</a></sub></td>
  </tr>
  <tr>
    <td align="center"><a href="docs/diagrams/pipeline-class.svg"><img src="docs/diagrams/pipeline-class.svg" width="240" alt="Pipeline"></a><br>Pipeline, matching, notification<br><sub><a href="docs/diagrams/pipeline-class.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/database-er.svg"><img src="docs/diagrams/database-er.svg" width="240" alt="Database schema"></a><br>Database schema (ER)<br><sub><a href="docs/diagrams/database-er.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/docker-deployment.svg"><img src="docs/diagrams/docker-deployment.svg" width="240" alt="Deployment"></a><br>Deployment on the NAS<br><sub><a href="docs/diagrams/docker-deployment.puml">source</a></sub></td>
  </tr>
</table>

Click a diagram to open it in full size. Overview of all diagrams: [docs/diagrams/README.md](docs/diagrams/README.md).

### Key design decisions

- **Adapters per source type, not per company.** One configurable `html` adapter covers custom career pages; companies on the same system (e.g. SuccessFactors) share an adapter. Adding a company usually means adding YAML, not code.
- **No LLM.** Titles, locations and links are extracted with plain, deterministic code.
- **Outbox instead of a message broker.** Pending notifications are rows in SQLite, which gives reliable delivery per user without running extra infrastructure.
- **Suspicious beats silent.** Zero roles or a full result page usually means broken selectors or a truncated list. Such runs keep existing roles instead of marking them as removed, and show up in the web UI.
- **One container, one volume.** Scheduler, pipeline, notifier and web UI share one process; configuration and database live in `/data`.
- **Prebuilt images.** The NAS pulls a versioned image from GHCR instead of building from source, the same approach as in [MediaSystem](https://github.com/enessosa/MediaSystem).
- **Server-rendered web UI.** FastAPI renders Jinja2 templates with one hand-written stylesheet (light and dark): no separate frontend project, no JSON API, no build step.

The design was written down before the code, phase by phase, in [`docs/phases`](docs/phases): [requirements](docs/phases/1.%20Requirements.md), [specification](docs/phases/2.%20Specification.md), [draft](docs/phases/3.%20Draft.md), [implementation](docs/phases/4.%20Implementation.md), [tests](docs/phases/5.Test%20Integration.md) and [hosting](docs/phases/6.%20Hosting.md).

## Roadmap

- [x] Adapters (`html`, `sitemap`) with polite fetching
- [x] SQLite storage with migrations and change detection
- [x] Keyword matcher per user
- [x] Email notifications via outbox
- [x] Scheduler, health status per company, web UI
- [x] Docker image, CI, images on GHCR, running on a NAS
- [ ] More companies and adapters (e.g. Personio, Greenhouse feeds)
- [ ] Telegram notifications
- [ ] Webhook notifications (e.g. to trigger n8n workflows)
- [ ] Optional LLM fallback for broken selectors or profile-based matching

## Fair use

OpenRole only reads public career pages and is meant for personal use.

- Prefer official job feeds and APIs of applicant tracking systems over HTML pages.
- Respect `robots.txt` and each site's terms of use before adding a company.
- Fetch rarely (every few hours) and identify honestly with a descriptive user agent.
- Never bypass logins, captchas or blocks. If a site blocks access, it is removed.
- Don't republish collected postings. This repository contains code, not data; the test fixtures copy only the page structure, the roles in them are invented.
- Don't store personal data such as recruiter names or contact details.
- Job portals such as LinkedIn, Indeed or StepStone are out of scope.

## License

[MIT](LICENSE) © 2026 Enes Sadi
