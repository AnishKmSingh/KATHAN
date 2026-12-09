"""Deterministic DEMONSTRATION FALLBACK for claim extraction.

Used only when no LLM API key is configured (or when explicitly requested).
It is a transparent, rule-based splitter: sentence/clause splitting, regular
expressions for times and keyword patterns for event types. It is NOT AI, it
understands far less language than an LLM, and every claim it produces is
labelled `demo_fallback` so it is never mistaken for model output.
"""

import re
from dataclasses import dataclass

from app.ai.schema import ExtractedClaim, ExtractedEntity, ExtractionPayload

METHOD = "demo_fallback"
LABEL = "Deterministic demonstration fallback (rule-based, no AI)"

_VERBS = (
    r"reached|arrived|got|came|returned|left|departed|went|switched|turned|powered|shut|called|phoned|rang|"
    r"contacted|messaged|texted|spoke|talked|met|was|stayed|remained|slept|did|didn't|never"
)
_CLAUSE_SPLIT = re.compile(rf",?\s+(?:and|then|and then)\s+(?=(?:I\s+)?(?:{_VERBS})\b)|;\s*", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")

_APPROX = r"approximately|approx\.?|around|about|roughly|nearly|close to|sometime around"
_CLOCK = r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>a\.?\s?m\.?|p\.?\s?m\.?)"
_TIME_RE = re.compile(
    rf"(?P<qual>(?:\b(?:{_APPROX}|at|after|before|by|until|till)\s+)*)"
    rf"(?:{_CLOCK}|(?P<word>midnight|noon)|(?P<h24>[01]?\d|2[0-3]):(?P<m24>[0-5]\d)\b)",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    rf"between\s+(?P<a>{_CLOCK.replace('?P<', '?P<a_')})\s+and\s+(?P<b>{_CLOCK.replace('?P<', '?P<b_')})",
    re.IGNORECASE,
)
_RELATIVE_ARRIVAL = re.compile(
    r"\bafter\s+(?:i\s+)?(?:reaching|arriving|getting|reached|arrived|got|coming|came)\s+(?:back\s+)?(?:home|there)\b",
    re.IGNORECASE,
)
_AFTER_THAT = re.compile(r"\b(?:after that|afterwards|thereafter)\b", re.IGNORECASE)

_EVENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "no_communication",
        re.compile(
            r"\b(?:did not|didn't|never|have not|haven't|had no)\s+(?:try to\s+)?"
            r"(?:contact|call|phone|ring|message|text|speak|talk|meet|communicate|any contact)",
            re.I,
        ),
    ),
    ("absence", re.compile(r"\b(?:did not|didn't|never)\s+(?:go|went|visit|come)\b|\bwas not (?:at|in|near)\b", re.I)),
    (
        "device_off",
        re.compile(
            r"\b(?:switched|turned|powered|shut)\s+(?:off|down)\b.*\b(?:phone|mobile|device)\b"
            r"|\b(?:phone|mobile|device)\b.*\b(?:switched|turned|powered)\s+off\b",
            re.I,
        ),
    ),
    (
        "device_on",
        re.compile(
            r"\b(?:switched|turned|powered)\s+on\b.*\b(?:phone|mobile|device)\b"
            r"|\b(?:phone|mobile|device)\b.*\b(?:switched|turned|powered)\s+on\b",
            re.I,
        ),
    ),
    (
        "communication",
        re.compile(
            r"\b(?:called|phoned|rang|contacted|messaged|texted|spoke (?:to|with)|talked (?:to|with)"
            r"|(?:received|got|had|made) (?:a |an )?(?:phone |video )?(?:call|message|text))\b",
            re.I,
        ),
    ),
    (
        "arrival",
        re.compile(r"\b(?:reached|arrived|got back|came back|returned|got home|came home|got to)\b", re.I),
    ),
    ("departure", re.compile(r"\b(?:left|departed|went out|walked out)\b", re.I)),
    ("presence", re.compile(r"\b(?:was|stayed|remained|slept)\b.*\b(?:at|in|home)\b", re.I)),
]
_HOME = re.compile(r"\b(?:home|my house|my residence|my place|my flat)\b", re.I)
_PLACE = re.compile(r"\b(?:at|to|near|in|from)\s+((?:[A-Z][\w'-]*\s?){1,4})")


@dataclass
class PersonRef:
    name: str
    aliases: list[str]


@dataclass
class PlaceRef:
    name: str
    keywords: list[str]


def _to_hhmm(h: str | None, m: str | None, ap: str | None) -> str | None:
    if h is None:
        return None
    hour, minute = int(h), int(m or 0)
    if ap:
        ap = ap.lower().replace(".", "").replace(" ", "")
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ap == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def _find_time(clause: str) -> tuple[str | None, str | None, str | None, str, bool]:
    """Return (time_text, start, end, precision, relative_to_previous_arrival)."""
    rng = _RANGE_RE.search(clause)
    if rng:
        start = _to_hhmm(rng.group("a_h"), rng.group("a_m"), rng.group("a_ap"))
        end = _to_hhmm(rng.group("b_h"), rng.group("b_m"), rng.group("b_ap"))
        return rng.group(0), start, end, "range", False
    m = _TIME_RE.search(clause)
    if m:
        if m.group("word"):
            start = "00:00" if m.group("word").lower() == "midnight" else "12:00"
        elif m.group("h24"):
            start = _to_hhmm(m.group("h24"), m.group("m24"), None)
        else:
            start = _to_hhmm(m.group("h"), m.group("m"), m.group("ap"))
        qual = (m.group("qual") or "").lower()
        if re.search(r"\bafter\b", qual):
            precision = "after"
        elif re.search(r"\b(?:before|by|until|till)\b", qual):
            precision = "before"
        elif re.search(rf"\b(?:{_APPROX})", qual):
            precision = "approximate"
        else:
            precision = "exact"
        return m.group(0).strip().rstrip(".").strip(), start, None, precision, False
    rel = _RELATIVE_ARRIVAL.search(clause)
    if rel:
        return rel.group(0), None, None, "after", True
    return None, None, None, "unspecified", False


