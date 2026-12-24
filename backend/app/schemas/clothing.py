from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ClothingIn(BaseModel):
    person_name: str = Field(min_length=1, max_length=200)
    person_id: str | None = None
    statement_id: str | None = None
    top_colour: str | None = Field(default=None, max_length=30)
    bottom_colour: str | None = Field(default=None, max_length=30)
    headwear_colour: str | None = Field(default=None, max_length=30)
    carried: list[str] = Field(default_factory=list, max_length=5)
    quote: str | None = Field(default=None, max_length=2000)


class ClothingUpdate(BaseModel):
    """Fields to change; null clears a colour, the person link or the statement link."""

    person_name: str | None = Field(default=None, min_length=1, max_length=200)
    person_id: str | None = None
    statement_id: str | None = None
    top_colour: str | None = Field(default=None, max_length=30)
    bottom_colour: str | None = Field(default=None, max_length=30)
    headwear_colour: str | None = Field(default=None, max_length=30)
    carried: list[str] | None = Field(default=None, max_length=5)
    quote: str | None = Field(default=None, max_length=2000)


class ClothingOut(ORMModel):
    id: str
    case_id: str
    statement_id: str | None
    statement_title: str | None = None
    person_id: str | None
    person_name: str
    top_colour: str | None
    bottom_colour: str | None
    headwear_colour: str | None
    carried: list[str]
    quote: str | None
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime | None


class ClothingOptions(BaseModel):
    colours: list[str]
    notice: str


class ClothingItemResult(BaseModel):
    part: Literal["top", "bottom", "head", "carried"]
    label: str
    described: str
    measured: str
    status: Literal["match", "partial", "no_match", "unclear", "not_measured"]
    note: str | None


class ClothingPerson(BaseModel):
    appearance_id: str
    number: int
    evidence_id: str
    evidence_code: str
    video_title: str
    camera_id: str | None
    camera_location: str | None
    start_seconds: float
    end_seconds: float
    best_seconds: float
    recorded_start: datetime | None
    recorded_end: datetime | None
    items: list[ClothingItemResult]
    matched: int
    partial: int
    no_match: int
    compared: int
    low_light: bool


class ClothingVideo(BaseModel):
    evidence_id: str
    evidence_code: str
    title: str
    people: int
    message: str | None


class ClothingMatches(BaseModel):
    description_id: str
    notice: str
    method: str
    videos: list[ClothingVideo]
    people: list[ClothingPerson]


class ClothingSuggestionPerson(BaseModel):
    person_id: str | None
    name: str


class ClothingSuggestion(BaseModel):
    quote: str
    top_colour: str | None
    bottom_colour: str | None
    headwear_colour: str | None
    carried: list[str]
    people: list[ClothingSuggestionPerson]


class ClothingSuggestions(BaseModel):
    statement_id: str
    source: Literal["original", "english_translation"]
    suggestions: list[ClothingSuggestion]
