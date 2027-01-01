"""Who may use a promocode.

A code is personal when it was issued for a review (``user_id``) or when the
admin assigned it to a contact (``assigned_contact``). Any other code is public.
"""

from db.models.promocode import PromocodeBase
from repositories.user_repository import normalize_contact

REVIEW_PROMO_MESSAGE = (
    "Этот промокод именной: он действует только для контакта, "
    "с которого оставлен отзыв"
)
ASSIGNED_PROMO_MESSAGE = (
    "Этот промокод именной: он действует только для контакта, которому выдан"
)


def is_personal(promo: PromocodeBase) -> bool:
    return promo.user_id is not None or promo.assigned_contact is not None


def personal_promo_refusal(
    promo: PromocodeBase, owner_contact: str | None, contact: str
) -> str | None:
    """Return why ``contact`` may not use the code, or None when it may.

    ``owner_contact`` is the contact of ``promo.user_id`` (review codes only).
    """
    guest = normalize_contact(contact)
    if promo.user_id is not None and normalize_contact(owner_contact) != guest:
        return REVIEW_PROMO_MESSAGE
    if (
        promo.assigned_contact is not None
        and normalize_contact(promo.assigned_contact) != guest
    ):
        return ASSIGNED_PROMO_MESSAGE
    return None
