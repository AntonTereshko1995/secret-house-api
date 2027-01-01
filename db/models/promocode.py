from datetime import date, datetime

from db.models.base import Base
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship


class PromocodeBase(Base):
    __tablename__ = "promocode"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    # 1 = BOOKING_DATES, 2 = USAGE_PERIOD
    promocode_type: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    discount_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    # null = ALL tariffs, or JSON array like [0, 1, 2] for specific tariff values
    applicable_tariffs: Mapped[str | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_single_use: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("user.id"), nullable=True
    )
    # Set once when a single-use code is spent; is_active is also cleared for expired codes
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # null = public promo; set to user.contact to make it personal (only this contact may use it)
    assigned_contact: Mapped[str | None] = mapped_column(String, nullable=True, index=True)

    user = relationship("UserBase")

    def __repr__(self) -> str:
        return (
            f"PromocodeBase(id={self.id}, name={self.name}, "
            f"discount={self.discount_percentage}%)"
        )
