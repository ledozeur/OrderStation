from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.customer import Customer
from app.models.order import (
    Order,
    OrderLine,
    OrderLineSource,
    OrderStatus,
    OrderType,
    ProcurementStatus,
)
from app.models.part import Part
from app.schemas.order import OrderCreate, OrderLineCreate, OrderLineUpdate, OrderUpdate
from app.schemas.procurement import OrderLineRead
from app.services import bom_service
from app.services.reporting_service import overdue_clause
from app.utils.order_number import generate_order_number

# Сколько раз пробуем выдать номер, если параллельный запрос успел занять такой же.
NUMBER_ATTEMPTS = 3


async def list_orders(
    db: AsyncSession,
    *,
    order_status: OrderStatus | None = None,
    customer_id: UUID | None = None,
    overdue: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[Order]:
    stmt = select(Order)
    if order_status is not None:
        stmt = stmt.where(Order.status == order_status)
    if customer_id is not None:
        stmt = stmt.where(Order.customer_id == customer_id)
    if overdue:
        # Тот же критерий, что в отчёте /reports/deadlines (K-W3-01).
        stmt = stmt.where(overdue_clause(date.today()))
    # Сначала новые. Номер вторым ключом: created_at у заказов из одной секунды совпадает.
    stmt = stmt.order_by(Order.created_at.desc(), Order.number.desc()).offset(offset).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_order_or_404(db: AsyncSession, order_id: UUID) -> Order:
    order = await db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Заказ не найден")
    return order


async def _ensure_customer_exists(db: AsyncSession, customer_id: UUID) -> None:
    if await db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Заказчик не найден")


async def create_order(db: AsyncSession, payload: OrderCreate) -> Order:
    """Создаёт заказ в статусе draft и выдаёт ему номер ORD-YYYY-NNNNN.

    Два параллельных запроса могут подобрать один и тот же номер. Тогда `flush` второго
    падает на уникальном индексе `orders.number`: откатываем транзакцию и пробуем снова.
    """
    await _ensure_customer_exists(db, payload.customer_id)

    for _ in range(NUMBER_ATTEMPTS):
        order = Order(
            number=await generate_order_number(db),
            status=OrderStatus.draft,
            **payload.model_dump(),
        )
        db.add(order)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            continue
        await db.refresh(order)
        return order

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Не удалось выдать номер заказа, повторите запрос",
    )


async def update_order(db: AsyncSession, order_id: UUID, payload: OrderUpdate) -> Order:
    """Меняет срок, описание или заказчика. Разрешено только для заказа в статусе draft."""
    order = await get_order_or_404(db, order_id)
    if order.status != OrderStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Редактировать можно только заказ в статусе draft, сейчас: {order.status}",
        )

    data = payload.model_dump(exclude_unset=True)
    if "customer_id" in data:
        await _ensure_customer_exists(db, data["customer_id"])

    for key, value in data.items():
        setattr(order, key, value)
    await db.flush()
    await db.refresh(order)
    return order


async def confirm_order(db: AsyncSession, order_id: UUID) -> Order:
    """draft -> confirmed. Нужна хотя бы одна строка. Ставит confirmed_at."""
    order = await get_order_or_404(db, order_id)
    if order.status != OrderStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Подтвердить можно только заказ в статусе draft, сейчас: {order.status}",
        )
    lines_count = await db.scalar(
        select(func.count()).select_from(OrderLine).where(OrderLine.order_id == order.id)
    )
    if not lines_count:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Нельзя подтвердить заказ без позиций",
        )
    order.status = OrderStatus.confirmed
    order.confirmed_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(order)
    return order


CANCELLABLE_STATUSES = (OrderStatus.draft, OrderStatus.confirmed, OrderStatus.in_procurement)


async def cancel_order(db: AsyncSession, order_id: UUID) -> Order:
    """draft / confirmed / in_procurement -> cancelled. Из completed и cancelled нельзя."""
    order = await get_order_or_404(db, order_id)
    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Отменить можно заказ в статусе draft, confirmed или in_procurement, "
            f"сейчас: {order.status}",
        )
    order.status = OrderStatus.cancelled
    await db.flush()
    await db.refresh(order)
    return order


async def apply_template(db: AsyncSession, order_id: UUID, template_id: UUID) -> Order:
    """Копирует позиции шаблона BOM в строки заказа (source=template). Только для draft.

    Что копируется: каждая позиция шаблона становится строкой заказа с тем же part_id,
    количеством и примечанием, procurement_status=not_ordered. Необязательные позиции
    (is_optional) копируются тоже: в OrderLine нет такого признака, решать, что из них
    не нужно, будет менеджер.

    Повторный apply ЗАМЕНЯЕТ результат предыдущего: старые строки с source=template
    удаляются и создаются заново по выбранному шаблону. Строки source=manual не
    трогаются. Так менеджер может исправить ошибочно выбранный шаблон, пока заказ в draft,
    а повторный apply того же шаблона не дублирует строки.

    Защита от потери данных: если по какой-то строке из шаблона закупка уже начата
    (procurement_status != not_ordered), заменять нельзя, будет 409.

    Заказ получает template_id и тип standard (по умолчанию заказ создаётся как custom).
    """
    order = await get_order_or_404(db, order_id)
    if order.status != OrderStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Применить шаблон можно только к заказу в статусе draft, сейчас: {order.status}"
            ),
        )

    template = await bom_service.get_template_or_404(db, template_id)
    if not template.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Шаблон BOM неактивен, применить его нельзя",
        )

    old_lines = (
        await db.scalars(
            select(OrderLine).where(
                OrderLine.order_id == order.id, OrderLine.source == OrderLineSource.template
            )
        )
    ).all()
    if any(line.procurement_status != ProcurementStatus.not_ordered for line in old_lines):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя заменить шаблон: по его строкам уже начаты закупки",
        )

    for line in old_lines:
        await db.delete(line)
    for item in template.items:
        db.add(
            OrderLine(
                order_id=order.id,
                part_id=item.part_id,
                quantity=item.quantity,
                source=OrderLineSource.template,
                note=item.note,
            )
        )
    order.template_id = template.id
    order.order_type = OrderType.standard
    await db.flush()

    return await get_order_with_lines(db, order.id)


