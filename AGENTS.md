# Project rules: FastAPI modular monolith

Read `docs/` (spec, glossary, modules, adr) before changing anything.

Stack: Python 3.12, FastAPI, SQLAlchemy async + asyncpg, Postgres, Alembic, pydantic-settings,
structlog, uv, ruff, basedpyright, tach, pytest + testcontainers.

## Structure
src/app/
  main.py        only place that knows all modules (include_router)
  worker.py      background worker entry point, when it exists
  shared/        config, logging, db session, events. Infrastructure only, no domain logic.
  <module>/
    api.py       the ONLY public interface: public functions + Pydantic schemas
    router.py, service.py, repo.py, models.py, tasks.py   internal
migrations/      Alembic. tests/   pytest.

## Hard rules
1. Import another module only through its `api.py`. Never its service, repo, models, router or tasks.
2. Never return or import SQLAlchemy models across modules. Use Pydantic schemas or dataclasses
   defined in the owning module.
3. A module owns its tables, in its own Postgres schema. No JOIN, ForeignKey or query on another
   module's tables. Store the foreign ID only and call that module's `api.py`.
4. Dependencies are one-way and declared in `tach.toml`. A new dependency edge is an architecture
   decision: propose it, wait for approval, then record an ADR in `docs/adr/`.
5. `shared/` imports no domain module. No `utils` or `common` packages.
6. Modules never create engines or sessions. They receive an `AsyncSession` from `shared`.
7. Everything is async. No blocking calls inside async functions.
8. Environment variables are read only in `shared/config.py`. No secrets in code. Never commit `.env`.
9. Every schema change needs an Alembic migration with a real `downgrade`.
10. Logs go through structlog. No `print`.
11. Never use `# type: ignore`, `# noqa` or skipped tests to make a check pass.

## Protected files (never edit to make a check pass; ask me first)
`tach.toml`, ruff/basedpyright/pytest settings in `pyproject.toml`, `.github/workflows/ci.yml`,
`.pre-commit-config.yaml`, `tests/test_architecture.py` (especially `EXCEPTIONS`),
`tests/conftest.py`.

## Workflow for every task
1. Before coding, state which modules you will touch and which `api.py` functions you will use or add.
2. Change only what the task needs.
3. Write tests: unit tests inside the module, integration tests through `api.py`, real Postgres
   via testcontainers. No database mocks.
4. Before saying done, run and fix until all pass:
   uv run ruff check . && uv run ruff format --check . && uv run basedpyright && uv run tach check && uv run pytest
5. Report the real command output. Never claim a check passed without running it.

If a rule blocks you, stop and ask one specific question. Do not pick a workaround.