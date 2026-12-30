"""Structured output for AI gap analysis: JSON schemas sent to the LLM, and strict validation.

Nothing the model returns is trusted as is:
* the JSON must match the schema (Pydantic);
* every reference code must exist in the case, or the gap is discarded;
* a policy quote must be found verbatim in the document, or the requirement is discarded;
* "possible violation" needs cited evidence, otherwise it is recorded as "unverifiable".
"""

import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.errors import ServiceUnavailable

GAP_TYPES = ["contradiction", "unsupported_claim", "missing_information", "policy_requirement"]
POLICY_ASSESSMENTS = ["not_applicable", "possible_violation", "compliance_unverifiable"]
PRIORITIES = ["high", "medium", "low"]

_S = {"type": "string"}
_NULLABLE_S = {"type": ["string", "null"]}
_LIST_S = {"type": "array", "items": _S}


def _object(properties: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


POLICY_SCHEMA = _object(
    {
        "is_policy": {"type": "boolean"},
        "requirements": {
            "type": "array",
            "items": _object(
                {
                    "requirement": _S,
                    "source_quote": _S,
                    "section": _NULLABLE_S,
                    "applies_to": _NULLABLE_S,
                    "evidence_of_compliance": _NULLABLE_S,
                }
            ),
        },
    }
)

GAPS_SCHEMA = _object(
    {
        "gaps": {
            "type": "array",
            "items": _object(
                {
                    "title": _S,
                    "gap_type": {"type": "string", "enum": GAP_TYPES},
                    "policy_assessment": {"type": "string", "enum": POLICY_ASSESSMENTS},
                    "priority": {"type": "string", "enum": PRIORITIES},
                    "reason": _S,
                    "description": _S,
                    "suggested_evidence": _S,
                    "claim_refs": _LIST_S,
                    "finding_refs": _LIST_S,
                    "evidence_refs": _LIST_S,
                    "requirement_refs": _LIST_S,
                }
            ),
        }
    }
)


TASKS_SCHEMA = _object(
    {
        "tasks": {
            "type": "array",
            "items": _object(
                {
                    "title": _S,
                    "description": _S,
                    "steps": _LIST_S,
                    "evidence_to_collect": _S,
                    "related_claim_refs": _LIST_S,
                }
            ),
        }
    }
)


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())
    return v or None


class RequirementDraft(BaseModel):
    requirement: str = Field(min_length=1)
    source_quote: str = Field(min_length=1)
    section: str | None = None
    applies_to: str | None = None
    evidence_of_compliance: str | None = None

    @field_validator("section", "applies_to", "evidence_of_compliance")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)


class PolicyPayload(BaseModel):
    is_policy: bool
    requirements: list[RequirementDraft]


class GapDraft(BaseModel):
    title: str = Field(min_length=1)
    gap_type: Literal["contradiction", "unsupported_claim", "missing_information", "policy_requirement"]
    policy_assessment: Literal["not_applicable", "possible_violation", "compliance_unverifiable"]
    priority: Literal["high", "medium", "low"]
    reason: str
    description: str
    suggested_evidence: str
    claim_refs: list[str] = []
    finding_refs: list[str] = []
    evidence_refs: list[str] = []
    requirement_refs: list[str] = []

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = _clean(v) or ""
        if not v:
            raise ValueError("empty title")
        return v[:255]

    @field_validator("claim_refs", "finding_refs", "evidence_refs", "requirement_refs")
    @classmethod
    def _refs(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for ref in v:
            ref = re.sub(r"\s+", "", ref).upper()
            if ref and ref not in out:
                out.append(ref)
        return out


class GapsPayload(BaseModel):
    gaps: list[GapDraft]


class TaskDraft(BaseModel):
    title: str
    description: str
    steps: list[str]
    evidence_to_collect: str
    related_claim_refs: list[str] = []

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = _clean(v) or ""
        if not v:
            raise ValueError("empty title")
        return v[:255]

    @field_validator("steps")
    @classmethod
    def _steps(cls, v: list[str]) -> list[str]:
        return [s for s in (_clean(x) for x in v) if s][:6]

    @field_validator("related_claim_refs")
    @classmethod
    def _refs(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(re.sub(r"\s+", "", r).upper() for r in v if r.strip()))


class TasksPayload(BaseModel):
    tasks: list[TaskDraft]


def parse_policy(data: dict, provider: str) -> PolicyPayload:
    try:
        return PolicyPayload.model_validate(data)
    except ValidationError as exc:
        raise ServiceUnavailable(f"{provider} returned policy requirements that do not match the schema: {exc}") from exc


def parse_gaps(data: dict, provider: str) -> GapsPayload:
    try:
        return GapsPayload.model_validate(data)
    except ValidationError as exc:
        raise ServiceUnavailable(f"{provider} returned gaps that do not match the schema: {exc}") from exc


def parse_tasks(data: dict, provider: str) -> TasksPayload:
    try:
        return TasksPayload.model_validate(data)
    except ValidationError as exc:
        raise ServiceUnavailable(f"{provider} returned tasks that do not match the schema: {exc}") from exc


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    """The quote appears in the document, ignoring differences in whitespace and case."""
    q = _squash(quote)
    return bool(q) and q in _squash(text)


def similar_title(a: str, b: str) -> float:
    norm = lambda s: re.sub(r"[^a-z0-9 ]+", "", s.lower())  # noqa: E731
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from", "has", "have", "in", "is", "it", "its",
    "no", "not", "of", "on", "or", "the", "to", "was", "were", "with", "yet", "any", "missing", "obtained", "established",
}


def key_words(title: str) -> set[str]:
    """Content words of a title: lower case, possessive 's removed, common and filler words dropped."""
    words = re.findall(r"[a-z0-9]+", title.lower().replace("'s", "").replace("\u2019s", ""))
    return {w for w in words if w not in _STOPWORDS}


def word_overlap(a: str, b: str) -> float:
    """Shared key words, as a share of the shorter title's key words (0 to 1)."""
    wa, wb = key_words(a), key_words(b)
    return len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0


def is_duplicate(title: str, gap_type: str, refs: frozenset[str], existing: list[tuple[str, str, frozenset[str]]]) -> str | None:
    """The title of an existing gap that this one repeats, if any.

    A repeat is a near-identical title (any items), or the same type of gap about exactly the
    same items whose title is broadly similar in letters or shares at least half its key words.
    Two different things missing about the same items (e.g. a witness and CCTV footage for one
    claim) share few key words and are both kept.
    """
    for other_title, other_type, other_refs in existing:
        if similar_title(title, other_title) >= 0.85:
            return other_title
        if refs == other_refs and gap_type == other_type and (
            similar_title(title, other_title) >= 0.5 or word_overlap(title, other_title) >= 0.5
        ):
            return other_title
    return None


def task_duplicate(title: str, same_gap: list[str], other_gaps: list[str]) -> str | None:
    """The title of an existing task this one repeats: broadly similar within the same gap,
    near-identical in another gap."""
    for other in same_gap:
        if similar_title(title, other) >= 0.6 or word_overlap(title, other) >= 0.6:
            return other
    for other in other_gaps:
        if similar_title(title, other) >= 0.85:
            return other
    return None