async def get_order_with_lines(db: AsyncSession, order_id: UUID) -> Order:
    """Заказ вместе со строками.

    Строки подгружаем явно: в async-сессии обращение к `order.lines` без загрузки падает
    с MissingGreenlet. Заказ уже лежит в сессии без строк, а `populate_existing` заставляет
    SQLAlchemy заново заполнить этот объект данными из базы, включая строки.
    """
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.lines))
        .where(Order.id == order_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def _get_draft_order(db: AsyncSession, order_id: UUID) -> Order:
    """Заказ для правки позиций: 404, если его нет, 409, если он не в draft."""
    order = await get_order_or_404(db, order_id)
    if order.status != OrderStatus.draft:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Менять позиции можно только в заказе в статусе draft, сейчас: {order.status}",
        )
    return order


async def _get_order_line_or_404(db: AsyncSession, order_id: UUID, line_id: UUID) -> OrderLine:
    """Позиция именно этого заказа: line_id чужого заказа даёт такой же 404."""
    line = await db.scalar(
        select(OrderLine).where(OrderLine.id == line_id, OrderLine.order_id == order_id)
    )
    if line is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Позиция не найдена")
    return line


def _line_read(line: OrderLine, part: Part) -> OrderLineRead:
    """Те же поля, что отдаёт GET /orders/{id}/lines, включая part_sku и part_name."""
    return OrderLineRead(
        id=line.id,
        order_id=line.order_id,
        part_id=line.part_id,
        part_sku=part.sku,
        part_name=part.name,
        quantity=line.quantity,
        source=line.source,
        procurement_status=line.procurement_status,
        supplier_name=line.supplier_name,
        ordered_at=line.ordered_at,
        expected_delivery_date=line.expected_delivery_date,
        actual_delivery_date=line.actual_delivery_date,
        note=line.note,
    )


async def add_manual_line(
    db: AsyncSession, order_id: UUID, payload: OrderLineCreate
) -> OrderLineRead:
    """Добавляет ручную позицию (source=manual, procurement_status=not_ordered).

    Одну и ту же запчасть можно добавить второй строкой: уникальности по part_id нет.
    """
    await _get_draft_order(db, order_id)

    part = await db.get(Part, payload.part_id)
    if part is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Запчасть не найдена")
    if not part.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя добавить неактивную запчасть",
        )

    line = OrderLine(
        order_id=order_id,
        part_id=part.id,
        quantity=payload.quantity,
        source=OrderLineSource.manual,
        procurement_status=ProcurementStatus.not_ordered,
        note=payload.note,
    )
    db.add(line)
    await db.flush()
    await db.refresh(line)
    return _line_read(line, part)


async def update_line(
    db: AsyncSession, order_id: UUID, line_id: UUID, payload: OrderLineUpdate
) -> OrderLineRead:
    """Меняет количество и/или примечание. Работает и для manual, и для template.

    Меняются только переданные поля, `"note": null` очищает примечание.
    """
    await _get_draft_order(db, order_id)
    line = await _get_order_line_or_404(db, order_id, line_id)

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(line, key, value)
    await db.flush()
    await db.refresh(line)

    part = await db.get(Part, line.part_id)
    assert part is not None  # part_id: внешний ключ с RESTRICT, запчасть не могла исчезнуть
    return _line_read(line, part)


async def delete_line(db: AsyncSession, order_id: UUID, line_id: UUID) -> None:
    """Удаляет позицию (manual или template) из заказа в draft."""
    await _get_draft_order(db, order_id)
    line = await _get_order_line_or_404(db, order_id, line_id)
    await db.delete(line)
    await db.flush()


async def sync_status_from_lines(db: AsyncSession, order_id: UUID) -> Order:
    """Приводит статус заказа в соответствие со строками (J-W3-01, K-W3-04).

    - confirmed -> in_procurement, когда хотя бы одна строка ушла в закупку
      (ordered / in_transit / received);
    - confirmed / in_procurement -> completed, когда все строки received или cancelled.
    draft, completed и cancelled не трогаем. Сам вызов транзакцию не коммитит.
    """
    order = await get_order_or_404(db, order_id)
    if order.status not in (OrderStatus.confirmed, OrderStatus.in_procurement):
        return order

    # В database.py стоит autoflush=False: без flush запрос не увидит
    # свежих изменений строки, сделанных в этой же транзакции.
    await db.flush()
    statuses = (
        await db.scalars(select(OrderLine.procurement_status).where(OrderLine.order_id == order_id))
    ).all()

    started = {ProcurementStatus.ordered, ProcurementStatus.in_transit, ProcurementStatus.received}
    if order.status == OrderStatus.confirmed and any(s in started for s in statuses):
        order.status = OrderStatus.in_procurement

    done = {ProcurementStatus.received, ProcurementStatus.cancelled}
    if statuses and all(s in done for s in statuses):
        order.status = OrderStatus.completed

    await db.flush()
    return order
