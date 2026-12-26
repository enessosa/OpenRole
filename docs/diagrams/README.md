# Diagrams

Generated from the current code as PlantUML sources (`.puml`) and rendered as SVG in dark mode.
Render again with `plantuml -tsvg --dark-mode docs/diagrams/*.puml`.

## OpenRole – Component overview

The modules of the single `openrole` process and the external systems they talk to.

![OpenRole – Component overview](architecture-component.svg)

Source: [architecture-component.puml](architecture-component.puml)

## Adapters and fetching

The adapter protocol, the html and sitemap adapters, the polite `Fetcher` and the config models they read.

![Adapters and fetching](adapters-class.svg)

Source: [adapters-class.puml](adapters-class.puml)

## Pipeline, matching and notification

Config and users, the `Matcher`, the result types of a run and the notifier interface.

![Pipeline, matching and notification](pipeline-class.svg)

Source: [pipeline-class.puml](pipeline-class.puml)

## One run (pipeline.run_once)

The order of one scheduled run: fetch every company once, detect changes, queue matches, send emails.

![One run](run-sequence.svg)

Source: [run-sequence.puml](run-sequence.puml)

## Database schema

The SQLite tables from `db/models.py` with keys and unique constraints.

![Database schema](database-er.svg)

Source: [database-er.puml](database-er.puml)

## Deployment on the home server

The container from `deploy/compose.yaml` on the home server, its files and its connections.

![Deployment on the home server](docker-deployment.svg)

Source: [docker-deployment.puml](docker-deployment.puml)
