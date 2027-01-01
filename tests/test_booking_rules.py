"""Run: python -m unittest discover -s tests -t . -v (no extra dependencies)."""

import os
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://check:check@localhost:5432/check")

from fastapi.testclient import TestClient  # noqa: E402

from db.database import get_session  # noqa: E402
from db.models.tariff import Tariff  # noqa: E402
from main import app  # noqa: E402
from repositories.booking_repository import BookingRepository  # noqa: E402
from repositories.pricing_repository import PricingRepository  # noqa: E402
from schemas.pricing import PricingSettingsUpdateRequest  # noqa: E402
from services.booking_rules import (  # noqa: E402
    ADVANCE_BLOCKED_MESSAGE,
    WORK_WEEKDAYS_MESSAGE,
    is_advance_booking_blocked,
    is_work_tariff_day_blocked,
)

THU, FRI, SAT = (date(2027, 1, d) for d in (7, 8, 9))


def rule_switch(active: bool):
    return patch.object(
        PricingRepository, "is_weekend_12h_rule_active", AsyncMock(return_value=active)
    )


class RuleTest(unittest.TestCase):
    def test_friday_and_saturday_are_blocked_in_advance(self):
        for check_in in (FRI, SAT):
            self.assertTrue(is_advance_booking_blocked(Tariff.HOURS_12, check_in, THU))
        self.assertTrue(is_advance_booking_blocked(Tariff.HOURS_12, SAT, FRI))

    def test_same_day_is_allowed(self):
        for day in (FRI, SAT):
            self.assertFalse(is_advance_booking_blocked(Tariff.HOURS_12, day, day))

    def test_other_days_are_allowed(self):
        for day in range(10, 15):  # Sunday..Thursday
            check_in = date(2027, 1, day)
            self.assertFalse(is_advance_booking_blocked(Tariff.HOURS_12, check_in, THU))

    def test_other_tariffs_are_allowed(self):
        for tariff in set(Tariff) - {Tariff.HOURS_12}:
            self.assertFalse(is_advance_booking_blocked(tariff, SAT, THU), tariff)

    def test_work_tariffs_start_from_monday_to_thursday_only(self):
        for tariff in (Tariff.WORKER, Tariff.INCOGNITA_WORKER):
            for day, blocked in (
                (8, True), (9, True), (10, True),  # Friday..Sunday
                (11, False), (12, False), (13, False), (14, False),
            ):
                check_in = date(2027, 1, day)
                self.assertIs(is_work_tariff_day_blocked(tariff, check_in), blocked)

    def test_work_rule_does_not_affect_other_tariffs(self):
        for tariff in set(Tariff) - {Tariff.WORKER, Tariff.INCOGNITA_WORKER}:
            self.assertFalse(is_work_tariff_day_blocked(tariff, SAT), tariff)


class CreateBookingTest(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_session] = lambda: None
        self.addCleanup(app.dependency_overrides.clear)

    def _post(self, tariff: str, today: date, active: bool = True):
        body = {
            "checkInDate": "2027-01-09T14:00:00",
            "checkOutDate": "2027-01-10T02:00:00",
            "tariff": tariff,
            "guestCount": 2,
            "totalPrice": 250,
            "contactType": "phone",
            "phone": "+375290000000",
        }
        with (
            rule_switch(active),
            patch("repositories.booking_repository.today_minsk", return_value=today),
            patch.object(BookingRepository, "is_available", AsyncMock(return_value=False)),
        ):
            # No lifespan (TestClient not used as a context manager): no DB needed.
            return TestClient(app).post("/api/bookings", json=body)

    def test_blocked_in_advance(self):
        response = self._post("12h-standard", THU)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], ADVANCE_BLOCKED_MESSAGE)

    def test_work_tariffs_are_blocked_on_saturday_whatever_the_switch(self):
        for tariff in ("work-standard", "incognito-work"):
            for today, active in ((THU, True), (SAT, True), (THU, False)):
                response = self._post(tariff, today, active)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], WORK_WEEKDAYS_MESSAGE)

    def test_allowed_cases_reach_the_availability_check(self):
        for tariff, today, active in (
            ("12h-standard", SAT, True),
            ("daily-couple", THU, True),
            ("12h-standard", THU, False),  # the admin switched the rule off
        ):
            response = self._post(tariff, today, active)
            self.assertEqual(response.status_code, 409)
            self.assertIn("уже занято", response.json()["detail"])


class ManageBookingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = SimpleNamespace(
            commit=AsyncMock(), refresh=AsyncMock(), scalar=AsyncMock(return_value=None)
        )
        self.repo = BookingRepository(self.session)
        self.switch = rule_switch(True).start()
        self.addCleanup(patch.stopall)
        for target, value in (
            ("repositories.booking_repository.today_minsk", THU),
            ("repositories.booking_repository._assert_can_modify", None),
        ):
            patch(target, return_value=value).start()

    def _booking(self, tariff: Tariff, start: datetime):
        booking = SimpleNamespace(
            tariff=tariff, start_date=start, end_date=start, price=0,
            is_date_changed=False, is_canceled=False, is_done=False,
        )
        self.repo.get_by_id = AsyncMock(return_value=booking)
        return booking

    async def test_guest_cannot_switch_future_saturday_to_12_hours(self):
        booking = self._booking(Tariff.DAY, datetime(2027, 1, 9, 14))
        with self.assertRaisesRegex(ValueError, "12 часов"):
            await self.repo.update_tariff(1, "12h-standard", 250)
        self.assertEqual(booking.tariff, Tariff.DAY)

    async def test_guest_cannot_reschedule_12_hours_to_future_saturday(self):
        self._booking(Tariff.HOURS_12, datetime(2027, 1, 11, 14))
        with self.assertRaisesRegex(ValueError, "12 часов"):
            await self.repo.reschedule_booking(
                1, datetime(2027, 1, 9, 14), datetime(2027, 1, 10, 2), 250
            )

    async def test_guest_cannot_move_a_work_tariff_to_the_weekend(self):
        booking = self._booking(Tariff.DAY, datetime(2027, 1, 9, 14))
        with self.assertRaisesRegex(ValueError, "Рабочий"):
            await self.repo.update_tariff(1, "work-standard", 180)
        self.assertEqual(booking.tariff, Tariff.DAY)

        booking = self._booking(Tariff.WORKER, datetime(2027, 1, 11, 11))
        with self.assertRaisesRegex(ValueError, "Рабочий"):
            await self.repo.reschedule_booking(
                1, datetime(2027, 1, 9, 11), datetime(2027, 1, 9, 20), 180
            )
        self.assertEqual(booking.start_date, datetime(2027, 1, 11, 11))

    async def test_guest_may_move_a_work_tariff_to_a_weekday(self):
        booking = self._booking(Tariff.WORKER, datetime(2027, 1, 11, 11))
        await self.repo.reschedule_booking(
            1, datetime(2027, 1, 12, 11), datetime(2027, 1, 12, 20), 180
        )
        self.assertEqual(booking.start_date, datetime(2027, 1, 12, 11))

    async def test_admin_can_put_a_work_tariff_on_the_weekend(self):
        booking = self._booking(Tariff.DAY, datetime(2027, 1, 9, 11))
        await self.repo.admin_update_tariff(1, "work-standard", 180)
        self.assertEqual(booking.tariff, Tariff.WORKER)
        await self.repo.admin_reschedule_booking(
            1, datetime(2027, 1, 16, 11), datetime(2027, 1, 16, 20), 180
        )
        self.assertEqual(booking.start_date, datetime(2027, 1, 16, 11))

    async def test_guest_changes_pass_when_the_rule_is_off(self):
        self.switch.return_value = False
        booking = self._booking(Tariff.DAY, datetime(2027, 1, 9, 14))
        await self.repo.update_tariff(1, "12h-standard", 250)
        self.assertEqual(booking.tariff, Tariff.HOURS_12)
        await self.repo.reschedule_booking(
            1, datetime(2027, 1, 15, 14), datetime(2027, 1, 16, 2), 250
        )
        self.assertEqual(booking.start_date, datetime(2027, 1, 15, 14))

    async def test_admin_can_override(self):
        booking = self._booking(Tariff.DAY, datetime(2027, 1, 9, 14))
        await self.repo.admin_update_tariff(1, "12h-standard", 250)
        self.assertEqual(booking.tariff, Tariff.HOURS_12)
        await self.repo.admin_reschedule_booking(
            1, datetime(2027, 1, 15, 14), datetime(2027, 1, 16, 2), 250
        )
        self.assertEqual(booking.start_date, datetime(2027, 1, 15, 14))


class SwitchTest(unittest.IsolatedAsyncioTestCase):
    async def _save(self, **extra):
        rows = {}
        session = SimpleNamespace(
            scalar=AsyncMock(return_value=None),
            add=lambda row: rows.update({row.key: row.value}),
            commit=AsyncMock(),
        )
        await PricingRepository(session).update_settings(
            PricingSettingsUpdateRequest(
                isSaleActive=False, isSaunaBathTubComboActive=False, **extra
            )
        )
        return rows

    async def test_switch_is_saved(self):
        rows = await self._save(isWeekend12hRuleActive=False)
        self.assertEqual(rows["is_weekend_12h_rule_active"], "false")

    async def test_old_web_build_does_not_touch_the_switch(self):
        self.assertNotIn("is_weekend_12h_rule_active", await self._save())

    async def test_read(self):
        repo = PricingRepository(None)
        for stored, expected in (
            ({}, True),
            ({"is_weekend_12h_rule_active": "true"}, True),
            ({"is_weekend_12h_rule_active": "false"}, False),
        ):
            repo.get_settings = AsyncMock(return_value=stored)
            self.assertIs(await repo.is_weekend_12h_rule_active(), expected)


if __name__ == "__main__":
    unittest.main()
