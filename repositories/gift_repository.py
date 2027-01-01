import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models.booking import BookingBase
from db.models.gift import GiftBase
from db.models.tariff import Tariff
from repositories.base import BaseRepository
from schemas.booking import TARIFF_ID_TO_INT, TARIFF_INT_TO_STR
from schemas.gift import (
    GiftAdminRead,
    GiftBookingRef,
    GiftCreateRequest,
    GiftUpdateRequest,
)
from services.gift_rules import (
    GiftStatus,
    default_expiry,
    end_of_day,
    generate_gift_code,
    gift_status,
)


class GiftNotFoundError(Exception):
    """No certificate with this id."""


def _to_gift_read(
    gift: GiftBase, bookings: Sequence[BookingBase], now: datetime
) -> GiftAdminRead:
    return GiftAdminRead(
        id=gift.id,
        code=gift.code,
        status=gift_status(gift, now),
        buyerContact=gift.buyer_contact,
        tariff=TARIFF_INT_TO_STR[gift.tariff.value],
        hasSauna=gift.has_sauna,
        hasSecretRoom=gift.has_secret_room,
        hasAdditionalBedroom=gift.has_additional_bedroom,
        hasBathTub=gift.has_bath_tub,
        price=gift.price,
        dateExpired=gift.date_expired.date(),
        bookings=[
            GiftBookingRef(
                bookingId=b.id, startDate=b.start_date, isCanceled=b.is_canceled
            )
            for b in bookings
        ],
    )


def _status_filter(status: GiftStatus, now: datetime) -> ColumnElement[bool]:
    """SQL twin of ``gift_status``."""
    if status == "used":
        return GiftBase.is_done.is_(True)
    if status == "unpaid":
        return and_(GiftBase.is_done.is_(False), GiftBase.is_paymented.is_(False))
    open_paid = and_(GiftBase.is_done.is_(False), GiftBase.is_paymented.is_(True))
    if status == "expired":
        return and_(open_paid, GiftBase.date_expired <= now)
    return and_(open_paid, GiftBase.date_expired > now)


class GiftRepository(BaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session)

    async def _bookings_by_gift(
        self, gift_ids: list[int]
    ) -> dict[int, list[BookingBase]]:
        """Load the bookings of several certificates in one query (avoids N+1)."""
        result: dict[int, list[BookingBase]] = defaultdict(list)
        if gift_ids:
            rows = await self.session.scalars(
                select(BookingBase)
                .where(BookingBase.gift_id.in_(gift_ids))
                .order_by(BookingBase.id)
            )
            for b in rows:
                result[b.gift_id].append(b)
        return result

    async def _read(self, gift: GiftBase) -> GiftAdminRead:
        bookings = await self._bookings_by_gift([gift.id])
        return _to_gift_read(gift, bookings[gift.id], datetime.now())

    async def _lock(self, gift_id: int) -> GiftBase:
        """The bot writes to the same table, so every change locks the row first."""
        gift = await self.session.scalar(
            select(GiftBase).where(GiftBase.id == gift_id).with_for_update()
        )
        if not gift:
            raise GiftNotFoundError()
        return gift

    async def admin_list(
        self, status: GiftStatus | None, search: str, page: int, page_size: int
    ) -> tuple[list[GiftAdminRead], int]:
        now = datetime.now()
        query = select(GiftBase)
        if status:
            query = query.where(_status_filter(status, now))
        # Contacts and codes have no spaces; phones are often pasted with them.
        term = re.sub(r"[\s\-()]", "", search)
        if term:
            # autoescape: "_" is common in Telegram usernames and is a LIKE wildcard
            query = query.where(
                or_(
                    GiftBase.code.icontains(term, autoescape=True),
                    GiftBase.buyer_contact.icontains(term, autoescape=True),
                )
            )
        total = (
            await self.session.scalar(
                select(func.count()).select_from(query.subquery())
            )
            or 0
        )
        # The table has no creation date; ids grow in order of issue.
        gifts = list(
            await self.session.scalars(
                query.order_by(GiftBase.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        bookings = await self._bookings_by_gift([g.id for g in gifts])
        return [_to_gift_read(g, bookings[g.id], now) for g in gifts], total

    async def admin_create(self, data: GiftCreateRequest) -> GiftAdminRead:
        gift = GiftBase(
            code=generate_gift_code(),
            is_paymented=data.isPaid,
            date_expired=(
                end_of_day(data.dateExpired)
                if data.dateExpired
                else default_expiry(datetime.now())
            ),
        )
        self._apply(gift, data)
        self.session.add(gift)
        await self.session.commit()
        return await self._read(gift)

    async def admin_update(self, gift_id: int, data: GiftUpdateRequest) -> GiftAdminRead:
        gift = await self._lock(gift_id)
        if gift.is_done:
            raise ValueError("Сертификат уже использован. Сначала верните его в работу")
        self._apply(gift, data)
        # Same day: keep the original time instead of silently moving it.
        if data.dateExpired != gift.date_expired.date():
            gift.date_expired = end_of_day(data.dateExpired)
        await self.session.commit()
        return await self._read(gift)

    @staticmethod
    def _apply(gift: GiftBase, data: GiftUpdateRequest | GiftCreateRequest) -> None:
        gift.buyer_contact = data.buyerContact
        gift.tariff = Tariff(TARIFF_ID_TO_INT[data.tariff])
        gift.has_sauna = data.hasSauna
        gift.has_secret_room = data.hasSecretRoom
        gift.has_additional_bedroom = data.hasAdditionalBedroom
        gift.has_bath_tub = data.hasBathTub
        gift.price = data.price

    async def admin_confirm_payment(self, gift_id: int) -> GiftAdminRead:
        """Idempotent: the same request may already be confirmed in Telegram."""
        gift = await self._lock(gift_id)
        gift.is_paymented = True
        await self.session.commit()
        return await self._read(gift)

    async def admin_set_used(self, gift_id: int, is_used: bool) -> GiftAdminRead:
        gift = await self._lock(gift_id)
        if is_used and not gift.is_paymented:
            raise ValueError("Сертификат не оплачен. Сначала подтвердите оплату")
        if not is_used:
            bookings = (await self._bookings_by_gift([gift_id]))[gift_id]
            live = next((b for b in bookings if not b.is_canceled), None)
            if live:
                raise ValueError(
                    f"По сертификату есть бронь #{live.id}. Сначала отмените её"
                )
        gift.is_done = is_used
        await self.session.commit()
        return await self._read(gift)

    async def admin_delete(self, gift_id: int) -> None:
        gift = await self._lock(gift_id)
        if gift.is_paymented or gift.is_done:
            raise ValueError("Удалить можно только неоплаченный сертификат")
        if (await self._bookings_by_gift([gift_id]))[gift_id]:
            raise ValueError("По сертификату есть бронь, удалить его нельзя")
        await self.session.delete(gift)
        await self.session.commit()
