"""Provider-independent structured output for claim extraction.

Both the LLM providers and the deterministic fallback must return data that
validates against `ExtractionPayload`. Anything else is rejected.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

EVENT_TYPES = [
    "arrival",
    "departure",
    "presence",
    "absence",
    "device_off",
    "device_on",
    "communication",
    "no_communication",
    "other",
]
PRECISIONS = ["exact", "approximate", "after", "before", "range", "unspecified"]
ENTITY_TYPES = ["person", "location", "device", "phone", "organisation", "vehicle", "time", "other"]

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ExtractedEntity(BaseModel):
    type: Literal["person", "location", "device", "phone", "organisation", "vehicle", "time", "other"]
    text: str


class ExtractedClaim(BaseModel):
    original_sentence: str = Field(min_length=1)
    normalized_claim: str = Field(min_length=1)
    subject: str
    action: str
    event_type: Literal[
        "arrival",
        "departure",
        "presence",
        "absence",
        "device_off",
        "device_on",
        "communication",
        "no_communication",
        "other",
    ]
    polarity: Literal["affirmed", "negated"]
    location_text: str | None
    counterpart_name: str | None
    time_text: str | None
    date: str | None
    start_time: str | None
    end_time: str | None
    time_precision: Literal["exact", "approximate", "after", "before", "range", "unspecified"]
    relative_to_claim: int | None
    entities: list[ExtractedEntity]
    is_explicit: bool
    inferred_fields: list[str]
    confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("start_time", "end_time")
    @classmethod
    def _check_time(cls, v: str | None) -> str | None:
        if v is not None and not _HHMM.match(v):
            raise ValueError("time must be HH:MM (24-hour)")
        return v

    @field_validator("date")
    @classmethod
    def _check_date(cls, v: str | None) -> str | None:
        if v is not None and not _DATE.match(v):
            raise ValueError("date must be YYYY-MM-DD")
        return v


class ExtractionPayload(BaseModel):
    claims: list[ExtractedClaim]


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    t = schema["type"]
    return {**schema, "type": [t, "null"]}


def llm_json_schema() -> dict[str, Any]:
    """Strict JSON schema sent to the LLM (every field required, no extras)."""
    s: dict[str, Any] = {"type": "string"}
    claim = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "original_sentence": s,
            "normalized_claim": s,
            "subject": s,
            "action": s,
            "event_type": {"type": "string", "enum": EVENT_TYPES},
            "polarity": {"type": "string", "enum": ["affirmed", "negated"]},
            "location_text": _nullable(s),
            "counterpart_name": _nullable(s),
            "time_text": _nullable(s),
            "date": _nullable(s),
            "start_time": _nullable(s),
            "end_time": _nullable(s),
            "time_precision": {"type": "string", "enum": PRECISIONS},
            "relative_to_claim": {"type": ["integer", "null"]},
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"type": {"type": "string", "enum": ENTITY_TYPES}, "text": s},
                    "required": ["type", "text"],
                },
            },
            "is_explicit": {"type": "boolean"},
            "inferred_fields": {"type": "array", "items": s},
            "confidence": {"type": ["number", "null"]},
        },
    }
    claim["required"] = list(claim["properties"].keys())
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"claims": {"type": "array", "items": claim}},
        "required": ["claims"],
    }
