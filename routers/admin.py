import base64
import hashlib
import hmac
import logging
import time
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
)
from fastapi import (
    status as http_status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from db.database import get_session
from db.models.booking import BookingBase
from dependencies import TelegramDep
from repositories.booking_repository import (
    BookingRepository,
    _to_admin_booking_detail,
)
from repositories.gift_repository import GiftNotFoundError, GiftRepository
from repositories.pricing_repository import PricingRepository, _to_record
from repositories.promocode_repository import PromocodeRepository, _to_promo_read
from repositories.review_repository import ReviewRepository
from schemas.admin import (
    AdminBookingDetailResponse,
    AdminBookingsPageResponse,
    AdminLoginRequest,
    AdminLoginResponse,
    AdminRescheduleRequest,
    AdminReviewDTO,
    AdminReviewPublishRequest,
    AdminReviewsPageResponse,
    AdminStatisticsResponse,
    AdminUpdatePriceRequest,
    AdminUpdateResponse,
    AdminUpdateServicesRequest,
    AdminUpdateTariffRequest,
)
from schemas.booking import BookedPeriodResponse
from schemas.gift import (
    GiftAdminRead,
    GiftCreateRequest,
    GiftDeleteResponse,
    GiftsPageResponse,
    GiftUpdateRequest,
    GiftUsedRequest,
)
from schemas.pricing import (
    PricingResponse,
    PricingSettingsUpdateRequest,
    PricingUpdateResponse,
    TariffPriceUpdateRequest,
)
from schemas.promocode import PromoAdminRead, PromoCreateRequest
from services.gift_rules import GiftStatus
from services.review_eligibility import reward_promo_status, today_minsk

_log = logging.getLogger(__name__)

router = APIRouter()

DbSession = Annotated[AsyncSession, Depends(get_session)]


# ---------------------------------------------------------------------------
# Token utilities
# ---------------------------------------------------------------------------


def _create_admin_token(username: str) -> str:
    expire = int(time.time()) + 86400 * 7  # 7 days
    payload = f"{username}:{expire}"
    sig = hmac.new(
        settings.admin_secret_key.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode()


def _verify_admin_token(token: str) -> bool:
    try:
        data = base64.urlsafe_b64decode(token.encode()).decode()
        parts = data.split(":", 2)
        if len(parts) != 3:
            return False
        username, expire_str, sig = parts
        if int(expire_str) < int(time.time()):
            return False
        payload = f"{username}:{expire_str}"
        expected = hmac.new(
            settings.admin_secret_key.encode(),
            payload.encode(),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(sig, expected)
    except Exception:
        return False


async def _verify_admin(
    x_admin_token: str = Header(..., alias="X-Admin-Token"),
) -> None:
    if not settings.admin_secret_key:
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_SECRET_KEY не настроен",
        )
    if not _verify_admin_token(x_admin_token):
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Неверный или просроченный токен администратора",
        )


AdminAuth = Annotated[None, Depends(_verify_admin)]


# ---------------------------------------------------------------------------
# Auth endpoint (public)
# ---------------------------------------------------------------------------


@router.post("/login", response_model=AdminLoginResponse)
async def admin_login(body: AdminLoginRequest):
    """Authenticate with username and password; returns a 7-day HMAC token."""
    username_ok = hmac.compare_digest(body.username, settings.admin_username)
    password_ok = hmac.compare_digest(body.password, settings.admin_password)
    if not (username_ok and password_ok):
        _log.warning("admin_login failed username=%s", body.username)
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )
    _log.info("admin_login success username=%s", body.username)
    return AdminLoginResponse(token=_create_admin_token(body.username))


# ---------------------------------------------------------------------------
# Booking read endpoints
# ---------------------------------------------------------------------------


