from datetime import date, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.order import OrderLine


@pytest.mark.asyncio
async def test_part_deliveries_report(
    client: AsyncClient,
    auth_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    today = date.today()
    past_date = today - timedelta(days=3)
    in_2_days = (today + timedelta(days=2)).isoformat()
    in_15_days = (today + timedelta(days=15)).isoformat()

    # 1. Создаём заказчика и 5 запчастей
    cust = await client.post(
        "/api/v1/customers",
        json={"name": "Тест Поставки"},
        headers=auth_headers,
    )
    assert cust.status_code == 201
    customer_id = cust.json()["id"]

    parts: dict[str, str] = {}
    for code, title in [
        ("DEL-OVERDUE", "Просроченный мотор"),
        ("DEL-SOON", "Скорый контроллер"),
        ("DEL-FAR", "Дальняя камера"),
        ("DEL-RECV", "Полученная рама"),
        ("DEL-NODATE", "Деталь без даты"),
    ]:
        p = await client.post(
            "/api/v1/parts",
            json={"sku": code, "name": title},
            headers=auth_headers,
        )
        assert p.status_code == 201
        parts[code] = p.json()["id"]

    # 2. Создаём заказ и добавляем 5 ручных позиций
    order = await client.post(
        "/api/v1/orders",
        json={"customer_id": customer_id, "description": "Проверка поставок"},
        headers=auth_headers,
    )
    assert order.status_code == 201
    order_id = order.json()["id"]
    order_number = order.json()["number"]

    line_ids: dict[str, str] = {}
    for code, part_id in parts.items():
        ln = await client.post(
            f"/api/v1/orders/{order_id}/lines",
            json={"part_id": part_id, "quantity": 1},
            headers=auth_headers,
        )
        assert ln.status_code == 201
        line_ids[code] = ln.json()["id"]

    # Подтверждаем заказ, чтобы переводить статусы закупки
    conf = await client.post(f"/api/v1/orders/{order_id}/confirm", headers=auth_headers)
    assert conf.status_code == 200

    # 3. Выставляем статусы и ожидаемые даты
    # Просроченная: сначала ставим сегодняшнюю дату через API, затем сдвигаем в прошлое через БД
    r1 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-OVERDUE']}/procurement",
        json={"procurement_status": "ordered", "expected_delivery_date": today.isoformat()},
        headers=auth_headers,
    )
    assert r1.status_code == 200

    # Через 2 дня (in_transit, today + 2 дня)
    r2 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-SOON']}/procurement",
        json={"procurement_status": "ordered", "expected_delivery_date": in_2_days},
        headers=auth_headers,
    )
    assert r2.status_code == 200
    r2_tr = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-SOON']}/procurement",
        json={"procurement_status": "in_transit"},
        headers=auth_headers,
    )
    assert r2_tr.status_code == 200

    # Через 15 дней (ordered, за пределами 7 дней)
    r3 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-FAR']}/procurement",
        json={"procurement_status": "ordered", "expected_delivery_date": in_15_days},
        headers=auth_headers,
    )
    assert r3.status_code == 200

    # Полученная (received — должна быть скрыта)
    await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-RECV']}/procurement",
        json={"procurement_status": "ordered", "expected_delivery_date": today.isoformat()},
        headers=auth_headers,
    )
    await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-RECV']}/procurement",
        json={"procurement_status": "in_transit"},
        headers=auth_headers,
    )
    r4 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-RECV']}/procurement",
        json={"procurement_status": "received"},
        headers=auth_headers,
    )
    assert r4.status_code == 200

    # Без даты (ordered, expected_delivery_date = None — должна быть скрыта)
    r5 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line_ids['DEL-NODATE']}/procurement",
        json={"procurement_status": "ordered"},
        headers=auth_headers,
    )
    assert r5.status_code == 200

    # Сдвигаем дату DEL-OVERDUE на 3 дня назад в БД для имитации просроченной поставки
    async with session_factory() as db:
        await db.execute(
            update(OrderLine)
            .where(OrderLine.id == UUID(line_ids["DEL-OVERDUE"]))
            .values(expected_delivery_date=past_date)
        )
        await db.commit()

    # 4. Проверяем GET /api/v1/reports/part-deliveries без фильтров
    all_resp = await client.get("/api/v1/reports/part-deliveries", headers=auth_headers)
    assert all_resp.status_code == 200
    all_items = [item for item in all_resp.json() if item["order_id"] == order_id]
    skus_all = [item["part_sku"] for item in all_items]
    assert skus_all == ["DEL-OVERDUE", "DEL-SOON", "DEL-FAR"]
    assert all_items[0]["order_number"] == order_number
    assert all_items[0]["part_name"] == "Просроченный мотор"
    assert all_items[0]["expected_delivery_date"] == past_date.isoformat()
    assert all_items[0]["procurement_status"] == "ordered"

    # 5. Проверяем фильтр ?due_in_days=7&overdue=true
    filtered_resp = await client.get(
        "/api/v1/reports/part-deliveries?due_in_days=7&overdue=true",
        headers=auth_headers,
    )
    assert filtered_resp.status_code == 200
    filtered_skus = [
        item["part_sku"] for item in filtered_resp.json() if item["order_id"] == order_id
    ]
    assert filtered_skus == ["DEL-OVERDUE", "DEL-SOON"]

    # 6. Проверяем только overdue=true
    overdue_resp = await client.get(
        "/api/v1/reports/part-deliveries?overdue=true",
        headers=auth_headers,
    )
    assert overdue_resp.status_code == 200
    overdue_skus = [
        item["part_sku"] for item in overdue_resp.json() if item["order_id"] == order_id
    ]
    assert overdue_skus == ["DEL-OVERDUE"]
