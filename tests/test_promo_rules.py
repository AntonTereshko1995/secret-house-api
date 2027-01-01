import unittest

from db.models.promocode import PromocodeBase
from services.promo_rules import (
    ASSIGNED_PROMO_MESSAGE,
    REVIEW_PROMO_MESSAGE,
    is_personal,
    personal_promo_refusal,
)


class PromoRulesTest(unittest.TestCase):
    def test_public_code_suits_everyone(self):
        promo = PromocodeBase(name="test")
        self.assertFalse(is_personal(promo))
        self.assertIsNone(personal_promo_refusal(promo, None, "@anyone"))

    def test_assigned_code_suits_only_its_contact(self):
        promo = PromocodeBase(name="test", assigned_contact="@ivan_p")
        self.assertTrue(is_personal(promo))
        self.assertIsNone(personal_promo_refusal(promo, None, "@Ivan_P"))
        self.assertEqual(
            personal_promo_refusal(promo, None, "+375291234567"),
            ASSIGNED_PROMO_MESSAGE,
        )

    def test_review_code_suits_only_the_reviewer(self):
        promo = PromocodeBase(name="rev", user_id=1)
        self.assertTrue(is_personal(promo))
        self.assertIsNone(personal_promo_refusal(promo, "@Owner", "@owner"))
        self.assertEqual(
            personal_promo_refusal(promo, "@owner", "@stranger"),
            REVIEW_PROMO_MESSAGE,
        )


if __name__ == "__main__":
    unittest.main()