@router.get("/bookings", response_model=AdminBookingsPageResponse)
async def admin_get_bookings(
    _: AdminAuth,
    session: DbSession,
    sort_order: str = Query(default="desc", description="asc or desc"),
    status: str = Query(
        default="all", description="all|upcoming|past|canceled|done|unpaid"
    ),
    page: int = Query(default=1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(default=50, ge=1, le=200, description="Items per page"),
):
    """Return paginated bookings with user contact, sorted and filtered."""
    repo = BookingRepository(session)
    bookings, total = await repo.admin_get_all_bookings(
        sort_order=sort_order, status=status, page=page, page_size=page_size
    )
    return AdminBookingsPageResponse(
        items=[_to_admin_booking_detail(b) for b in bookings],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.get("/bookings/periods", response_model=list[BookedPeriodResponse])
async def admin_get_booked_periods(
    _: AdminAuth,
    session: DbSession,
    from_date: date = Query(
        default_factory=lambda: date.today(),
        description="Start of date range (YYYY-MM-DD)",
    ),
    to_date: date = Query(
        default_factory=lambda: date.today() + timedelta(days=180),
        description="End of date range (YYYY-MM-DD)",
    ),
    exclude_id: int | None = Query(default=None, description="Booking ID to exclude"),
):
    """Return all active (non-canceled, non-done) booked periods for the admin calendar.
    Unlike the public endpoint, includes unprepaymented bookings so the admin sees
    every reserved slot. Excludes the booking with exclude_id when rescheduling.
    """
    repo = BookingRepository(session)
    bookings = await repo.admin_get_booked_periods(
        from_date=from_date, to_date=to_date, exclude_id=exclude_id
    )
    return [
        BookedPeriodResponse(
            checkIn=b.start_date,
            checkOut=b.end_date,
            bookingId=b.id,
        )
        for b in bookings
    ]


@router.get("/statistics", response_model=AdminStatisticsResponse)
async def admin_get_statistics(
    _: AdminAuth,
    session: DbSession,
    from_date: date | None = Query(
        default=None, description="Filter start date (YYYY-MM-DD)"
    ),
    to_date: date | None = Query(
        default=None, description="Filter end date (YYYY-MM-DD)"
    ),
):
    """Return comprehensive booking/user/gift statistics for the admin dashboard."""
    repo = BookingRepository(session)
    return await repo.admin_get_statistics(from_date=from_date, to_date=to_date)


@router.get("/bookings/{booking_id}", response_model=AdminBookingDetailResponse)
async def admin_get_booking(
    booking_id: int,
    _: AdminAuth,
    session: DbSession,
):
    """Return full detail for a single booking including user contact."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    return _to_admin_booking_detail(booking)


# ---------------------------------------------------------------------------
# Booking write endpoints
# ---------------------------------------------------------------------------


@router.post("/bookings/{booking_id}/confirm", response_model=AdminUpdateResponse)
async def admin_confirm_booking(
    booking_id: int,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Mark a booking as prepaymented (confirmed) — manual admin override."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    try:
        await repo.admin_confirm_booking(booking_id)
    except ValueError as exc:
        _log.warning("admin_confirm_booking failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info("admin_confirm_booking id=%s", booking_id)
    try:
        await telegram.on_booking_confirmed(booking)
    except Exception as e:
        _log.warning("confirm notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(
        bookingId=booking_id, message="Бронирование подтверждено"
    )


@router.post("/bookings/{booking_id}/cancel", response_model=AdminUpdateResponse)
async def admin_cancel_booking(
    booking_id: int,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Cancel any non-done, non-already-cancelled booking."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    try:
        await repo.admin_cancel_booking(booking_id)
    except ValueError as exc:
        _log.warning("admin_cancel_booking failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info("admin_cancel_booking id=%s", booking_id)
    try:
        await telegram.on_booking_cancelled(booking)
    except Exception as e:
        _log.warning("cancel notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(bookingId=booking_id, message="Бронирование отменено")


@router.patch("/bookings/{booking_id}/tariff", response_model=AdminUpdateResponse)
async def admin_update_tariff(
    booking_id: int,
    body: AdminUpdateTariffRequest,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Update tariff for any non-done, non-cancelled booking."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    old_tariff_name = telegram.tariff_display_name(booking.tariff)
    contact = booking.user.contact if booking.user else ""
    try:
        updated = await repo.admin_update_tariff(
            booking_id, body.tariff, body.totalPrice
        )
    except ValueError as exc:
        _log.warning("admin_update_tariff failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info(
        "admin_update_tariff id=%s tariff=%s price=%s",
        booking_id,
        body.tariff,
        body.totalPrice,
    )
    try:
        await telegram.on_tariff_changed(updated, old_tariff_name, contact)
    except Exception as e:
        _log.warning("tariff notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(bookingId=booking_id, message="Тариф изменён")


@router.patch("/bookings/{booking_id}/services", response_model=AdminUpdateResponse)
async def admin_update_services(
    booking_id: int,
    body: AdminUpdateServicesRequest,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Update additional services for any non-done, non-cancelled booking."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    contact = booking.user.contact if booking.user else ""
    try:
        updated = await repo.admin_update_services(booking_id, body)
    except ValueError as exc:
        _log.warning("admin_update_services failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info("admin_update_services id=%s", booking_id)
    try:
        await telegram.on_services_changed(updated, contact=contact)
    except Exception as e:
        _log.warning("services notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(bookingId=booking_id, message="Услуги обновлены")


@router.patch("/bookings/{booking_id}/reschedule", response_model=AdminUpdateResponse)
async def admin_reschedule_booking(
    booking_id: int,
    body: AdminRescheduleRequest,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Reschedule booking unlimited times — admin bypass of is_date_changed."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    old_start = booking.start_date
    old_end = booking.end_date
    contact = booking.user.contact if booking.user else ""
    try:
        updated = await repo.admin_reschedule_booking(
            booking_id,
            body.checkInDate,
            body.checkOutDate,
            body.totalPrice,
        )
    except ValueError as exc:
        _log.warning("admin_reschedule failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info(
        "admin_reschedule id=%s check_in=%s check_out=%s",
        booking_id,
        body.checkInDate,
        body.checkOutDate,
    )
    try:
        await telegram.on_rescheduled(
            booking=updated,
            old_start=old_start,
            old_end=old_end,
            contact=contact,
        )
    except Exception as e:
        _log.warning("reschedule notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(bookingId=booking_id, message="Дата перенесена")


@router.delete("/bookings/{booking_id}", response_model=AdminUpdateResponse)
async def admin_delete_booking(
    booking_id: int,
    _: AdminAuth,
    session: DbSession,
):
    """Permanently delete a booking from the database (hard delete)."""
    repo = BookingRepository(session)
    try:
        await repo.admin_delete_booking(booking_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    _log.info("admin_delete_booking id=%s", booking_id)
    return AdminUpdateResponse(bookingId=booking_id, message="Бронирование удалено")


@router.patch("/bookings/{booking_id}/price", response_model=AdminUpdateResponse)
async def admin_update_price(
    booking_id: int,
    body: AdminUpdatePriceRequest,
    _: AdminAuth,
    session: DbSession,
    telegram: TelegramDep,
):
    """Directly set total price and prepayment for any non-done, non-cancelled booking."""
    repo = BookingRepository(session)
    booking = await repo.get_by_id_with_user(booking_id)
    if not booking:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено"
        )
    old_price = booking.price
    old_prepayment = booking.prepayment_price
    contact = booking.user.contact if booking.user else ""
    try:
        updated = await repo.admin_update_price(
            booking_id, body.totalPrice, body.prepaymentPrice
        )
    except ValueError as exc:
        _log.warning("admin_update_price failed id=%s: %s", booking_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    _log.info(
        "admin_update_price id=%s total=%s prepayment=%s",
        booking_id,
        body.totalPrice,
        body.prepaymentPrice,
    )
    try:
        await telegram.on_price_changed(
            updated,
            old_price=old_price,
            old_prepayment=old_prepayment,
            contact=contact,
        )
    except Exception as e:
        _log.warning("price notify failed: %s", e, exc_info=True)
    return AdminUpdateResponse(bookingId=booking_id, message="Стоимость обновлена")


# ---------------------------------------------------------------------------
# Promo code management
# ---------------------------------------------------------------------------


@router.get("/promocodes", response_model=list[PromoAdminRead])
async def admin_list_promocodes(
    _: AdminAuth,
    session: DbSession,
    status: str = Query(default="all", description="all|active|inactive"),
):
    """List all promo codes, optionally filtered by active status."""
    repo = PromocodeRepository(session)
    promos = await repo.admin_list(status)
    return [_to_promo_read(p) for p in promos]


@router.get("/promocodes/{promo_id}", response_model=PromoAdminRead)
async def admin_get_promocode(
    promo_id: int,
    _: AdminAuth,
    session: DbSession,
):
    """Return a single promo code by ID."""
    repo = PromocodeRepository(session)
    promo = await repo.admin_get_by_id(promo_id)
    if not promo:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Промокод не найден"
        )
    return _to_promo_read(promo)


@router.post("/promocodes", response_model=PromoAdminRead, status_code=201)
async def admin_create_promocode(
    body: PromoCreateRequest,
    _: AdminAuth,
    session: DbSession,
):
    """Create a new promo code."""
    repo = PromocodeRepository(session)
    promo = await repo.admin_create(body)
    _log.info(
        "admin_create_promocode name=%s discount=%s", body.name, body.discountPercentage
    )
    return _to_promo_read(promo)


@router.patch("/promocodes/{promo_id}", response_model=PromoAdminRead)
async def admin_update_promocode(
    promo_id: int,
    body: PromoCreateRequest,
    _: AdminAuth,
    session: DbSession,
):
    """Full-replace update of a promo code."""
    repo = PromocodeRepository(session)
    try:
        promo = await repo.admin_update(promo_id, body)
    except ValueError as exc:
        _log.warning("admin_update_promocode failed id=%s: %s", promo_id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    _log.info(
        "admin_update_promocode id=%s name=%s active=%s",
        promo_id,
        body.name,
        body.isActive,
    )
    return _to_promo_read(promo)


# ---------------------------------------------------------------------------
# Pricing management
# ---------------------------------------------------------------------------

_VALID_TARIFF_IDS = {
    "incognito-daily",
    "incognito-12h",
    "incognito-work",
    "daily-3plus",
    "daily-couple",
    "12h-standard",
    "work-standard",
}


@router.get("/pricing", response_model=PricingResponse)
async def admin_get_pricing(_: AdminAuth, session: DbSession):
    """Return all tariff prices (admin)."""
    repo = PricingRepository(session)
    rows = await repo.get_all()
    settings = await repo.get_settings()
    is_sale_active = settings.get("is_sale_active", "false") == "true"
    is_combo_active = settings.get("is_sauna_bath_tub_combo_active", "false") == "true"
    return PricingResponse(
        tariffs=[_to_record(r) for r in rows],
        isSaleActive=is_sale_active,
        isSaunaBathTubComboActive=is_combo_active,
        isWeekend12hRuleActive=await repo.is_weekend_12h_rule_active(),
    )


@router.patch("/pricing-settings", response_model=PricingUpdateResponse)
async def admin_update_pricing_settings(
    body: PricingSettingsUpdateRequest,
    _: AdminAuth,
    session: DbSession,
):
    """Update global pricing settings (sale, combo and weekend 12h rule toggles)."""
    repo = PricingRepository(session)
    await repo.update_settings(body)
    _log.info(
        "admin_update_pricing_settings sale=%s combo=%s weekend_12h_rule=%s",
        body.isSaleActive,
        body.isSaunaBathTubComboActive,
        body.isWeekend12hRuleActive,
    )
    return PricingUpdateResponse(tariffId="settings", message="Настройки обновлены")


@router.patch("/pricing/{tariff_id}", response_model=PricingUpdateResponse)
async def admin_update_tariff_pricing(
    tariff_id: str,
    body: TariffPriceUpdateRequest,
    _: AdminAuth,
    session: DbSession,
):
    """Update standard + sale prices for a single tariff."""
    if tariff_id not in _VALID_TARIFF_IDS:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail=f"Тариф {tariff_id!r} не найден",
        )
    repo = PricingRepository(session)
    await repo.upsert(tariff_id, body)
    _log.info("admin_update_pricing tariff_id=%s", tariff_id)
    return PricingUpdateResponse(tariffId=tariff_id, message="Цены обновлены")


# ---------------------------------------------------------------------------
# Guest reviews
# ---------------------------------------------------------------------------


def _to_admin_review_dto(
    r,
    booking: BookingBase | None = None,
    reward_promo=None,
) -> AdminReviewDTO:
    ratings = [
        r.rating_expectations,
        r.rating_comfort,
        r.rating_cleanliness,
        r.rating_communication,
        r.rating_location,
        r.rating_recommendation,
    ]
    avg = round(sum(ratings) / 6, 1)

    reward_status: str | None = None
    if reward_promo is not None:
        reward_status = reward_promo_status(reward_promo, today_minsk())

    return AdminReviewDTO(
        reviewId=r.id,
        bookingId=r.booking_id,
        bookingPublicId=str(booking.public_id) if booking else None,
        contact=(booking.user.contact if booking and booking.user else None),
        submittedAt=r.created_at.isoformat(),
        ratingExpectations=r.rating_expectations,
        ratingComfort=r.rating_comfort,
        ratingCleanliness=r.rating_cleanliness,
        ratingCommunication=r.rating_communication,
        ratingLocation=r.rating_location,
        ratingRecommendation=r.rating_recommendation,
        avgRating=avg,
        likedMost=r.liked_most,
        improvement=r.improvement,
        publicReview=r.public_review,
        rewardPromoCode=(
            booking.reward_promo_code.upper()
            if booking and booking.reward_promo_code
            else None
        ),
        rewardPromoStatus=reward_status,
        isPublished=r.is_published,
        publishedAt=r.published_at.isoformat() if r.published_at else None,
    )


@router.get("/reviews", response_model=AdminReviewsPageResponse)
async def admin_get_reviews(
    _: AdminAuth,
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    published: str = Query(default="all", description="all|true|false"),
):
    """Return paginated guest reviews, optionally filtered by publish state."""
    repo = ReviewRepository(session)
    promo_repo = PromocodeRepository(session)
    reviews, total = await repo.admin_get_all(
        page=page, page_size=page_size, published=published
    )

    bookings: dict[int, BookingBase] = {}
    booking_ids = [r.booking_id for r in reviews]
    if booking_ids:
        rows = await session.scalars(
            select(BookingBase)
            .options(selectinload(BookingBase.user))
            .where(BookingBase.id.in_(booking_ids))
        )
        for b in rows:
            bookings[b.id] = b

    reward_promos = await promo_repo.get_by_names(
        [b.reward_promo_code for b in bookings.values() if b.reward_promo_code]
    )
    items = []
    for r in reviews:
        booking = bookings.get(r.booking_id)
        reward_promo = (
            reward_promos.get(booking.reward_promo_code)
            if booking and booking.reward_promo_code
            else None
        )
        items.append(_to_admin_review_dto(r, booking, reward_promo))
    return AdminReviewsPageResponse(items=items, total=total, page=page, pageSize=page_size)


@router.patch("/reviews/{review_id}", response_model=AdminReviewDTO)
async def admin_update_review_published(
    review_id: int,
    body: AdminReviewPublishRequest,
    _: AdminAuth,
    session: DbSession,
):
    """Publish or hide a guest review."""
    repo = ReviewRepository(session)
    promo_repo = PromocodeRepository(session)
    review = await repo.set_published(review_id, body.isPublished)
    if not review:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Отзыв не найден"
        )

    booking = await session.scalar(
        select(BookingBase)
        .options(selectinload(BookingBase.user))
        .where(BookingBase.id == review.booking_id)
    )
    reward_promo = (
        await promo_repo.get_by_name(booking.reward_promo_code)
        if booking and booking.reward_promo_code
        else None
    )
    _log.info(
        "admin_review_published id=%s isPublished=%s",
        review_id,
        body.isPublished,
    )
    return _to_admin_review_dto(review, booking, reward_promo)


# ---------------------------------------------------------------------------
# Gift certificates
# ---------------------------------------------------------------------------


def _gift_http_error(exc: GiftNotFoundError | ValueError) -> HTTPException:
    if isinstance(exc, GiftNotFoundError):
        return HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Сертификат не найден"
        )
    return HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/gifts", response_model=GiftsPageResponse)
async def admin_list_gifts(
    _: AdminAuth,
    session: DbSession,
    status: GiftStatus | Literal["all"] = Query(default="all"),
    search: str = Query(default="", max_length=100, description="Code or contact"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    """Return paginated gift certificates, newest first."""
    items, total = await GiftRepository(session).admin_list(
        None if status == "all" else status, search, page, page_size
    )
    return GiftsPageResponse(items=items, total=total, page=page, pageSize=page_size)


@router.post(
    "/gifts", response_model=GiftAdminRead, status_code=http_status.HTTP_201_CREATED
)
async def admin_create_gift(body: GiftCreateRequest, _: AdminAuth, session: DbSession):
    """Issue a certificate without a purchase request."""
    gift = await GiftRepository(session).admin_create(body)
    _log.info("admin_create_gift id=%s paid=%s", gift.id, body.isPaid)
    return gift


@router.patch("/gifts/{gift_id}", response_model=GiftAdminRead)
async def admin_update_gift(
    gift_id: int, body: GiftUpdateRequest, _: AdminAuth, session: DbSession
):
    """Full-replace update of an unused certificate."""
    try:
        gift = await GiftRepository(session).admin_update(gift_id, body)
    except (GiftNotFoundError, ValueError) as exc:
        _log.warning("admin_update_gift failed id=%s: %r", gift_id, exc)
        raise _gift_http_error(exc) from exc
    _log.info("admin_update_gift id=%s", gift_id)
    return gift


@router.post("/gifts/{gift_id}/confirm", response_model=GiftAdminRead)
async def admin_confirm_gift(gift_id: int, _: AdminAuth, session: DbSession):
    """Mark a certificate as paid: its code starts working."""
    try:
        gift = await GiftRepository(session).admin_confirm_payment(gift_id)
    except GiftNotFoundError as exc:
        _log.warning("admin_confirm_gift failed id=%s: %r", gift_id, exc)
        raise _gift_http_error(exc) from exc
    _log.info("admin_confirm_gift id=%s", gift_id)
    return gift


@router.post("/gifts/{gift_id}/used", response_model=GiftAdminRead)
async def admin_set_gift_used(
    gift_id: int, body: GiftUsedRequest, _: AdminAuth, session: DbSession
):
    """Mark a certificate as used, or make it usable again."""
    try:
        gift = await GiftRepository(session).admin_set_used(gift_id, body.isUsed)
    except (GiftNotFoundError, ValueError) as exc:
        _log.warning("admin_set_gift_used failed id=%s: %r", gift_id, exc)
        raise _gift_http_error(exc) from exc
    _log.info("admin_set_gift_used id=%s used=%s", gift_id, body.isUsed)
    return gift


@router.delete("/gifts/{gift_id}", response_model=GiftDeleteResponse)
async def admin_delete_gift(gift_id: int, _: AdminAuth, session: DbSession):
    """Permanently delete an unpaid certificate."""
    try:
        await GiftRepository(session).admin_delete(gift_id)
    except (GiftNotFoundError, ValueError) as exc:
        _log.warning("admin_delete_gift failed id=%s: %r", gift_id, exc)
        raise _gift_http_error(exc) from exc
    _log.info("admin_delete_gift id=%s", gift_id)
    return GiftDeleteResponse(giftId=gift_id, message="Сертификат удалён")
