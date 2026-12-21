from datetime import date, timedelta

import pytest
from httpx import AsyncClient

from app.services import max_notify


@pytest.mark.asyncio
async def test_procurement_patch_calls_notify_once(
    client: AsyncClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_messages: list[str] = []

    async def fake_notify(text: str) -> bool:
        sent_messages.append(text)
        return True

    monkeypatch.setattr(max_notify, "notify", fake_notify)

    cust = await client.post(
        "/api/v1/customers",
        json={"name": "Тест MAX Уведомления"},
        headers=auth_headers,
    )
    assert cust.status_code == 201

    part = await client.post(
        "/api/v1/parts",
        json={"sku": "MAX-PART-01", "name": "Мотор для MAX"},
        headers=auth_headers,
    )
    assert part.status_code == 201

    order = await client.post(
        "/api/v1/orders",
        json={"customer_id": cust.json()["id"], "description": "Проверка MAX"},
        headers=auth_headers,
    )
    assert order.status_code == 201
    order_id = order.json()["id"]
    order_number = order.json()["number"]

    line = await client.post(
        f"/api/v1/orders/{order_id}/lines",
        json={"part_id": part.json()["id"], "quantity": 2},
        headers=auth_headers,
    )
    assert line.status_code == 201
    line_id = line.json()["id"]

    conf = await client.post(f"/api/v1/orders/{order_id}/confirm", headers=auth_headers)
    assert conf.status_code == 200

    delivery_date = (date.today() + timedelta(days=5)).isoformat()
    patch_resp = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_id}/procurement",
        json={"procurement_status": "ordered", "expected_delivery_date": delivery_date},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["procurement_status"] == "ordered"

    assert len(sent_messages) == 1
    msg = sent_messages[0]
    assert order_number in msg
    assert "MAX-PART-01" in msg
    assert "ordered" in msg
    assert delivery_date in msg


@pytest.mark.asyncio
async def test_procurement_patch_does_not_rollback_on_notify_error(
    client: AsyncClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken_notify(text: str) -> bool:
        raise RuntimeError("MAX service crashed")

    monkeypatch.setattr(max_notify, "notify", broken_notify)

    cust = await client.post(
        "/api/v1/customers",
        json={"name": "Тест MAX Сбой"},
        headers=auth_headers,
    )
    part = await client.post(
        "/api/v1/parts",
        json={"sku": "MAX-PART-ERR", "name": "Рама для сбоя"},
        headers=auth_headers,
    )
    order = await client.post(
        "/api/v1/orders",
        json={"customer_id": cust.json()["id"]},
        headers=auth_headers,
    )
    order_id = order.json()["id"]

    line = await client.post(
        f"/api/v1/orders/{order_id}/lines",
        json={"part_id": part.json()["id"], "quantity": 1},
        headers=auth_headers,
    )
    line_id = line.json()["id"]

    await client.post(f"/api/v1/orders/{order_id}/confirm", headers=auth_headers)

    patch_resp = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_id}/procurement",
        json={"procurement_status": "ordered"},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["procurement_status"] == "ordered"

    # Проверяем через GET, что статус реально сохранился в БД
    lines_resp = await client.get(f"/api/v1/orders/{order_id}/lines", headers=auth_headers)
    assert lines_resp.status_code == 200
    assert lines_resp.json()[0]["procurement_status"] == "ordered"