def _clauses(text: str) -> list[str]:
    out: list[str] = []
    for sm in _SENTENCE.finditer(text):
        sentence = sm.group(0).strip()
        if len(sentence) < 3:
            continue
        for part in _CLAUSE_SPLIT.split(sentence):
            part = part.strip(" ,")
            if len(part) >= 3:
                out.append(part)
    return out


def extract(text: str, speaker: str, persons: list[PersonRef], places: list[PlaceRef]) -> ExtractionPayload:
    claims: list[ExtractedClaim] = []
    last_arrival_index: int | None = None
    previous_subject_is_speaker = True

    for clause in _clauses(text):
        event_type = next((name for name, pat in _EVENT_PATTERNS if pat.search(clause)), "other")
        negated = event_type in {"no_communication", "absence"}
        time_text, start, end, precision, relative = _find_time(clause)
        if event_type == "other" and time_text is None:
            continue  # not a checkable factual assertion for this simple rule set

        speaker_is_subject = bool(re.search(r"\b(?:I|me|my)\b", clause)) or (
            previous_subject_is_speaker and not re.match(r"^[A-Z][a-z]+\s", clause)
        )
        previous_subject_is_speaker = speaker_is_subject
        subject = "Speaker" if speaker_is_subject else clause.split()[0]

        counterpart = None
        entities: list[ExtractedEntity] = []
        for person in persons:
            if person.name.lower() == speaker.lower():
                continue
            for name in [person.name, *person.aliases]:
                if name and re.search(rf"\b{re.escape(name)}\b", clause, re.I):
                    counterpart = counterpart or person.name
                    entities.append(ExtractedEntity(type="person", text=name))
                    break

        location = None
        if _HOME.search(clause):
            location = "home"
        else:
            for place in places:
                if any(k and re.search(rf"\b{re.escape(k)}\b", clause, re.I) for k in [place.name, *place.keywords]):
                    location = place.name
                    break
            if location is None:
                pm = _PLACE.search(clause)
                if pm and not re.match(r"^(?:I|AM|PM)\b", pm.group(1).strip()):
                    location = pm.group(1).strip()
        if location:
            entities.append(ExtractedEntity(type="location", text=location))
        if re.search(r"\b(?:phone|mobile)\b", clause, re.I):
            entities.append(ExtractedEntity(type="device", text="phone"))
        if time_text:
            entities.append(ExtractedEntity(type="time", text=time_text))

        relative_to = None
        inferred: list[str] = []
        if relative and last_arrival_index is not None:
            relative_to = last_arrival_index
            inferred.append("time_start")
        elif _AFTER_THAT.search(clause) and claims and time_text is None:
            relative_to = len(claims)
            precision = "after"
            time_text = _AFTER_THAT.search(clause).group(0)  # type: ignore[union-attr]
            inferred.append("time_start")

        who = speaker if speaker_is_subject else subject
        received = bool(re.search(r"\b(?:received|got|had) (?:a |an )?(?:phone |video )?(?:call|message|text)\b", clause, re.I))
        loc_txt = "home" if location == "home" else (location or "a location")
        cp = counterpart or "the other person"
        action = {
            "arrival": f"reached {loc_txt}",
            "departure": f"left {loc_txt}",
            "presence": f"was at {loc_txt}",
            "absence": f"was not at {loc_txt}",
            "device_off": "switched off their phone",
            "device_on": "switched on their phone",
            "communication": f"received a call/message from {cp}" if received else f"contacted {cp}",
            "no_communication": f"did not contact {cp}",
        }.get(event_type, clause.rstrip(".").strip())
        when = f" {time_text[0].lower()}{time_text[1:]}" if time_text else ""
        if event_type == "other":
            third_person = re.sub(r"\bmy\b", "their", re.sub(r"\bI\b", who, clause.rstrip(".")))
            normalized = f"{who} states: {third_person}."
        else:
            normalized = f"{who} {action}{when}."

        claims.append(
            ExtractedClaim(
                original_sentence=clause.rstrip(".").strip(),
                normalized_claim=normalized,
                subject=subject,
                action=action,
                event_type=event_type,  # type: ignore[arg-type]
                polarity="negated" if negated else "affirmed",
                location_text=location,
                counterpart_name=counterpart,
                time_text=time_text,
                date=None,
                start_time=start,
                end_time=end,
                time_precision=precision,  # type: ignore[arg-type]
                relative_to_claim=relative_to,
                entities=entities,
                is_explicit=not inferred,
                inferred_fields=inferred,
                confidence=None,  # a rule-based splitter has no meaningful confidence score
            )
        )
        if event_type == "arrival":
            last_arrival_index = len(claims)
    return ExtractionPayload(claims=claims)
