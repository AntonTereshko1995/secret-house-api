"""Single source of truth for tariff date rules on guest bookings.

The bot (``src/helpers/tariff_helper.py``) and the web app
(``src/utils/tariffRules.ts``) repeat this rule for early feedback.
"""

from datetime import date

from db.models.tariff import Tariff

ADVANCE_BLOCKED_TARIFFS = frozenset({Tariff.HOURS_12})
ADVANCE_BLOCKED_WEEKDAYS = frozenset({4, 5})  # date.weekday(): 4 = Friday, 5 = Saturday

ADVANCE_BLOCKED_MESSAGE = (
    "Тариф «12 часов» на пятницу и субботу можно забронировать только в день заезда. "
    "Выберите другую дату или другой тариф."
)

WORK_TARIFFS = frozenset({Tariff.WORKER, Tariff.INCOGNITA_WORKER})
WORK_WEEKDAYS = frozenset({0, 1, 2, 3})  # date.weekday(): 0 = Monday … 3 = Thursday

WORK_WEEKDAYS_MESSAGE = (
    "Рабочий тариф доступен только в будние дни: заезд с понедельника по четверг. "
    "Выберите другую дату или другой тариф."
)


def is_work_tariff_day_blocked(tariff: Tariff, check_in: date) -> bool:
    """Return True if a work tariff cannot start on this day of the week."""
    return tariff in WORK_TARIFFS and check_in.weekday() not in WORK_WEEKDAYS


def is_advance_booking_blocked(tariff: Tariff, check_in: date, today: date) -> bool:
    """Return True if a guest may not book ``tariff`` for ``check_in`` yet.

    ``check_in`` and ``today`` are Minsk calendar dates. Only the check-in day
    matters. On the check-in day itself the booking is allowed.
    """
    return (
        tariff in ADVANCE_BLOCKED_TARIFFS
        and check_in.weekday() in ADVANCE_BLOCKED_WEEKDAYS
        and check_in > today
    )
