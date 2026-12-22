import uuid
from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    Uuid,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Carrier(Base):
    __tablename__ = "carriers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), index=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    hours: Mapped[list["CarrierHours"]] = relationship(
        back_populates="carrier",
        cascade="all, delete-orphan",
        order_by="CarrierHours.weekday",
    )


class CarrierHours(Base):
    __tablename__ = "carrier_hours"
    __table_args__ = (
        UniqueConstraint("carrier_id", "weekday", name="uq_carrier_hours_carrier_day"),
        CheckConstraint("weekday >= 1 AND weekday <= 7", name="ck_carrier_hours_day_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    carrier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("carriers.id", ondelete="CASCADE"), index=True
    )
    weekday: Mapped[int] = mapped_column(Integer)  # 1 = Пн ... 7 = Вс
    opens_at: Mapped[time | None] = mapped_column(Time, nullable=True)
    closes_at: Mapped[time | None] = mapped_column(Time, nullable=True)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    carrier: Mapped["Carrier"] = relationship(back_populates="hours")
