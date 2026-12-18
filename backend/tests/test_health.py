import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_unknown_api_is_not_the_frontend(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["detail"] == "Not Found"


@pytest.mark.asyncio
async def test_present_page(client: AsyncClient) -> None:
    response = await client.get("/present")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "OrderStation" in response.text
