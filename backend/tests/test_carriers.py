import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.user import User
from app.utils.security import hash_password


async def _make_procurement_headers(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, str]:
    async with session_factory() as db:
        user = User(
            email="proc_carrier_test@example.com",
            full_name="Proc Tester",
            hashed_password=hash_password("procpass123"),
            role="procurement",
            is_active=True,
        )
        db.add(user)
        await db.commit()

    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": "proc_carrier_test@example.com", "password": "procpass123"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.asyncio
async def test_carriers_crud_and_hours(
    client: AsyncClient,
    auth_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    procurement_headers = await _make_procurement_headers(client, session_factory)

    # 1. Создание перевозчика (manager)
    resp = await client.post(
        "/api/v1/carriers",
        json={"name": "СДЭК Экспресс", "phone": "+7 800 250-04-05"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    carrier_id = resp.json()["id"]

    # 2. Рабочий день (Пн = 1)
    h1 = await client.post(
        f"/api/v1/carriers/{carrier_id}/hours",
        json={
            "weekday": 1,
            "opens_at": "09:00:00",
            "closes_at": "18:00:00",
            "is_closed": False,
        },
        headers=auth_headers,
    )
    assert h1.status_code == 201
    assert h1.json()["weekday"] == 1

    # 3. Закрытый день (Вс = 7)
    h7 = await client.post(
        f"/api/v1/carriers/{carrier_id}/hours",
        json={"weekday": 7, "is_closed": True},
        headers=auth_headers,
    )
    assert h7.status_code == 201
    assert h7.json()["is_closed"] is True

    # 4. Повтор дня недели -> 409 Conflict
    dup = await client.post(
        f"/api/v1/carriers/{carrier_id}/hours",
        json={
            "weekday": 1,
            "opens_at": "10:00:00",
            "closes_at": "17:00:00",
            "is_closed": False,
        },
        headers=auth_headers,
    )
    assert dup.status_code == 409

    # 5. Неверный интервал (closes_at <= opens_at) -> 422
    bad_time = await client.post(
        f"/api/v1/carriers/{carrier_id}/hours",
        json={
            "weekday": 2,
            "opens_at": "18:00:00",
            "closes_at": "09:00:00",
            "is_closed": False,
        },
        headers=auth_headers,
    )
    assert bad_time.status_code == 422

    # 6. Права: procurement может читать активных, но не создавать (403)
    read_resp = await client.get("/api/v1/carriers", headers=procurement_headers)
    assert read_resp.status_code == 200
    assert any(c["id"] == carrier_id for c in read_resp.json())

    forbid_resp = await client.post(
        "/api/v1/carriers",
        json={"name": "Запрещённый"},
        headers=procurement_headers,
    )
    assert forbid_resp.status_code == 403

    # 7. Деактивация (soft delete) скрывает перевозчика от не-менеджера
    del_resp = await client.delete(f"/api/v1/carriers/{carrier_id}", headers=auth_headers)
    assert del_resp.status_code == 204

    read_after = await client.get("/api/v1/carriers", headers=procurement_headers)
    assert all(c["id"] != carrier_id for c in read_after.json())
