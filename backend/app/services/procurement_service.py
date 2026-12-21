import logging
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderLine, OrderStatus, ProcurementStatus
from app.models.part import Part
from app.schemas.procurement import OrderLineRead, ProcurementBulkItem
from app.services import max_notify, order_service

logger = logging.getLogger(__name__)

ALLOWED_PROCUREMENT_TRANSITIONS: dict[ProcurementStatus, set[ProcurementStatus]] = {
    ProcurementStatus.not_ordered: {
        ProcurementStatus.ordered,
        ProcurementStatus.cancelled,
    },
    ProcurementStatus.ordered: {
        ProcurementStatus.in_transit,
        ProcurementStatus.cancelled,
    },
    ProcurementStatus.in_transit: {
        ProcurementStatus.received,
        ProcurementStatus.cancelled,
    },
    ProcurementStatus.received: set(),
    ProcurementStatus.cancelled: set(),
}


def validate_procurement_transition(
    current_status: ProcurementStatus, new_status: ProcurementStatus
) -> None:
    if current_status == new_status:
        return
    allowed = ALLOWED_PROCUREMENT_TRANSITIONS.get(current_status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Недопустимый переход статуса закупки: "
                f"'{current_status.value}' -> '{new_status.value}'"
            ),
        )


def _ensure_order_allows_procurement(order: Order) -> None:
    if order.status not in {OrderStatus.confirmed, OrderStatus.in_procurement}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Вести закупку можно только для заказа в статусе confirmed или in_procurement, "
                f"сейчас: {order.status.value}"
            ),
        )


async def get_order_line_or_404(db: AsyncSession, order_id: UUID, line_id: UUID) -> OrderLine:
    stmt = select(OrderLine).where(
        OrderLine.id == line_id,
        OrderLine.order_id == order_id,
    )
    result = await db.execute(stmt)
    line = result.scalar_one_or_none()
    if line is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Позиция заказа не найдена",
        )
    return line


def _apply_line_procurement_changes(
    line: OrderLine,
    *,
    procurement_status: ProcurementStatus | None = None,
    supplier_name: str | None = None,
    expected_delivery_date: date | None = None,
    actual_delivery_date: date | None = None,
    note: str | None = None,
    fields_set: set[str] | None = None,
) -> None:
    updated_fields = fields_set or set()

    if procurement_status is not None:
        validate_procurement_transition(line.procurement_status, procurement_status)
        if (
            procurement_status == ProcurementStatus.ordered
            and line.procurement_status != ProcurementStatus.ordered
            and line.ordered_at is None
        ):
            line.ordered_at = datetime.now(UTC)
        if (
            procurement_status == ProcurementStatus.received
            and line.procurement_status != ProcurementStatus.received
            and actual_delivery_date is None
            and line.actual_delivery_date is None
        ):
            line.actual_delivery_date = datetime.now(UTC).date()
        line.procurement_status = procurement_status

    new_expected = (
        expected_delivery_date
        if ("expected_delivery_date" in updated_fields or expected_delivery_date is not None)
        else line.expected_delivery_date
    )
    if new_expected is not None and line.ordered_at is not None:
        if new_expected < line.ordered_at.date():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Ожидаемая дата доставки не может быть раньше даты заказа (ordered_at)",
            )

    if "supplier_name" in updated_fields or supplier_name is not None:
        line.supplier_name = supplier_name
    if "expected_delivery_date" in updated_fields or expected_delivery_date is not None:
        line.expected_delivery_date = expected_delivery_date
    if "actual_delivery_date" in updated_fields or actual_delivery_date is not None:
        line.actual_delivery_date = actual_delivery_date
    if "note" in updated_fields or note is not None:
        line.note = note


async def _notify_procurement_updated(db: AsyncSession, order: Order, line: OrderLine) -> None:
    part = await db.get(Part, line.part_id)
    sku = part.sku if part is not None else str(line.part_id)
    delivery_str = (
        line.expected_delivery_date.isoformat()
        if line.expected_delivery_date is not None
        else "не указана"
    )
    text = (
        f"Заказ {order.number} | Артикул: {sku} | "
        f"Статус: {line.procurement_status.value} | "
        f"Ожидаемая поставка: {delivery_str}"
    )
    try:
        await max_notify.notify(text)
    except Exception:
        logger.exception("Сбой при отправке уведомления MAX для позиции %s", line.id)


async def update_line_procurement(
    db: AsyncSession,
    order_id: UUID,
    line_id: UUID,
    *,
    procurement_status: ProcurementStatus | None = None,
    supplier_name: str | None = None,
    expected_delivery_date: date | None = None,
    actual_delivery_date: date | None = None,
    note: str | None = None,
    fields_set: set[str] | None = None,
) -> OrderLine:
    order = await order_service.get_order_or_404(db, order_id)
    line = await get_order_line_or_404(db, order_id, line_id)
    _ensure_order_allows_procurement(order)

    _apply_line_procurement_changes(
        line,
        procurement_status=procurement_status,
        supplier_name=supplier_name,
        expected_delivery_date=expected_delivery_date,
        actual_delivery_date=actual_delivery_date,
        note=note,
        fields_set=fields_set,
    )
    await db.flush()
    await order_service.sync_status_from_lines(db, order_id)
    await db.commit()
    await db.refresh(line)
    await _notify_procurement_updated(db, order, line)
    return line


async def bulk_update_line_procurement(
    db: AsyncSession,
    order_id: UUID,
    items: list[ProcurementBulkItem],
) -> list[OrderLine]:
    if len({item.line_id for item in items}) != len(items):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="В списке массового обновления есть дублирующиеся line_id",
        )

    order = await order_service.get_order_or_404(db, order_id)
    _ensure_order_allows_procurement(order)

    updated_lines: list[OrderLine] = []
    for item in items:
        line = await get_order_line_or_404(db, order_id, item.line_id)
        _apply_line_procurement_changes(
            line,
            procurement_status=item.procurement_status,
            supplier_name=item.supplier_name,
            expected_delivery_date=item.expected_delivery_date,
            actual_delivery_date=item.actual_delivery_date,
            note=item.note,
            fields_set=item.model_fields_set,
        )
        updated_lines.append(line)

    await db.flush()
    await order_service.sync_status_from_lines(db, order_id)
    await db.commit()
    for line in updated_lines:
        await db.refresh(line)
    return updated_lines


async def list_order_lines(db: AsyncSession, order_id: UUID) -> list[OrderLineRead]:
    order_res = await db.execute(select(Order).where(Order.id == order_id))
    if order_res.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Заказ не найден",
        )

    stmt = (
        select(OrderLine, Part)
        .join(Part, OrderLine.part_id == Part.id)
        .where(OrderLine.order_id == order_id)
        .order_by(Part.sku)
    )
    result = await db.execute(stmt)
    return [
        OrderLineRead(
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
        for line, part in result.all()
    ]
