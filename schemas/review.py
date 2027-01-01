from datetime import date

from pydantic import BaseModel, Field, field_validator


# Same limit as in the bot; keeps the admin chat message within Telegram's 4096 characters.
MAX_ANSWER_LENGTH = 1000


class ReviewSubmitRequest(BaseModel):
    bookingPublicId: str

    ratingExpectations: int = Field(ge=1, le=10)
    ratingComfort: int = Field(ge=1, le=10)
    ratingCleanliness: int = Field(ge=1, le=10)
    ratingCommunication: int = Field(ge=1, le=10)
    ratingLocation: int = Field(ge=1, le=10)
    ratingRecommendation: int = Field(ge=1, le=10)

    likedMost: str = Field(max_length=MAX_ANSWER_LENGTH)
    improvement: str = Field(max_length=MAX_ANSWER_LENGTH)
    publicReview: str = Field(max_length=MAX_ANSWER_LENGTH)

    @field_validator("likedMost", "improvement", "publicReview")
    @classmethod
    def non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Поле не может быть пустым")
        return v


class ReviewSubmitResponse(BaseModel):
    ok: bool
    reviewId: int
    rewardPromoCode: str
    validUntil: date


class PublicReviewItem(BaseModel):
    reviewId: int
    text: str
    avgRating: float
    stayMonth: str


class PublicReviewsResponse(BaseModel):
    items: list[PublicReviewItem]
    total: int
    averageRating: float
