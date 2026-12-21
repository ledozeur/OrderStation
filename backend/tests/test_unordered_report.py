import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_unordered_report_lifecycle(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    # 1. Создаём заказчика и 2 запчасти
    cust = await client.post(
        "/api/v1/customers",
        json={"name": "Тест Незаказано"},
        headers=auth_headers,
    )
    assert cust.status_code == 201
    customer_id = cust.json()["id"]

    p1 = await client.post(
        "/api/v1/parts",
        json={"sku": "UNORD-01", "name": "Мотор незаказанный"},
        headers=auth_headers,
    )
    p2 = await client.post(
        "/api/v1/parts",
        json={"sku": "UNORD-02", "name": "Рама незаказанная"},
        headers=auth_headers,
    )
    assert p1.status_code == 201 and p2.status_code == 201
    part1_id, part2_id = p1.json()["id"], p2.json()["id"]

    # 2. Создаём заказ (пока draft) и добавляем 2 позиции (обе not_ordered)
    order = await client.post(
        "/api/v1/orders",
        json={"customer_id": customer_id, "description": "Проверка сигнала не заказано"},
        headers=auth_headers,
    )
    assert order.status_code == 201
    order_id = order.json()["id"]
    order_number = order.json()["number"]

    ln1 = await client.post(
        f"/api/v1/orders/{order_id}/lines",
        json={"part_id": part1_id, "quantity": 2},
        headers=auth_headers,
    )
    ln2 = await client.post(
        f"/api/v1/orders/{order_id}/lines",
        json={"part_id": part2_id, "quantity": 1},
        headers=auth_headers,
    )
    assert ln1.status_code == 201 and ln2.status_code == 201
    line1_id, line2_id = ln1.json()["id"], ln2.json()["id"]

    # В статусе draft заказ НЕ должен попадать в отчёт
    draft_resp = await client.get("/api/v1/reports/unordered", headers=auth_headers)
    assert draft_resp.status_code == 200
    assert all(row["order_id"] != order_id for row in draft_resp.json())

    # 3. Подтверждаем заказ (confirmed) -> попадает в отчёт с 2 позициями
    conf = await client.post(f"/api/v1/orders/{order_id}/confirm", headers=auth_headers)
    assert conf.status_code == 200

    conf_resp = await client.get("/api/v1/reports/unordered", headers=auth_headers)
    assert conf_resp.status_code == 200
    matched = [row for row in conf_resp.json() if row["order_id"] == order_id]
    assert len(matched) == 1
    assert matched[0]["order_number"] == order_number
    assert matched[0]["customer_name"] == "Тест Незаказано"
    assert matched[0]["not_ordered_count"] == 2
    assert matched[0]["skus"] == ["UNORD-01", "UNORD-02"]

    # 4. Переводим первую позицию в ordered (заказ станет in_procurement) -> остаётся 1 позиция
    patch1 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line1_id}/procurement",
        json={"procurement_status": "ordered"},
        headers=auth_headers,
    )
    assert patch1.status_code == 200

    mid_resp = await client.get("/api/v1/reports/unordered", headers=auth_headers)
    matched_mid = [row for row in mid_resp.json() if row["order_id"] == order_id]
    assert len(matched_mid) == 1
    assert matched_mid[0]["not_ordered_count"] == 1
    assert matched_mid[0]["skus"] == ["UNORD-02"]

    # 5. Переводим вторую позицию в ordered -> заказ пропадает из отчёта
    patch2 = await client.patch(
        f"/api/v1/orders/{order_id}/lines/{line2_id}/procurement",
        json={"procurement_status": "ordered"},
        headers=auth_headers,
    )
    assert patch2.status_code == 200

    after_resp = await client.get("/api/v1/reports/unordered", headers=auth_headers)
    assert all(row["order_id"] != order_id for row in after_resp.json())
