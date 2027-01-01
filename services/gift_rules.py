"""Single source of truth for gift certificate rules (status, validity, code)."""

import secrets
import string
from datetime import date, datetime, time
from typing import Literal

from dateutil.relativedelta import relativedelta

from db.models.gift import GiftBase

GIFT_CODE_LENGTH = 15
GIFT_VALIDITY_MONTHS = 6

GiftStatus = Literal["unpaid", "active", "used", "expired"]


def generate_gift_code() -> str:
    """Random certificate code. ``secrets``: whoever knows the code can spend it."""
    return "".join(
        secrets.choice(string.ascii_uppercase) for _ in range(GIFT_CODE_LENGTH)
    )


def default_expiry(now: datetime) -> datetime:
    """Expiry of a certificate issued at ``now``."""
    return now + relativedelta(months=GIFT_VALIDITY_MONTHS)


def end_of_day(day: date) -> datetime:
    """The admin picks a date; the certificate works until the end of that day."""
    return datetime.combine(day, time(23, 59, 59))


def gift_status(gift: GiftBase, now: datetime) -> GiftStatus:
    """Status shown to the admin. ``active`` is exactly what /gifts/validate accepts.

    Keep the order in sync with ``GiftRepository._status_filter``.
    """
    if gift.is_done:
        return "used"
    if not gift.is_paymented:
        return "unpaid"
    if gift.date_expired <= now:
        return "expired"
    return "active"
