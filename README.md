# OpenRole

[![CI](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/enessosa/OpenRole/actions/workflows/docker-publish.yml)

**Get notified when the companies you care about post a role that fits you.**

OpenRole is a small self-hosted service that watches the career pages of a fixed list of companies. Every few hours it collects their open roles, detects which ones are new, matches them against each user's filters and sends a short email with a link to each role.

<p>
  <img alt="Status: running" src="https://img.shields.io/badge/status-running-2ea44f?style=flat-square">
  <img alt="Companies: 23" src="https://img.shields.io/badge/companies-23-0969da?style=flat-square">
  <img alt="Users: 4" src="https://img.shields.io/badge/users-4-0969da?style=flat-square">
  <img alt="Notifications: email" src="https://img.shields.io/badge/notifications-email-6e7781?style=flat-square">
</p>

MVP done and running on my home server (a mini PC) since v0.1.0 (November 2026). The 23 companies are watched through 31 career-page searches, some with a second search for internships.

This is also a **learning project**: my first project in Python, and another round of the full lifecycle of a small system: requirements, design, implementation with tests, CI, a Docker image and running it myself.

**Contents:** [Problem](#the-problem) · [How it works](#how-it-works) · [Features](#features) · [Architecture](#architecture) · [Design decisions](#key-design-decisions) · [Tech stack](#tech-stack) · [Fair use](#fair-use) · [Run it yourself](#run-it-yourself) · [Roadmap](ROADMAP.md)

## The problem

- Job portals are noisy.
- The companies you actually want to work for often post new roles only on their own career pages.
- Checking ten career pages by hand every few days is tedious, and good roles for working students fill up quickly.

## How it works

<table>
  <tr>
    <td align="center" width="17%">⏰<br><b>1. Schedule</b><br><sub>a run every 3 hours, plus up to 10 min jitter</sub></td>
    <td align="center"><b>→</b></td>
    <td align="center" width="17%">🌐<br><b>2. Fetch</b><br><sub>each company once per run; adapters return ID, title, location, link</sub></td>
    <td align="center"><b>→</b></td>
    <td align="center" width="17%">🔍<br><b>3. Detect</b><br><sub>new roles stored, vanished ones marked removed; back after ≥ 3 days = reported again</sub></td>
    <td align="center"><b>→</b></td>
    <td align="center" width="17%">🎯<br><b>4. Match</b><br><sub>title keywords and location against each user's filters</sub></td>
    <td align="center"><b>→</b></td>
    <td align="center" width="17%">✉️<br><b>5. Notify</b><br><sub>outbox per user, one email per run, nothing lost or sent twice</sub></td>
  </tr>
</table>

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

### Collecting roles

- **Two adapters, configured in YAML:** `html` reads any career page with CSS selectors (optional regex, pagination, result limits, fixed location); `sitemap` reads SAP SuccessFactors job sitemaps.
- **Browser rendering** for pages that load their roles with JavaScript: `render: browser` opens the page in headless Chromium, dismisses a cookie banner and clicks through "load more" or "next page" buttons ([syntax](docs/phases/3.%20Draft.md#browser-rendering-render-browser)).
- **Polite fetching:** `robots.txt` checked per site, a delay per company (e.g. `Crawl-delay`), retries with backoff on network errors and 5xx, a user agent that names the project.
- **Health status per company:** zero roles or a probably truncated list mark a run as *suspicious* instead of silently deleting roles; errors are recorded per company.

### Matching and notifying

- **Change detection** per company, including roles that disappear and come back.
- **Keyword matcher** per user: any title keyword, plus any keyword of a second list, plus any location. Ignores case, umlauts and hyphens.
- **Email via an outbox** with retry; failed sends stay pending and go out with the next run.

### Web UI and CLI

- **Dashboard:** key numbers, every run with its per-company status and the roles that appeared or vanished, all results with search and filters, company status.
- **Job analytics:** the most common title words across stored roles and across a user's matches, for open or also removed roles.
- **Settings:** add, edit and remove users (name, email, followed companies, filters) with a live preview of matching roles. Saved to `config.yaml` and applied from the next run without a restart. Companies are still added in `config.yaml`.
- **CLI:** fetch and list one company without sending emails, run once, or run as a service.

## Architecture

Everything runs in one process: the scheduler triggers a run, adapters fetch each company through one polite `Fetcher`, the detector stores changes in SQLite, the outbox matches roles per user and hands them to the email notifier. The web UI reads the same database.

<a href="docs/diagrams/architecture-component.svg"><img src="docs/diagrams/architecture-component.svg" alt="Component overview of OpenRole" width="100%"></a>

More diagrams:

<table>
  <tr>
    <td align="center"><a href="docs/diagrams/run-sequence.svg"><img src="docs/diagrams/run-sequence.svg" width="240" alt="One run"></a><br>Sequence – one run<br><sub><a href="docs/diagrams/run-sequence.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/adapters-class.svg"><img src="docs/diagrams/adapters-class.svg" width="240" alt="Adapters"></a><br>Adapters and fetching<br><sub><a href="docs/diagrams/adapters-class.puml">source</a></sub></td>
    <td align="center"><a href="docs/diagrams/pipeline-class.svg"><img src="docs/diagrams/pipeline-class.svg" width="240" alt="Pipeline"></a><br>Pipeline, matching, notification<br><sub><a href="docs/diagrams/pipeline-class.puml">source</a></sub></td>
  </tr>
  <tr>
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

<table>
  <tr>
    <td align="center" width="16%"><a href="docs/phases/1.%20Requirements.md"><b>1</b><br><b>Requirements</b></a><br><sub>problem, goals, non-goals</sub></td>
    <td align="center" width="16%"><a href="docs/phases/2.%20Specification.md"><b>2</b><br><b>Specification</b></a><br><sub>functional rules, email, use cases</sub></td>
    <td align="center" width="16%"><a href="docs/phases/3.%20Draft.md"><b>3</b><br><b>Draft</b></a><br><sub>architecture, adapters, config syntax</sub></td>
    <td align="center" width="16%"><a href="docs/phases/4.%20Implementation.md"><b>4</b><br><b>Implementation</b></a><br><sub>order, conventions, local dev</sub></td>
    <td align="center" width="16%"><a href="docs/phases/5.Test%20Integration.md"><b>5</b><br><b>Tests</b></a><br><sub>test strategy and CI</sub></td>
    <td align="center" width="16%"><a href="docs/phases/6.%20Hosting.md"><b>6</b><br><b>Hosting</b></a><br><sub>Docker, operations, CI/CD</sub></td>
  </tr>
</table>

## Tech stack

**Language**<br>
<img alt="Python 3.14" src="https://img.shields.io/badge/Python_3.14-3776AB?style=for-the-badge&logo=python&logoColor=white">
<img alt="uv" src="https://img.shields.io/badge/uv-DE5FE9?style=for-the-badge&logo=uv&logoColor=white">

**Fetching and parsing**<br>
<img alt="httpx" src="https://img.shields.io/badge/httpx-4B5563?style=for-the-badge">
<img alt="selectolax" src="https://img.shields.io/badge/selectolax-4B5563?style=for-the-badge">
<img alt="Playwright" src="https://img.shields.io/badge/Playwright-2EAD33?style=for-the-badge">

**Models and config**<br>
<img alt="Pydantic" src="https://img.shields.io/badge/Pydantic-E92063?style=for-the-badge&logo=pydantic&logoColor=white">
<img alt="YAML" src="https://img.shields.io/badge/YAML-CB171E?style=for-the-badge&logo=yaml&logoColor=white">

**Database**<br>
<img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white">
<img alt="SQLAlchemy 2" src="https://img.shields.io/badge/SQLAlchemy_2-D71F00?style=for-the-badge&logo=sqlalchemy&logoColor=white">
<img alt="Alembic" src="https://img.shields.io/badge/Alembic-4B5563?style=for-the-badge">

**Service and web UI**<br>
<img alt="APScheduler" src="https://img.shields.io/badge/APScheduler-4B5563?style=for-the-badge">
<img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white">
<img alt="Jinja" src="https://img.shields.io/badge/Jinja-B41717?style=for-the-badge&logo=jinja&logoColor=white">
<img alt="Typer" src="https://img.shields.io/badge/Typer-4B5563?style=for-the-badge">

**Quality**<br>
<img alt="pytest" src="https://img.shields.io/badge/pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white">
<img alt="Ruff" src="https://img.shields.io/badge/Ruff-261230?style=for-the-badge&logo=ruff&logoColor=D7FF64">
<img alt="respx" src="https://img.shields.io/badge/respx-4B5563?style=for-the-badge">

**Delivery**<br>
<img alt="GitHub Actions" src="https://img.shields.io/badge/GitHub_Actions-2088FF?style=for-the-badge&logo=githubactions&logoColor=white">
<img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white">
<img alt="GHCR" src="https://img.shields.io/badge/GHCR-181717?style=for-the-badge&logo=github&logoColor=white">

Plain CSS without a build step, standard library for XML and `robots.txt`.

## Project structure

- 📦 [`core/`](core) – the service, Python package `openrole`
  - [`src/openrole/`](core/src/openrole) – adapters, pipeline, detector, matcher, outbox, notifiers, db, web UI, CLI
  - [`tests/`](core/tests) – pytest suite with HTML/XML fixtures of the real pages (invented roles)
  - `Dockerfile`, `compose.yaml` (local build from source)
- 🚀 [`deploy/`](deploy) – compose file and `.env` template for a server with the prebuilt image
- 📚 [`docs/phases/`](docs/phases) – requirements, specification, draft, implementation, tests, hosting
- 🗺️ [`docs/diagrams/`](docs/diagrams) – PlantUML sources and rendered diagrams
- ⚙️ [`.github/workflows/`](.github/workflows) – CI, image publishing and deploy
- 🧭 [`ROADMAP.md`](ROADMAP.md) – what is done and what comes next

## Fair use

OpenRole only reads public career pages and is meant for personal use.

- Prefer official job feeds and APIs of applicant tracking systems over HTML pages.
- Respect `robots.txt` and each site's terms of use before adding a company.
- Fetch rarely (every few hours) and identify honestly with a descriptive user agent.
- Never bypass logins, captchas or blocks. If a site blocks access, it is removed.
- Don't republish collected postings. This repository contains code, not data; the test fixtures copy only the page structure, the roles in them are invented.
- Don't store personal data such as recruiter names or contact details.
- Job portals such as LinkedIn, Indeed or StepStone are out of scope.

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

Every published GitHub release (tag `v*`) is built by GitHub Actions and published as `ghcr.io/enessosa/openrole` (`amd64`). A self-hosted runner on the home server then backs up the database and starts the new image automatically. Without a runner, the server only needs the files from [`deploy/`](deploy) and a `data/config.yaml`; nothing is built there:

```bash
docker compose up -d                              # start (in the folder with compose.yaml)
docker compose pull && docker compose up -d       # update
```

Step-by-step setup, backups and updates: [deploy/README.md](deploy/README.md). The web UI has no login: keep it inside your home network and use a VPN from outside, no port forwarding.

### Running the checks

```bash
uv run playwright install chromium   # once, for the browser tests (skipped without it)
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## License

[MIT](LICENSE) © 2026 Enes Sadi
