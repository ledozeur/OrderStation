import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_present_page(client: AsyncClient) -> None:
    response = await client.get("/present")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "OrderStation" in response.text
