import re
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, field_validator, model_validator


def _normalize_assigned_contact(raw: str) -> str:
    """Bring a contact to the form stored in ``user.contact``.

    Accepts the same phone formats as the site (``normalizePhone``) and a
    Telegram username with or without ``@``. Anything else is refused: a promo
    with a mistyped contact would silently never be shown to the guest.
    """
    cleaned = re.sub(r"[\s\-()]", "", raw).lower()

    digits = cleaned.removeprefix("+")
    if re.fullmatch(r"375\d{9}", digits):
        return f"+{digits}"
    if re.fullmatch(r"80\d{9}", digits):
        return f"+375{digits[2:]}"
    if re.fullmatch(r"(29|25|33|44)\d{7}", digits):
        return f"+375{digits}"

    username = cleaned.removeprefix("@")
    if re.fullmatch(r"[a-z][a-z0-9_]{4,31}", username):
        return f"@{username}"

    raise ValueError("Укажите контакт в формате @username или +375XXXXXXXXX")


class PromoValidateRequest(BaseModel):
    code: str
    bookingDate: date  # ISO date string "YYYY-MM-DD"
    tariff: str  # frontend tariff ID, e.g. "incognito-daily"
    contact: Optional[str] = None


class PromoValidateResponse(BaseModel):
    valid: bool
    discount: float  # discount amount in BYN (percentage × base price)
    discountPercentage: float
    message: str
    promocodeId: Optional[int] = None
    isPersonal: bool = False


class PromoAdminRead(BaseModel):
    """Full promo DTO returned to the admin frontend."""

    id: int
    name: str
    promocodeType: int  # 1=BOOKING_DATES, 2=USAGE_PERIOD
    dateFrom: date
    dateTo: date
    discountPercentage: float
    applicableTariffs: Optional[list[int]]  # None = all tariffs
    isActive: bool
    createdAt: datetime
    assignedContact: Optional[str] = None


class PromoCreateRequest(BaseModel):
    """Payload for both POST (create) and PATCH (full-replace update)."""

    name: str
    promocodeType: int = 1
    dateFrom: date
    dateTo: date
    discountPercentage: float
    applicableTariffs: Optional[list[int]] = None
    isActive: bool = True
    assignedContact: Optional[str] = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned:
            raise ValueError("Имя промокода не может быть пустым")
        return cleaned

    @field_validator("assignedContact", mode="before")
    @classmethod
    def normalize_contact(cls, v: object) -> object:
        if v is None or v == "":
            return None
        if isinstance(v, str):
            return _normalize_assigned_contact(v) if v.strip() else None
        return v

    @field_validator("promocodeType")
    @classmethod
    def validate_type(cls, v: int) -> int:
        if v not in (1, 2):
            raise ValueError("promocodeType должен быть 1 (по дате заезда) или 2 (по периоду)")
        return v

    @field_validator("discountPercentage")
    @classmethod
    def validate_discount(cls, v: float) -> float:
        if not (0 < v <= 100):
            raise ValueError("discountPercentage должен быть в диапазоне (0, 100]")
        return v

    @model_validator(mode="after")
    def check_dates(self) -> "PromoCreateRequest":
        if self.dateTo < self.dateFrom:
            raise ValueError("dateTo должна быть >= dateFrom")
        return self
