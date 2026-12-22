from datetime import datetime, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CarrierHoursBase(BaseModel):
    weekday: int = Field(ge=1, le=7, description="День недели: 1 (Пн) – 7 (Вс)")
    opens_at: time | None = Field(default=None, examples=["09:00:00"])
    closes_at: time | None = Field(default=None, examples=["18:00:00"])
    is_closed: bool = False

    @model_validator(mode="after")
    def validate_interval(self) -> "CarrierHoursBase":
        if not self.is_closed:
            if self.opens_at is None or self.closes_at is None:
                raise ValueError("Для рабочего дня необходимо указать opens_at и closes_at")
            if self.closes_at <= self.opens_at:
                raise ValueError("closes_at должно быть позже opens_at")
        return self


class CarrierHoursCreate(CarrierHoursBase):
    pass


class CarrierHoursUpdate(BaseModel):
    opens_at: time | None = None
    closes_at: time | None = None
    is_closed: bool | None = None

    @model_validator(mode="after")
    def validate_partial_interval(self) -> "CarrierHoursUpdate":
        if self.is_closed is not True and self.opens_at is not None and self.closes_at is not None:
            if self.closes_at <= self.opens_at:
                raise ValueError("closes_at должно быть позже opens_at")
        return self


class CarrierHoursRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    carrier_id: UUID
    weekday: int
    opens_at: time | None
    closes_at: time | None
    is_closed: bool


class CarrierBase(BaseModel):
    name: str = Field(min_length=1, max_length=255, examples=["СДЭК Экспресс"])
    phone: str | None = Field(default=None, max_length=64, examples=["+7 800 250-04-05"])
    is_active: bool = True


class CarrierCreate(CarrierBase):
    pass


class CarrierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class CarrierRead(CarrierBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    hours: list[CarrierHoursRead] = Field(default_factory=list)
