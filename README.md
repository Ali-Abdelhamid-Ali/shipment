# Shipment API

A FastAPI modular-monolith starter. Domain packages live under `src/app`; each module owns its
models and exposes cross-module contracts through `api.py`. `tach check` enforces declared module
dependencies and public interfaces.

## Run locally

Install [uv](https://docs.astral.sh/uv/), then:

```powershell
Copy-Item .env.example .env
uv sync --all-groups
docker compose up -d db
uv run alembic upgrade head
uv run uvicorn main:app --app-dir src --reload
```

The API listens on `http://localhost:8000`; liveness and database readiness are at `/healthz` and
`/readyz`. Do not commit `.env`; use a managed secret store for deployed environments.

## Module rules

- Modules are business domains (`users`, `shipments`), not technical layers.
- Import another module only through its `api.py`; never share SQLAlchemy models.
- Keep dependencies one-way and declare each allowed dependency in `tach.toml`.
- Each domain owns its PostgreSQL schema. Cross-module references store IDs, not foreign keys.
- Keep `shared` limited to infrastructure with no domain knowledge.

Run the local quality gates with `uv run ruff check .`, `uv run ruff format --check .`,
`uv run basedpyright`, `uv run tach check`, `uv run pytest`, and `uv run pip-audit`.
Install the matching pre-commit checks with `uv run pre-commit install`.

## Production notes

The image uses multiple stages and runs as a non-root user. Run migrations as a release step before
deploying the new application version. Configure `DATABASE_URL`, `SENTRY_DSN`, and `LOG_LEVEL` via
the deployment platform or secret manager. Add OpenTelemetry when distributed tracing is needed,
and configure database backups, staging promotion, and alerting in the hosting platform.
