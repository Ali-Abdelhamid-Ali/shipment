import httpx
import pytest
from docker.errors import DockerException
from testcontainers.community.postgres import PostgresContainer

from app.shared.config import get_settings
from main import app


@pytest.mark.asyncio
async def test_healthz_returns_request_id(monkeypatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://shipment:shipment@localhost:5432/shipment"
    )
    get_settings.cache_clear()
    try:
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.get("/healthz", headers={"X-Request-ID": "test-request"})
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"] == "test-request"


@pytest.fixture(scope="session")
def postgres_url():
    try:
        container = PostgresContainer("postgres:17-alpine")
        container.start()
    except DockerException as error:
        pytest.skip(f"Docker is unavailable: {error}")

    try:
        yield container.get_connection_url().replace("+psycopg2", "+asyncpg")
    finally:
        container.stop()


@pytest.mark.asyncio
async def test_readyz_checks_postgres(monkeypatch, postgres_url) -> None:
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    get_settings.cache_clear()
    try:
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.get("/readyz")
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
