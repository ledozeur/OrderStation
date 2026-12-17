import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.order import Order, OrderLine, OrderStatus
from app.models.user import User, UserRole
from app.services import order_service
from app.utils.order_number import format_order_number
from app.utils.security import hash_password

URL = "/api/v1/orders"
YEAR = date.today().year


def number(sequence: int) -> str:
    """Номер заказа за текущий год: number(3) -> ORD-<год>-00003."""
    return format_order_number(YEAR, sequence)


async def create_customer(client: AsyncClient, headers: dict[str, str], name: str) -> str:
    response = await client.post("/api/v1/customers", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create_order(
    client: AsyncClient, headers: dict[str, str], customer_id: str, **extra: str
) -> dict:
    """Создаёт заказ и возвращает JSON ответа (проверяя, что вернулся 201)."""
    response = await client.post(URL, headers=headers, json={"customer_id": customer_id, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def set_status(
    session_factory: async_sessionmaker[AsyncSession], order_id: str, new_status: OrderStatus
) -> None:
    """Меняет статус заказа напрямую в базе: confirm/cancel через API появятся позже."""
    async with session_factory() as session:
        order = await session.get(Order, uuid.UUID(order_id))
        assert order is not None
        order.status = new_status
        await session.commit()


@pytest_asyncio.fixture
async def customer_id(client: AsyncClient, auth_headers: dict[str, str]) -> str:
    return await create_customer(client, auth_headers, "АвиаТех")


@pytest_asyncio.fixture
async def viewer_headers(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> dict[str, str]:
    """Заголовки авторизации пользователя с ролью viewer (только чтение)."""
    async with session_factory() as session:
        session.add(
            User(
                email="viewer@example.com",
                hashed_password=hash_password("viewer"),
                full_name="Demo Viewer",
                role=UserRole.viewer,
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "viewer@example.com", "password": "viewer"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# --- Создание ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_order_returns_draft_with_number(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    assert order["number"] == number(1)
    assert order["status"] == "draft"
    assert order["order_type"] == "custom"
    assert order["customer_id"] == customer_id
    assert order["template_id"] is None
    assert order["deadline_date"] is None
    assert order["description"] is None
    assert order["confirmed_at"] is None
    assert order["id"]
    assert order["created_at"]


@pytest.mark.asyncio
async def test_create_order_with_deadline_and_description(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(
        client,
        auth_headers,
        customer_id,
        deadline_date="2026-12-31",
        description="Партия из 10 дронов",
    )

    assert order["deadline_date"] == "2026-12-31"
    assert order["description"] == "Партия из 10 дронов"
    fetched = await client.get(f"{URL}/{order['id']}", headers=auth_headers)
    assert fetched.json()["deadline_date"] == "2026-12-31"


@pytest.mark.asyncio
async def test_create_orders_get_sequential_unique_numbers(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    numbers = [(await create_order(client, auth_headers, customer_id))["number"] for _ in range(3)]

    assert numbers == [number(1), number(2), number(3)]
    assert re.fullmatch(rf"ORD-{YEAR}-\d{{5}}", numbers[0])


@pytest.mark.asyncio
async def test_create_order_unknown_customer_returns_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(URL, headers=auth_headers, json={"customer_id": str(uuid.uuid4())})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_create_order_without_customer_returns_422(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.post(URL, headers=auth_headers, json={"description": "Без заказчика"})
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [{"customer_id": "не-uuid"}, {"deadline_date": "31.12.2026"}, {"deadline_date": "завтра"}],
)
async def test_create_order_invalid_values_return_422(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str, extra: dict[str, str]
) -> None:
    response = await client.post(
        URL, headers=auth_headers, json={"customer_id": customer_id, **extra}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_order_retries_when_number_is_taken(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Если параллельный запрос занял номер, создание повторяется с новым номером."""
    first = await create_order(client, auth_headers, customer_id)
    proposed = iter([first["number"], number(2)])

    async def fake_generate(db: AsyncSession) -> str:
        return next(proposed)

    monkeypatch.setattr(order_service, "generate_order_number", fake_generate)

    second = await create_order(client, auth_headers, customer_id)

    assert second["number"] == number(2)


@pytest.mark.asyncio
async def test_create_order_returns_409_when_number_cannot_be_issued(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await create_order(client, auth_headers, customer_id)

    async def always_taken(db: AsyncSession) -> str:
        return first["number"]

    monkeypatch.setattr(order_service, "generate_order_number", always_taken)

    response = await client.post(URL, headers=auth_headers, json={"customer_id": customer_id})

    assert response.status_code == 409
    listed = await client.get(URL, headers=auth_headers)
    assert len(listed.json()) == 1


# --- Чтение -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_order_by_id(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    created = await create_order(client, auth_headers, customer_id)

    response = await client.get(f"{URL}/{created['id']}", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == created


@pytest.mark.asyncio
async def test_get_order_not_found(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    response = await client.get(f"{URL}/{uuid.uuid4()}", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_order_invalid_id_returns_422(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get(f"{URL}/не-uuid", headers=auth_headers)
    assert response.status_code == 422


# --- Реестр: список, фильтры, пагинация ---------------------------------------------------


@pytest.mark.asyncio
async def test_list_orders_returns_newest_first(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    for _ in range(3):
        await create_order(client, auth_headers, customer_id)

    response = await client.get(URL, headers=auth_headers)

    assert response.status_code == 200
    assert [row["number"] for row in response.json()] == [number(3), number(2), number(1)]


@pytest.mark.asyncio
async def test_list_orders_empty(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    response = await client.get(URL, headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_list_orders_filter_by_status(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    draft = await create_order(client, auth_headers, customer_id)
    confirmed = await create_order(client, auth_headers, customer_id)
    cancelled = await create_order(client, auth_headers, customer_id)
    await set_status(session_factory, confirmed["id"], OrderStatus.confirmed)
    await set_status(session_factory, cancelled["id"], OrderStatus.cancelled)

    async def numbers_with(order_status: str) -> list[str]:
        response = await client.get(f"{URL}?status={order_status}", headers=auth_headers)
        assert response.status_code == 200, response.text
        return [row["number"] for row in response.json()]

    assert await numbers_with("draft") == [draft["number"]]
    assert await numbers_with("confirmed") == [confirmed["number"]]
    assert await numbers_with("cancelled") == [cancelled["number"]]
    assert await numbers_with("completed") == []


@pytest.mark.asyncio
async def test_list_orders_filter_by_customer(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    other_customer_id = await create_customer(client, auth_headers, "Беспилотные системы")
    first = await create_order(client, auth_headers, customer_id)
    second = await create_order(client, auth_headers, other_customer_id)
    third = await create_order(client, auth_headers, customer_id)

    async def numbers_of(customer: str) -> list[str]:
        response = await client.get(f"{URL}?customer_id={customer}", headers=auth_headers)
        assert response.status_code == 200, response.text
        return [row["number"] for row in response.json()]

    assert await numbers_of(customer_id) == [third["number"], first["number"]]
    assert await numbers_of(other_customer_id) == [second["number"]]
    assert await numbers_of(str(uuid.uuid4())) == []


@pytest.mark.asyncio
async def test_list_orders_pagination(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    for _ in range(5):
        await create_order(client, auth_headers, customer_id)

    async def numbers_on(query: str) -> list[str]:
        response = await client.get(f"{URL}{query}", headers=auth_headers)
        assert response.status_code == 200, response.text
        return [row["number"] for row in response.json()]

    assert await numbers_on("?limit=2") == [number(5), number(4)]
    assert await numbers_on("?limit=2&offset=2") == [number(3), number(2)]
    assert await numbers_on("?limit=2&offset=4") == [number(1)]
    assert await numbers_on("?limit=2&offset=10") == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    ["?limit=0", "?limit=101", "?offset=-1", "?status=unknown", "?customer_id=не-uuid"],
)
async def test_list_orders_invalid_params_return_422(
    client: AsyncClient, auth_headers: dict[str, str], query: str
) -> None:
    response = await client.get(f"{URL}{query}", headers=auth_headers)
    assert response.status_code == 422


# --- Изменение (только draft) -----------------------------------------------------------


@pytest.mark.asyncio
async def test_patch_draft_order(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id, description="Черновик")

    response = await client.patch(
        f"{URL}/{order['id']}",
        headers=auth_headers,
        json={"description": "Партия из 10 дронов", "deadline_date": "2026-12-31"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["description"] == "Партия из 10 дронов"
    assert body["deadline_date"] == "2026-12-31"
    # Номер, статус и заказчик, которых не было в запросе, не меняются.
    assert body["number"] == order["number"]
    assert body["status"] == "draft"
    assert body["customer_id"] == customer_id


@pytest.mark.asyncio
async def test_patch_draft_order_changes_customer(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    other_customer_id = await create_customer(client, auth_headers, "Беспилотные системы")
    order = await create_order(client, auth_headers, customer_id)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"customer_id": other_customer_id}
    )

    assert response.status_code == 200
    assert response.json()["customer_id"] == other_customer_id


@pytest.mark.asyncio
async def test_patch_draft_order_can_clear_deadline(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id, deadline_date="2026-12-31")

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"deadline_date": None}
    )

    assert response.status_code == 200
    assert response.json()["deadline_date"] is None


@pytest.mark.asyncio
async def test_patch_order_unknown_customer_returns_404(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"customer_id": str(uuid.uuid4())}
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_patch_order_null_customer_returns_422(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"customer_id": None}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_patch_order_invalid_deadline_returns_422(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"deadline_date": "завтра"}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_patch_order_not_found(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    response = await client.patch(
        f"{URL}/{uuid.uuid4()}", headers=auth_headers, json={"description": "X"}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "locked_status",
    [
        OrderStatus.confirmed,
        OrderStatus.in_procurement,
        OrderStatus.completed,
        OrderStatus.cancelled,
    ],
)
async def test_patch_order_not_in_draft_returns_409(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    session_factory: async_sessionmaker[AsyncSession],
    locked_status: OrderStatus,
) -> None:
    order = await create_order(client, auth_headers, customer_id, description="Исходное")
    await set_status(session_factory, order["id"], locked_status)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=auth_headers, json={"description": "Новое"}
    )

    assert response.status_code == 409
    unchanged = await client.get(f"{URL}/{order['id']}", headers=auth_headers)
    assert unchanged.json()["description"] == "Исходное"


# --- Права доступа ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_orders_require_authentication(client: AsyncClient) -> None:
    response = await client.get(URL)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_viewer_can_read_orders(
    client: AsyncClient,
    auth_headers: dict[str, str],
    viewer_headers: dict[str, str],
    customer_id: str,
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    listed = await client.get(URL, headers=viewer_headers)
    fetched = await client.get(f"{URL}/{order['id']}", headers=viewer_headers)

    assert listed.status_code == 200
    assert fetched.status_code == 200


@pytest.mark.asyncio
async def test_viewer_cannot_create_order(
    client: AsyncClient, viewer_headers: dict[str, str], customer_id: str
) -> None:
    response = await client.post(URL, headers=viewer_headers, json={"customer_id": customer_id})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_viewer_cannot_update_order(
    client: AsyncClient,
    auth_headers: dict[str, str],
    viewer_headers: dict[str, str],
    customer_id: str,
) -> None:
    order = await create_order(client, auth_headers, customer_id)

    response = await client.patch(
        f"{URL}/{order['id']}", headers=viewer_headers, json={"description": "Чужое"}
    )

    assert response.status_code == 403


def days(offset: int) -> str:
    """Дата относительно сегодня в формате ГГГГ-ММ-ДД: days(-1) — вчера."""
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.mark.asyncio
async def test_list_orders_overdue_returns_only_past_deadlines(
    client: AsyncClient, auth_headers: dict[str, str], customer_id: str
) -> None:
    past = await create_order(client, auth_headers, customer_id, deadline_date=days(-1))
    await create_order(client, auth_headers, customer_id, deadline_date=days(0))
    await create_order(client, auth_headers, customer_id, deadline_date=days(5))
    await create_order(client, auth_headers, customer_id)  # без срока

    response = await client.get(f"{URL}?overdue=true", headers=auth_headers)

    assert response.status_code == 200
    # Срок «сегодня» ещё не просрочен, заказ без срока тоже.
    assert [row["number"] for row in response.json()] == [past["number"]]

    # overdue=false фильтр не применяет.
    everything = await client.get(f"{URL}?overdue=false", headers=auth_headers)
    assert len(everything.json()) == 4


@pytest.mark.asyncio
async def test_list_orders_overdue_excludes_closed_orders(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    draft = await create_order(client, auth_headers, customer_id, deadline_date=days(-3))
    in_procurement = await create_order(client, auth_headers, customer_id, deadline_date=days(-3))
    completed = await create_order(client, auth_headers, customer_id, deadline_date=days(-3))
    cancelled = await create_order(client, auth_headers, customer_id, deadline_date=days(-3))
    await set_status(session_factory, in_procurement["id"], OrderStatus.in_procurement)
    await set_status(session_factory, completed["id"], OrderStatus.completed)
    await set_status(session_factory, cancelled["id"], OrderStatus.cancelled)

    response = await client.get(f"{URL}?overdue=true", headers=auth_headers)

    assert response.status_code == 200
    assert {row["number"] for row in response.json()} == {
        draft["number"],
        in_procurement["number"],
    }


async def add_line(session_factory, order_id: str, part_id: str) -> None:
    async with session_factory() as session:
        session.add(OrderLine(order_id=uuid.UUID(order_id), part_id=uuid.UUID(part_id)))
        await session.commit()


@pytest.mark.asyncio
async def test_confirm_order(client, auth_headers, customer_id, session_factory) -> None:
    order = await create_order(client, auth_headers, customer_id)
    part = await client.post(
        "/api/v1/parts", headers=auth_headers, json={"sku": "P-1", "name": "Д"}
    )
    await add_line(session_factory, order["id"], part.json()["id"])

    response = await client.post(f"{URL}/{order['id']}/confirm", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "confirmed"
    assert response.json()["confirmed_at"] is not None


@pytest.mark.asyncio
async def test_confirm_order_without_lines_returns_422(client, auth_headers, customer_id) -> None:
    order = await create_order(client, auth_headers, customer_id)
    response = await client.post(f"{URL}/{order['id']}/confirm", headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_confirm_twice_returns_409(
    client, auth_headers, customer_id, session_factory
) -> None:
    order = await create_order(client, auth_headers, customer_id)
    await set_status(session_factory, order["id"], OrderStatus.confirmed)
    response = await client.post(f"{URL}/{order['id']}/confirm", headers=auth_headers)
    assert response.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "src", [OrderStatus.draft, OrderStatus.confirmed, OrderStatus.in_procurement]
)
async def test_cancel_allowed_statuses(
    client, auth_headers, customer_id, session_factory, src
) -> None:
    order = await create_order(client, auth_headers, customer_id)
    await set_status(session_factory, order["id"], src)
    response = await client.post(f"{URL}/{order['id']}/cancel", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("src", [OrderStatus.completed, OrderStatus.cancelled])
async def test_cancel_closed_order_returns_409(
    client, auth_headers, customer_id, session_factory, src
) -> None:
    order = await create_order(client, auth_headers, customer_id)
    await set_status(session_factory, order["id"], src)
    response = await client.post(f"{URL}/{order['id']}/cancel", headers=auth_headers)
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_confirm_and_cancel_forbidden_for_viewer(
    client, auth_headers, viewer_headers, customer_id
) -> None:
    order = await create_order(client, auth_headers, customer_id)
    for action in ("confirm", "cancel"):
        response = await client.post(f"{URL}/{order['id']}/{action}", headers=viewer_headers)
        assert response.status_code == 403


# --- Ручные позиции  ------------------------------------------------------------------


async def create_part(client: AsyncClient, headers: dict[str, str], sku: str) -> str:
    response = await client.post(
        "/api/v1/parts", headers=headers, json={"sku": sku, "name": f"Деталь {sku}"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def post_line(
    client: AsyncClient,
    headers: dict[str, str],
    order_id: str,
    part_id: str,
    quantity: float = 1,
    **extra: str | None,
) -> Response:
    return await client.post(
        f"{URL}/{order_id}/lines",
        headers=headers,
        json={"part_id": part_id, "quantity": quantity, **extra},
    )


def line_url(order_id: str, line_id: str) -> str:
    return f"{URL}/{order_id}/lines/{line_id}"


async def get_lines(client: AsyncClient, headers: dict[str, str], order_id: str) -> list[dict]:
    response = await client.get(f"{URL}/{order_id}/lines", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def qty(value: object) -> Decimal:
    """Количество из JSON (строка или число) как Decimal: '2.500' == '2.5'."""
    return Decimal(str(value))


@pytest_asyncio.fixture
async def draft_order(client: AsyncClient, auth_headers: dict[str, str], customer_id: str) -> dict:
    return await create_order(client, auth_headers, customer_id)


@pytest_asyncio.fixture
async def part_id(client: AsyncClient, auth_headers: dict[str, str]) -> str:
    return await create_part(client, auth_headers, "MOT-2216")


@pytest_asyncio.fixture
async def procurement_headers(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]
) -> dict[str, str]:
    """Заголовки авторизации пользователя с ролью procurement."""
    async with session_factory() as session:
        session.add(
            User(
                email="procurement@example.com",
                hashed_password=hash_password("procurement"),
                full_name="Demo Procurement",
                role=UserRole.procurement,
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "procurement@example.com", "password": "procurement"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# 1. POST


@pytest.mark.asyncio
async def test_add_manual_line_returns_201_and_is_listed(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    response = await post_line(client, auth_headers, draft_order["id"], part_id, 2.5, note="Срочно")

    assert response.status_code == 201, response.text
    line = response.json()
    assert line["order_id"] == draft_order["id"]
    assert line["part_id"] == part_id
    assert line["part_sku"] == "MOT-2216"
    assert line["part_name"] == "Деталь MOT-2216"
    assert qty(line["quantity"]) == Decimal("2.5")
    assert line["source"] == "manual"
    assert line["procurement_status"] == "not_ordered"
    assert line["note"] == "Срочно"
    assert line["supplier_name"] is None
    assert line["ordered_at"] is None

    # GET /lines видит ту же строку.
    lines = await get_lines(client, auth_headers, draft_order["id"])
    assert [row["id"] for row in lines] == [line["id"]]
    assert lines[0]["source"] == "manual"
    assert lines[0]["part_sku"] == "MOT-2216"


@pytest.mark.asyncio
async def test_add_manual_line_without_note(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    response = await post_line(client, auth_headers, draft_order["id"], part_id)

    assert response.status_code == 201, response.text
    assert response.json()["note"] is None


@pytest.mark.asyncio
async def test_same_part_can_be_added_twice(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    first = await post_line(client, auth_headers, draft_order["id"], part_id, 1)
    second = await post_line(client, auth_headers, draft_order["id"], part_id, 3)

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["id"] != second.json()["id"]
    lines = await get_lines(client, auth_headers, draft_order["id"])
    assert sorted(qty(row["quantity"]) for row in lines) == [Decimal("1"), Decimal("3")]


# 2. confirm


@pytest.mark.asyncio
async def test_order_with_only_manual_line_can_be_confirmed(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    await post_line(client, auth_headers, draft_order["id"], part_id)

    response = await client.post(f"{URL}/{draft_order['id']}/confirm", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "confirmed"
    assert response.json()["confirmed_at"] is not None


# 3. PATCH


@pytest.mark.asyncio
async def test_patch_line_changes_quantity_and_note(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    line = (await post_line(client, auth_headers, draft_order["id"], part_id, 2)).json()

    response = await client.patch(
        line_url(draft_order["id"], line["id"]),
        headers=auth_headers,
        json={"quantity": 5, "note": "Новое примечание"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert qty(body["quantity"]) == Decimal("5")
    assert body["note"] == "Новое примечание"
    assert body["part_sku"] == "MOT-2216"
    assert body["source"] == "manual"
    lines = await get_lines(client, auth_headers, draft_order["id"])
    assert qty(lines[0]["quantity"]) == Decimal("5")
    assert lines[0]["note"] == "Новое примечание"


@pytest.mark.asyncio
async def test_patch_note_null_clears_note_and_keeps_quantity(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    line = (
        await post_line(client, auth_headers, draft_order["id"], part_id, 4, note="Было")
    ).json()

    response = await client.patch(
        line_url(draft_order["id"], line["id"]), headers=auth_headers, json={"note": None}
    )

    assert response.status_code == 200, response.text
    assert response.json()["note"] is None
    assert qty(response.json()["quantity"]) == Decimal("4")


@pytest.mark.asyncio
async def test_patch_only_quantity_keeps_note(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    line = (
        await post_line(client, auth_headers, draft_order["id"], part_id, 4, note="Остаётся")
    ).json()

    response = await client.patch(
        line_url(draft_order["id"], line["id"]), headers=auth_headers, json={"quantity": 6}
    )

    assert response.status_code == 200, response.text
    assert qty(response.json()["quantity"]) == Decimal("6")
    assert response.json()["note"] == "Остаётся"


@pytest.mark.asyncio
async def test_patch_template_line_is_allowed(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    template = await client.post(
        "/api/v1/bom-templates", headers=auth_headers, json={"code": "TPL-1", "name": "Шаблон"}
    )
    template_id = template.json()["id"]
    item = await client.post(
        f"/api/v1/bom-templates/{template_id}/items",
        headers=auth_headers,
        json={"part_id": part_id, "quantity": 4},
    )
    assert item.status_code == 201, item.text
    applied = await client.post(
        f"{URL}/{draft_order['id']}/apply-template",
        headers=auth_headers,
        json={"template_id": template_id},
    )
    assert applied.status_code == 200, applied.text
    line = (await get_lines(client, auth_headers, draft_order["id"]))[0]
    assert line["source"] == "template"

    response = await client.patch(
        line_url(draft_order["id"], line["id"]),
        headers=auth_headers,
        json={"quantity": 7, "note": "Правка шаблонной строки"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["source"] == "template"
    assert qty(response.json()["quantity"]) == Decimal("7")
    assert response.json()["note"] == "Правка шаблонной строки"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{"quantity": 0}, {"quantity": -1}, {"quantity": None}])
async def test_patch_line_invalid_quantity_returns_422(
    client: AsyncClient,
    auth_headers: dict[str, str],
    draft_order: dict,
    part_id: str,
    body: dict,
) -> None:
    line = (await post_line(client, auth_headers, draft_order["id"], part_id, 2)).json()

    response = await client.patch(
        line_url(draft_order["id"], line["id"]), headers=auth_headers, json=body
    )

    assert response.status_code == 422
    lines = await get_lines(client, auth_headers, draft_order["id"])
    assert qty(lines[0]["quantity"]) == Decimal("2")


# 4. DELETE


@pytest.mark.asyncio
async def test_delete_line_returns_204_and_repeat_returns_404(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    line = (await post_line(client, auth_headers, draft_order["id"], part_id)).json()
    url = line_url(draft_order["id"], line["id"])

    deleted = await client.delete(url, headers=auth_headers)

    assert deleted.status_code == 204
    assert deleted.content == b""
    assert await get_lines(client, auth_headers, draft_order["id"]) == []

    again = await client.delete(url, headers=auth_headers)
    assert again.status_code == 404
    assert again.json()["detail"] == "Позиция не найдена"


# 5. Ошибки


@pytest.mark.asyncio
async def test_add_line_unknown_part_returns_404(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict
) -> None:
    response = await post_line(client, auth_headers, draft_order["id"], str(uuid.uuid4()))

    assert response.status_code == 404
    assert response.json()["detail"] == "Запчасть не найдена"


@pytest.mark.asyncio
async def test_add_line_inactive_part_returns_409(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    archived = await client.delete(f"/api/v1/parts/{part_id}", headers=auth_headers)
    assert archived.status_code == 204

    response = await post_line(client, auth_headers, draft_order["id"], part_id)

    assert response.status_code == 409
    assert response.json()["detail"] == "Нельзя добавить неактивную запчасть"
    assert await get_lines(client, auth_headers, draft_order["id"]) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "override",
    [
        {"quantity": 0},
        {"quantity": -1},
        {"quantity": "abc"},
        {"quantity": None},
        {"quantity": 1.0005},  # больше трёх знаков после запятой
        {"part_id": "не-uuid"},
    ],
)
async def test_add_line_invalid_body_returns_422(
    client: AsyncClient,
    auth_headers: dict[str, str],
    draft_order: dict,
    part_id: str,
    override: dict,
) -> None:
    body = {"part_id": part_id, "quantity": 1, **override}

    response = await client.post(
        f"{URL}/{draft_order['id']}/lines", headers=auth_headers, json=body
    )

    assert response.status_code == 422
    assert await get_lines(client, auth_headers, draft_order["id"]) == []


@pytest.mark.asyncio
async def test_add_line_without_quantity_returns_422(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict, part_id: str
) -> None:
    response = await client.post(
        f"{URL}/{draft_order['id']}/lines", headers=auth_headers, json={"part_id": part_id}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "locked_status",
    [
        OrderStatus.confirmed,
        OrderStatus.in_procurement,
        OrderStatus.completed,
        OrderStatus.cancelled,
    ],
)
async def test_line_changes_in_non_draft_order_return_409(
    client: AsyncClient,
    auth_headers: dict[str, str],
    draft_order: dict,
    part_id: str,
    session_factory: async_sessionmaker[AsyncSession],
    locked_status: OrderStatus,
) -> None:
    order_id = draft_order["id"]
    line = (await post_line(client, auth_headers, order_id, part_id, 3)).json()
    await set_status(session_factory, order_id, locked_status)

    added = await post_line(client, auth_headers, order_id, part_id)
    patched = await client.patch(
        line_url(order_id, line["id"]), headers=auth_headers, json={"quantity": 9}
    )
    deleted = await client.delete(line_url(order_id, line["id"]), headers=auth_headers)

    assert (added.status_code, patched.status_code, deleted.status_code) == (409, 409, 409)
    # Данные не изменились: одна исходная строка с исходным количеством.
    lines = await get_lines(client, auth_headers, order_id)
    assert len(lines) == 1
    assert qty(lines[0]["quantity"]) == Decimal("3")


@pytest.mark.asyncio
async def test_line_changes_require_manager_role(
    client: AsyncClient,
    auth_headers: dict[str, str],
    viewer_headers: dict[str, str],
    procurement_headers: dict[str, str],
    draft_order: dict,
    part_id: str,
) -> None:
    order_id = draft_order["id"]
    line = (await post_line(client, auth_headers, order_id, part_id, 3)).json()

    for headers in (viewer_headers, procurement_headers):
        added = await post_line(client, headers, order_id, part_id)
        patched = await client.patch(
            line_url(order_id, line["id"]), headers=headers, json={"quantity": 9}
        )
        deleted = await client.delete(line_url(order_id, line["id"]), headers=headers)
        assert (added.status_code, patched.status_code, deleted.status_code) == (403, 403, 403)

    lines = await get_lines(client, auth_headers, order_id)
    assert len(lines) == 1
    assert qty(lines[0]["quantity"]) == Decimal("3")


@pytest.mark.asyncio
async def test_line_changes_without_token_return_401(
    client: AsyncClient, draft_order: dict
) -> None:
    order_id, line_id = draft_order["id"], str(uuid.uuid4())

    added = await client.post(
        f"{URL}/{order_id}/lines", json={"part_id": str(uuid.uuid4()), "quantity": 1}
    )
    patched = await client.patch(line_url(order_id, line_id), json={"quantity": 1})
    deleted = await client.delete(line_url(order_id, line_id))

    assert (added.status_code, patched.status_code, deleted.status_code) == (401, 401, 401)


@pytest.mark.asyncio
async def test_line_changes_unknown_order_return_404(
    client: AsyncClient, auth_headers: dict[str, str], part_id: str
) -> None:
    order_id = str(uuid.uuid4())

    added = await post_line(client, auth_headers, order_id, part_id)
    patched = await client.patch(
        line_url(order_id, str(uuid.uuid4())), headers=auth_headers, json={"quantity": 1}
    )
    deleted = await client.delete(line_url(order_id, str(uuid.uuid4())), headers=auth_headers)

    for response in (added, patched, deleted):
        assert response.status_code == 404
        assert response.json()["detail"] == "Заказ не найден"


@pytest.mark.asyncio
async def test_unknown_line_id_returns_404(
    client: AsyncClient, auth_headers: dict[str, str], draft_order: dict
) -> None:
    url = line_url(draft_order["id"], str(uuid.uuid4()))

    patched = await client.patch(url, headers=auth_headers, json={"quantity": 1})
    deleted = await client.delete(url, headers=auth_headers)

    for response in (patched, deleted):
        assert response.status_code == 404
        assert response.json()["detail"] == "Позиция не найдена"


@pytest.mark.asyncio
async def test_line_of_another_order_returns_404_and_stays_intact(
    client: AsyncClient,
    auth_headers: dict[str, str],
    customer_id: str,
    draft_order: dict,
    part_id: str,
) -> None:
    other_order = await create_order(client, auth_headers, customer_id)
    foreign_line = (await post_line(client, auth_headers, other_order["id"], part_id, 2)).json()

    url = line_url(draft_order["id"], foreign_line["id"])
    patched = await client.patch(url, headers=auth_headers, json={"quantity": 9})
    deleted = await client.delete(url, headers=auth_headers)

    assert (patched.status_code, deleted.status_code) == (404, 404)
    lines = await get_lines(client, auth_headers, other_order["id"])
    assert len(lines) == 1
    assert qty(lines[0]["quantity"]) == Decimal("2")


# Регрессия: новый PATCH /lines/{line_id} не должен перехватывать procurement-bulk.


@pytest.mark.asyncio
async def test_procurement_bulk_route_is_not_shadowed(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.patch(
        f"{URL}/{uuid.uuid4()}/lines/procurement-bulk",
        headers=auth_headers,
        json=[{"line_id": str(uuid.uuid4()), "procurement_status": "ordered"}],
    )

    # Из procurement.py: «Заказ не найден». Если бы маршрут перехватили, пришёл бы 422.
    assert response.status_code == 404
    assert response.json()["detail"] == "Заказ не найден"
