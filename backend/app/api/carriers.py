from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import CurrentUser, require_roles
from app.models.carrier import Carrier, CarrierHours
from app.schemas.carrier import (
    CarrierCreate,
    CarrierHoursCreate,
    CarrierHoursRead,
    CarrierHoursUpdate,
    CarrierRead,
    CarrierUpdate,
)

router = APIRouter(prefix="/carriers", tags=["carriers"])


async def _get_carrier_with_hours(db: AsyncSession, carrier_id: UUID) -> Carrier:
    stmt = select(Carrier).options(selectinload(Carrier.hours)).where(Carrier.id == carrier_id)
    res = await db.execute(stmt)
    carrier = res.scalar_one_or_none()
    if carrier is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Перевозчик не найден")
    return carrier


@router.get("", response_model=list[CarrierRead], summary="Список перевозчиков")
async def list_carriers(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    include_inactive: Annotated[bool, Query()] = False,
) -> list[Carrier]:
    stmt = select(Carrier).options(selectinload(Carrier.hours)).order_by(Carrier.name, Carrier.id)
    # Не-менеджеры видят только активных перевозчиков
    if user.role != "manager" or not include_inactive:
        stmt = stmt.where(Carrier.is_active.is_(True))
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.post(
    "",
    response_model=CarrierRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать перевозчика",
)
async def create_carrier(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    body: CarrierCreate,
) -> Carrier:
    carrier = Carrier(**body.model_dump())
    db.add(carrier)
    await db.flush()
    return await _get_carrier_with_hours(db, carrier.id)


@router.get(
    "/{carrier_id}",
    response_model=CarrierRead,
    summary="Карточка перевозчика с расписанием",
)
async def get_carrier(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
) -> Carrier:
    carrier = await _get_carrier_with_hours(db, carrier_id)
    if user.role != "manager" and not carrier.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Перевозчик не найден")
    return carrier


@router.patch("/{carrier_id}", response_model=CarrierRead, summary="Обновить перевозчика")
async def update_carrier(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
    body: CarrierUpdate,
) -> Carrier:
    carrier = await _get_carrier_with_hours(db, carrier_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(carrier, key, value)
    await db.flush()
    return await _get_carrier_with_hours(db, carrier.id)


@router.delete(
    "/{carrier_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Деактивировать/удалить перевозчика",
)
async def delete_carrier(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
) -> None:
    carrier = await _get_carrier_with_hours(db, carrier_id)
    carrier.is_active = False
    await db.flush()


# --- Расписание по дням недели (1..7) ---


@router.post(
    "/{carrier_id}/hours",
    response_model=CarrierHoursRead,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить часы приёма на день недели (1–7)",
)
async def create_carrier_hours(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
    body: CarrierHoursCreate,
) -> CarrierHours:
    await _get_carrier_with_hours(db, carrier_id)

    dup_stmt = select(CarrierHours).where(
        CarrierHours.carrier_id == carrier_id,
        CarrierHours.weekday == body.weekday,
    )
    existing = (await db.execute(dup_stmt)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Расписание на день недели {body.weekday} уже задано",
        )

    entry = CarrierHours(carrier_id=carrier_id, **body.model_dump())
    db.add(entry)
    await db.flush()
    await db.refresh(entry)
    return entry


@router.patch(
    "/{carrier_id}/hours/{weekday}",
    response_model=CarrierHoursRead,
    summary="Обновить часы приёма за день недели (1–7)",
)
async def update_carrier_hours(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
    weekday: int,
    body: CarrierHoursUpdate,
) -> CarrierHours:
    await _get_carrier_with_hours(db, carrier_id)
    stmt = select(CarrierHours).where(
        CarrierHours.carrier_id == carrier_id,
        CarrierHours.weekday == weekday,
    )
    entry = (await db.execute(stmt)).scalar_one_or_none()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Запись расписания на этот день не найдена",
        )

    data = body.model_dump(exclude_unset=True)
    new_is_closed = data.get("is_closed", entry.is_closed)
    new_opens = data.get("opens_at", entry.opens_at)
    new_closes = data.get("closes_at", entry.closes_at)

    if not new_is_closed:
        if new_opens is None or new_closes is None or new_closes <= new_opens:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Для рабочего дня closes_at должно быть позже opens_at",
            )

    for key, value in data.items():
        setattr(entry, key, value)
    await db.flush()
    await db.refresh(entry)
    return entry


@router.delete(
    "/{carrier_id}/hours/{weekday}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить запись расписания за день недели",
)
async def delete_carrier_hours(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
    weekday: int,
) -> None:
    await _get_carrier_with_hours(db, carrier_id)
    stmt = select(CarrierHours).where(
        CarrierHours.carrier_id == carrier_id,
        CarrierHours.weekday == weekday,
    )
    entry = (await db.execute(stmt)).scalar_one_or_none()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Запись расписания на этот день не найдена",
        )
    await db.delete(entry)


@router.put(
    "/{carrier_id}/hours",
    response_model=list[CarrierHoursRead],
    summary="Сохранить расписание перевозчика на неделю",
)
async def replace_carrier_hours(
    _: Annotated[object, Depends(require_roles("manager"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    carrier_id: UUID,
    items: list[CarrierHoursCreate],
) -> list[CarrierHours]:
    carrier = await _get_carrier_with_hours(db, carrier_id)
    if len({item.weekday for item in items}) != len(items):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Дни недели в списке не должны повторяться",
        )

    for old in list(carrier.hours):
        await db.delete(old)
    await db.flush()

    created: list[CarrierHours] = []
    for item in items:
        row = CarrierHours(carrier_id=carrier.id, **item.model_dump())
        db.add(row)
        created.append(row)

    await db.flush()
    for row in created:
        await db.refresh(row)
    return created
