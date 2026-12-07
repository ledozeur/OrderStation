"""Сквозной e2e-сценарий демонстрации OrderStation через httpx (A-W4-01).

Запуск без аргументов прогоняет весь цикл через ASGI-транспорт (не требует отдельного сервера).
Для проверки живого сервера передайте: `--base-url http://127.0.0.1:8000`.
"""

import argparse
import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import httpx
from sqlalchemy import select, update

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.order import Order, OrderStatus  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.utils.security import hash_password  # noqa: E402
from scripts.seed_demo_data import seed_all  # noqa: E402


async def _prepare_local_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        admin_res = await session.execute(select(User).where(User.email == "admin@example.com"))
        if admin_res.scalar_one_or_none() is None:
            session.add(
                User(
                    email="admin@example.com",
                    hashed_password=hash_password("admin"),
                    full_name="Demo Admin",
                    role=UserRole.manager,
                    is_active=True,
                )
            )
            await session.commit()
        await seed_all(session)


async def _confirm_order_in_db(order_id: str) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Order).where(Order.id == UUID(order_id)).values(status=OrderStatus.confirmed)
        )
        await session.commit()


async def _login(client: httpx.AsyncClient, username: str, password: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert resp.status_code == 200, f"Ошибка авторизации {username}: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def run_walkthrough(client: httpx.AsyncClient, *, use_local_db: bool = True) -> None:
    print("1. Проверка /health...")
    health = await client.get("/health")
    assert health.status_code == 200, health.text

    print("2. Авторизация manager (admin@example.com) и procurement (procurement@example.com)...")
    mgr_headers = await _login(client, "admin@example.com", "admin")
    proc_headers = await _login(client, "procurement@example.com", "procurement")

    print("3. Получение заказчика «АвиаТех» и справочника запчастей...")
    cust_resp = await client.get("/api/v1/customers", params={"q": "АвиаТех"}, headers=mgr_headers)
    assert cust_resp.status_code == 200, cust_resp.text
    customers = cust_resp.json()
    assert customers, "Заказчик «АвиаТех» не найден — запустите seed_demo_data.py"
    customer_id = customers[0]["id"]

    parts_resp = await client.get("/api/v1/parts", headers=mgr_headers)
    assert parts_resp.status_code == 200, parts_resp.text
    assert len(parts_resp.json()) >= 20, "Ожидалось минимум 20 демо-запчастей"

    print("4. Получение шаблона «БПЛА-Разведчик v1» и предпросмотр потребности на 3 дрона...")
    boms_resp = await client.get("/api/v1/bom-templates", headers=mgr_headers)
    assert boms_resp.status_code == 200, boms_resp.text
    scout_bom = next(b for b in boms_resp.json() if b["code"] == "BOM-SCOUT-V1")
    bom_id = scout_bom["id"]

    preview_resp = await client.get(
        f"/api/v1/bom-templates/{bom_id}/preview",
        params={"quantity": 3},
        headers=mgr_headers,
    )
    assert preview_resp.status_code == 200, preview_resp.text
    assert len(preview_resp.json()) == 11

    print("5. Создание заказа клиента со сроком +14 дней...")
    deadline = (date.today() + timedelta(days=14)).isoformat()
    order_resp = await client.post(
        "/api/v1/orders",
        json={
            "customer_id": customer_id,
            "deadline_date": deadline,
            "description": "Демонстрационная партия БПЛА-Разведчик",
        },
        headers=mgr_headers,
    )
    assert order_resp.status_code == 201, order_resp.text
    order = order_resp.json()
    order_id = order["id"]
    assert order["status"] == "draft"
    print(f"   Создан заказ {order['number']} (id={order_id}, status={order['status']})")

    print("6. Заполнение позиций заказа из шаблона BOM (apply-template)...")
    apply_resp = await client.post(
        f"/api/v1/orders/{order_id}/apply-template",
        json={"template_id": bom_id},
        headers=mgr_headers,
    )
    assert apply_resp.status_code == 200, apply_resp.text
    assert len(apply_resp.json()["lines"]) == 11

    lines_resp = await client.get(f"/api/v1/orders/{order_id}/lines", headers=mgr_headers)
    assert lines_resp.status_code == 200, lines_resp.text
    lines = lines_resp.json()
    assert len(lines) == 11

    if use_local_db:
        print("7. Подтверждение заказа (draft -> confirmed) и старт закупки...")
        await _confirm_order_in_db(order_id)

        expected_date = (date.today() + timedelta(days=7)).isoformat()
        first_line_id = lines[0]["id"]
        first_patch = await client.patch(
            f"/api/v1/orders/{order_id}/lines/{first_line_id}/procurement",
            json={
                "procurement_status": "ordered",
                "supplier_name": "ООО ДронСнаб",
                "expected_delivery_date": expected_date,
                "note": "Первая позиция в заказе",
            },
            headers=proc_headers,
        )
        assert first_patch.status_code == 200, first_patch.text

        after_first = await client.get(f"/api/v1/orders/{order_id}", headers=mgr_headers)
        assert after_first.status_code == 200
        assert after_first.json()["status"] == "in_procurement"
        print("   Статус заказа автоматически перешёл в in_procurement!")

        print("8. Проведение всех позиций заказа до этапа received...")
        for idx, line in enumerate(lines):
            lid = line["id"]
            if idx > 0:
                r1 = await client.patch(
                    f"/api/v1/orders/{order_id}/lines/{lid}/procurement",
                    json={
                        "procurement_status": "ordered",
                        "supplier_name": "ООО ДронСнаб",
                        "expected_delivery_date": expected_date,
                    },
                    headers=proc_headers,
                )
                assert r1.status_code == 200, r1.text

            r2 = await client.patch(
                f"/api/v1/orders/{order_id}/lines/{lid}/procurement",
                json={"procurement_status": "in_transit"},
                headers=proc_headers,
            )
            assert r2.status_code == 200, r2.text

            r3 = await client.patch(
                f"/api/v1/orders/{order_id}/lines/{lid}/procurement",
                json={"procurement_status": "received"},
                headers=proc_headers,
            )
            assert r3.status_code == 200, r3.text

        final_order = await client.get(f"/api/v1/orders/{order_id}", headers=mgr_headers)
        assert final_order.status_code == 200
        assert final_order.json()["status"] == "completed"
        print("   Все 11 позиций получены — заказ автоматически перешёл в completed!")

    print("9. Проверка отчётов (procurement-summary и deadlines)...")
    summary_resp = await client.get(
        f"/api/v1/reports/orders/{order_id}/procurement-summary",
        headers=mgr_headers,
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary = summary_resp.json()
    print(f"   Сводка закупки: {summary}")
    if use_local_db:
        assert summary["by_status"]["received"] == 11
        assert summary["percent_received"] == 100.0

    deadlines_resp = await client.get(
        "/api/v1/reports/deadlines",
        params={"due_in_days": 30},
        headers=mgr_headers,
    )
    assert deadlines_resp.status_code == 200, deadlines_resp.text
    print(f"   Открытых заказов в отчёте deadlines: {len(deadlines_resp.json())}")
    print("OK: Сквозной демонстрационный сценарий OrderStation успешно пройден!")


async def main() -> None:
    parser = argparse.ArgumentParser(description="E2E демонстрация OrderStation")
    parser.add_argument(
        "--base-url",
        default=None,
        help="URL запущенного сервера (например, http://127.0.0.1:8000). По умолчанию ASGI.",
    )
    args = parser.parse_args()

    if args.base_url:
        async with httpx.AsyncClient(base_url=args.base_url, timeout=15.0) as client:
            await run_walkthrough(client, use_local_db=False)
    else:
        await _prepare_local_db()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", timeout=15.0
        ) as client:
            await run_walkthrough(client, use_local_db=True)


if __name__ == "__main__":
    asyncio.run(main())
