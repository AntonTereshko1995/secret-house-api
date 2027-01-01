from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from schemas.booking import TARIFF_ID_TO_INT
from services.gift_rules import GiftStatus


class GiftBookingRef(BaseModel):
    """A booking made with the certificate."""

    bookingId: int
    startDate: datetime
    isCanceled: bool


class GiftAdminRead(BaseModel):
    id: int
    code: str
    status: GiftStatus
    buyerContact: str
    tariff: str
    hasSauna: bool
    hasSecretRoom: bool
    hasAdditionalBedroom: bool
    hasBathTub: bool
    price: float
    dateExpired: date
    bookings: list[GiftBookingRef]


class GiftsPageResponse(BaseModel):
    items: list[GiftAdminRead]
    total: int
    page: int
    pageSize: int


class GiftUpdateRequest(BaseModel):
    """Full-replace payload of the edit form."""

    buyerContact: str = Field(max_length=100)
    tariff: str
    hasSauna: bool = False
    hasSecretRoom: bool = False
    hasAdditionalBedroom: bool = False
    hasBathTub: bool = False
    # Deducted from the booking total, so 0 would make the certificate worthless.
    price: float = Field(gt=0, allow_inf_nan=False)
    dateExpired: date

    @field_validator("buyerContact")
    @classmethod
    def validate_contact(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Укажите контакт покупателя")
        return cleaned

    @field_validator("tariff")
    @classmethod
    def validate_tariff(cls, v: str) -> str:
        if v not in TARIFF_ID_TO_INT or v == "gift-certificate":
            raise ValueError(f"Неизвестный тариф: {v}")
        return v


class GiftCreateRequest(GiftUpdateRequest):
    # None = default validity period
    dateExpired: date | None = None
    isPaid: bool = True


class GiftUsedRequest(BaseModel):
    isUsed: bool


class GiftDeleteResponse(BaseModel):
    giftId: int
    message: str
