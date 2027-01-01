import unittest
from datetime import date, datetime, timedelta

from pydantic import ValidationError

from db.models.gift import GiftBase
from schemas.gift import GiftCreateRequest
from services.gift_rules import (
    default_expiry,
    end_of_day,
    generate_gift_code,
    gift_status,
)

NOW = datetime(2027, 1, 15, 12, 0)


def _gift(**fields) -> GiftBase:
    defaults = {
        "is_done": False,
        "is_paymented": True,
        "date_expired": NOW + timedelta(days=1),
    }
    return GiftBase(**{**defaults, **fields})


class GiftStatusTest(unittest.TestCase):
    def test_paid_and_not_expired_is_active(self):
        self.assertEqual(gift_status(_gift(), NOW), "active")

    def test_expires_exactly_at_the_deadline(self):
        self.assertEqual(gift_status(_gift(date_expired=NOW), NOW), "expired")

    def test_unpaid_request_stays_unpaid_after_the_deadline(self):
        gift = _gift(is_paymented=False, date_expired=NOW - timedelta(days=1))
        self.assertEqual(gift_status(gift, NOW), "unpaid")

    def test_used_wins_over_expired(self):
        gift = _gift(is_done=True, date_expired=NOW - timedelta(days=1))
        self.assertEqual(gift_status(gift, NOW), "used")


class GiftValidityTest(unittest.TestCase):
    def test_six_calendar_months(self):
        self.assertEqual(default_expiry(NOW), datetime(2027, 7, 15, 12, 0))

    def test_short_month_is_clamped(self):
        self.assertEqual(
            default_expiry(datetime(2027, 8, 31)), datetime(2028, 2, 29)
        )

    def test_picked_day_is_included(self):
        self.assertEqual(
            end_of_day(date(2027, 3, 1)), datetime(2027, 3, 1, 23, 59, 59)
        )


class GiftCodeTest(unittest.TestCase):
    def test_fits_the_column_and_survives_upper(self):
        code = generate_gift_code()
        self.assertRegex(code, r"^[A-Z]{15}$")


class GiftRequestTest(unittest.TestCase):
    def _create(self, **fields) -> GiftCreateRequest:
        payload = {"buyerContact": "@ivan", "tariff": "daily-couple", "price": 700}
        return GiftCreateRequest(**{**payload, **fields})

    def test_defaults(self):
        data = self._create(buyerContact="  @ivan ")
        self.assertEqual(data.buyerContact, "@ivan")
        self.assertIsNone(data.dateExpired)
        self.assertTrue(data.isPaid)

    def test_rejects_bad_values(self):
        for bad in (
            {"price": 0},
            {"buyerContact": "  "},
            {"tariff": "gift-certificate"},
            {"tariff": "unknown"},
        ):
            with self.subTest(bad), self.assertRaises(ValidationError):
                self._create(**bad)


if __name__ == "__main__":
    unittest.main()
