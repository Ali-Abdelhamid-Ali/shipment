import ast
import asyncio
import re
import tomllib
from collections import defaultdict
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.shared.config import Settings, get_settings

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
APP = SRC / "app"

TACH = tomllib.loads((ROOT / "tach.toml").read_text(encoding="utf-8"))
EDGES = {
    m["path"]: {d if isinstance(d, str) else d["path"] for d in m.get("depends_on", [])}
    for m in TACH["modules"]
}
SHARED = "app.shared"
DOMAIN = sorted(set(EDGES) - {SHARED, "<root>"})
SCHEMAS = {m.rsplit(".", 1)[-1] for m in DOMAIN}

# (file, module, submodule) allowed to bypass api-only imports. Each needs an ADR.
EXCEPTIONS = {
    ("migrations/env.py", "app.users", "models"),
    ("migrations/env.py", "app.shipments", "models"),
}
MAX_IMPORTED_NAMES_PER_EDGE = 15


def py_files(*dirs):
    return sorted(p for d in dirs for p in d.rglob("*.py") if ".venv" not in p.parts)


APP_FILES = py_files(APP)
ALL_FILES = py_files(APP, ROOT / "tests", ROOT / "migrations")


def rel(path):
    return path.relative_to(ROOT).as_posix()


def dotted(path):
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def owner(name):
    return next((m for m in EDGES if name == m or name.startswith(m + ".")), None)


def file_module(path):
    return owner(dotted(path)) if path.is_relative_to(APP) else None


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module, node.lineno
            for alias in node.names:
                yield f"{node.module}.{alias.name}", node.lineno


def cross_imports():
    found = []
    for path in ALL_FILES:
        src = file_module(path)
        for name, line in imports(path):
            tgt = owner(name)
            if tgt is None or tgt == src or tgt == SHARED:
                continue
            sub = name[len(tgt) + 1 :].split(".")[0]
            if sub:
                found.append((path, line, src, tgt, sub, name))
    return found


CROSS = cross_imports()


def test_cross_module_imports_use_api_only():
    bad = [
        f"{rel(p)}:{line} imports {name}"
        for p, line, _src, tgt, sub, name in CROSS
        if sub != "api" and (rel(p), tgt, sub) not in EXCEPTIONS
    ]
    assert not bad, "\n".join(bad)


def test_imports_match_declared_dependencies():
    bad = [
        f"{rel(p)}:{line} {src} -> {tgt} is not in depends_on"
        for p, line, src, tgt, _sub, _name in CROSS
        if src and tgt not in EDGES[src]
    ]
    assert not bad, "\n".join(bad)


def test_modules_do_not_import_main():
    bad = [
        f"{rel(p)}:{line}"
        for p in APP_FILES
        if file_module(p)
        for name, line in imports(p)
        if name.split(".")[:2] in (["app", "main"], ["app", "worker"])
    ]
    assert not bad, "\n".join(bad)


def test_no_circular_dependencies():
    graph = {m: set() for m in EDGES}
    for p in APP_FILES:
        src = file_module(p)
        for name, _ in imports(p) if src else []:
            tgt = owner(name)
            if tgt and tgt != src:
                graph[src].add(tgt)
    state = {}

    def visit(node, stack):
        if state.get(node) == 1:
            raise AssertionError(" -> ".join([*stack, node]))
        if state.get(node) == 2:
            return
        state[node] = 1
        for nxt in graph[node]:
            visit(nxt, [*stack, node])
        state[node] = 2

    for m in graph:
        visit(m, [])


def test_coupling_budget():
    names = defaultdict(set)
    for _p, _line, src, tgt, _sub, name in CROSS:
        if src:
            names[(src, tgt)].add(name)
    over = {
        f"{s} -> {t}": len(v) for (s, t), v in names.items() if len(v) > MAX_IMPORTED_NAMES_PER_EDGE
    }
    assert not over, over


def test_app_contains_only_declared_modules():
    declared = {m.rsplit(".", 1)[-1] for m in EDGES}
    allowed = declared | {"__init__.py", "main.py", "worker.py", "__pycache__"}

    extra = [p.name for p in APP.iterdir() if p.name not in allowed and p.stem not in declared]
    assert not extra, f"Undeclared modules found: {extra}"


