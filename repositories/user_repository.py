from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models.user import UserBase
from repositories.base import BaseRepository


def normalize_contact(contact: str | None) -> str:
    """Comparable form of a contact: Telegram usernames are case-insensitive."""
    return (contact or "").strip().lower()


class UserRepository(BaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session)

    async def get_user_by_contact(self, contact: str) -> UserBase | None:
        """Find a user ignoring letter case; an exact match wins over duplicates."""
        return await self.session.scalar(
            select(UserBase)
            .where(func.lower(UserBase.contact) == normalize_contact(contact))
            .order_by((UserBase.contact == contact).desc(), UserBase.id)
            .limit(1)
        )

    async def get_or_create_user(
        self, contact: str, user_name: str | None = None
    ) -> UserBase:
        """Return existing user or create a new one."""
        user = await self.get_user_by_contact(contact)
        if user:
            return user

        user = UserBase(contact=contact, user_name=user_name)
        self.session.add(user)
        await self.session.flush()  # populate user.id without committing
        return user

    async def increment_booking_count(self, user_id: int) -> None:
        user = await self.session.get(UserBase, user_id)
        if user:
            user.total_bookings += 1
            user.has_bookings = True