def test_no_grab_bag_modules():
    bad = [rel(p) for p in APP.rglob("*") if p.stem in {"utils", "common", "helpers", "misc"}]
    assert not bad, bad


@pytest.mark.parametrize("module", DOMAIN)
def test_module_layout(module):
    d = APP / module.rsplit(".", 1)[-1]
    assert (d / "api.py").is_file()
    init = ast.parse((d / "__init__.py").read_text(encoding="utf-8"))
    assert all(isinstance(n, ast.Expr) for n in init.body), "__init__.py must not export anything"


@pytest.mark.parametrize("module", DOMAIN)
def test_api_does_not_import_orm(module):
    api = APP / module.rsplit(".", 1)[-1] / "api.py"
    bad = [
        name
        for name, _ in imports(api)
        if name == f"{module}.models"
        or name.startswith(f"{module}.models.")
        or name.startswith("sqlalchemy.orm")
    ]
    assert not bad, bad


def test_modules_do_not_create_engines_or_sessions():
    pattern = re.compile(r"create_async_engine|async_sessionmaker|AsyncSession\(")
    bad = [
        rel(p)
        for p in APP_FILES
        if file_module(p) in DOMAIN and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert not bad, bad


def test_no_other_module_schema_in_strings():
    bad = []
    for p in APP_FILES:
        mod = file_module(p)
        if mod is None or mod not in DOMAIN:
            continue
        others = SCHEMAS - {mod.rsplit(".", 1)[-1]}
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if node.value.startswith("app."):
                continue
            bad += [
                f"{rel(p)}:{node.lineno} references {o}.*"
                for o in others
                if re.search(rf"(?<![\w.]){o}\.\w", node.value)
            ]
    assert not bad, "\n".join(bad)


def test_environment_read_only_in_config():
    allowed = APP / "shared" / "config.py"
    bad = [
        rel(p)
        for p in APP_FILES
        if p != allowed and re.search(r"os\.(environ|getenv)", p.read_text(encoding="utf-8"))
    ]
    assert not bad, bad


def test_database_url_is_required():
    assert Settings.model_fields["database_url"].is_required()


@pytest.mark.parametrize("path", py_files(ROOT / "migrations" / "versions"), ids=lambda p: p.name)
def test_migration_has_real_downgrade(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "downgrade")
    real = [
        s
        for s in fn.body
        if not isinstance(s, ast.Pass)
        and not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]
    assert real


reset_settings = getattr(get_settings, "cache_clear", lambda: None)


def alembic_config():
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="module")
def db_url():
    with PostgresContainer("postgres:17-alpine") as pg, pytest.MonkeyPatch.context() as mp:
        url = pg.get_connection_url().replace("+psycopg2", "+asyncpg")
        mp.setenv("DATABASE_URL", url)
        reset_settings()
        command.upgrade(alembic_config(), "head")
        yield url
        reset_settings()


def query(url, sql):
    async def run():
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                return (await conn.execute(text(sql))).all()
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_migrations_leave_no_drift(db_url):
    command.check(alembic_config())


def test_no_foreign_keys_across_schemas(db_url):
    rows = query(
        db_url,
        """
        SELECT tc.table_schema, tc.table_name, ccu.table_schema, ccu.table_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name
         AND ccu.constraint_schema = tc.constraint_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
          AND tc.table_schema <> ccu.table_schema
        """,
    )
    assert not rows, rows


def test_tables_belong_to_module_schemas(db_url):
    rows = query(
        db_url,
        """
        SELECT table_schema, table_name FROM information_schema.tables
        WHERE table_type = 'BASE TABLE'
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
        """,
    )
    bad = [r for r in rows if r[0] not in SCHEMAS and tuple(r) != ("public", "alembic_version")]
    assert not bad, bad


def test_module_schemas_exist(db_url):
    rows = query(db_url, "SELECT schema_name FROM information_schema.schemata")
    assert SCHEMAS <= {r[0] for r in rows}
