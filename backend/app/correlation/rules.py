"""Correlation rules: one deterministic rule per claim event type.

Every rule returns a `Draft` describing:
  * status  — consistent | potential_contradiction | insufficient_evidence | unverifiable
  * which records were used and in what role (primary / supporting / context)
  * the attributes that were compared, the time difference, an explanation,
    the uncertainty and the limitations.

The wording is deliberately cautious. A record linked to a device or number is
never treated as proof of what a person did.
"""

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.core.timeutil import fmt_local, humanize_delta, to_local
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Location, Person
from app.schemas.analysis import CorrelationParams
from app.services.describe import describe_record

CONSISTENT = "consistent"
CONTRADICTION = "potential_contradiction"
INSUFFICIENT = "insufficient_evidence"
UNVERIFIABLE = "unverifiable"

OFF_EVENTS = {"shutdown", "power_off", "powered_off", "switched_off", "device_off", "shut_down", "power off"}
ON_EVENTS = {"boot", "power_on", "powered_on", "switched_on", "device_on", "startup", "boot_completed"}

LIMIT_LOCATION = (
    "A location record shows where a device associated with the person was reported to be. "
    "It does not establish who was carrying the device."
)
LIMIT_CALL = (
    "A call/SMS record shows activity between numbers or devices. "
    "It does not establish who personally placed or answered the call."
)
LIMIT_SHUTDOWN = "A shutdown event does not show that the device remained switched off afterwards."
LIMIT_CCTV = "CCTV metadata describing an individual does not identify that individual."
LIMIT_WIFI = "A Wi-Fi association shows a device connected to a network name (SSID); SSIDs are not unique to one place."
LIMIT_ABSENCE = (
    "Absence of a record only covers the data sources provided. Messaging apps, other phones "
    "or in-person contact would not appear in these records."
)
LIMIT_ACCURACY = "Reported location accuracy varies by source (GPS, Wi-Fi, cell tower)."
LIMIT_SIGHTING = (
    "An investigator-confirmed CCTV sighting is an investigator's decision after checking a possible face match "
    "against the video. It is not an automatic identification."
)
NOT_SEEN = "not seen on this camera; this does not show where the person was"
CCTV_CLOCK_MARGIN = timedelta(seconds=60)  # allowance for the camera clock and the end of a sighting


@dataclass
class Context:
    case: Case
    params: CorrelationParams
    persons: dict[str, Person]
    locations: list[Location]
    records: list[EvidenceRecord]
    items: dict[str, EvidenceItem]
    # Analysed CCTV video: (camera location, recording start, recording end, evidence code)
    footage: list[tuple[str | None, datetime, datetime, str]] = field(default_factory=list)

    @property
    def tz(self) -> str:
        return self.case.timezone


@dataclass
class Draft:
    status: str
    rule_id: str
    title: str
    explanation: str
    attributes: list[dict[str, Any]] = field(default_factory=list)
    time_difference_seconds: int | None = None
    confidence: str = "low"
    uncertainty: str = ""
    limitations: list[str] = field(default_factory=list)
    evidence: list[tuple[EvidenceRecord, str, str]] = field(default_factory=list)  # (record, role, note)


# ---- helpers ----------------------------------------------------------------


def phone_key(number: str | None) -> str | None:
    digits = re.sub(r"\D", "", number or "")
    return digits[-10:] if len(digits) >= 7 else None


def person_phones(p: Person | None) -> set[str]:
    return {k for k in (phone_key(n) for n in (p.phone_numbers if p else [])) if k}


def person_devices(p: Person | None) -> set[str]:
    return {d.strip().lower() for d in (p.device_ids if p else []) if d.strip()}


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def distance_to(rec: EvidenceRecord, loc: Location) -> float | None:
    if None in (rec.latitude, rec.longitude, loc.latitude, loc.longitude):
        return None
    return haversine_m(rec.latitude, rec.longitude, loc.latitude, loc.longitude)  # type: ignore[arg-type]


def fmt_distance(m: float) -> str:
    return f"{m:.0f} m" if m < 1000 else f"{m / 1000:.1f} km"


def residence_of(person: Person | None, ctx: Context) -> Location | None:
    if not person:
        return None
    return next(
        (l for l in ctx.locations if l.associated_person_id == person.id and l.kind == "residence" and l.latitude),
        None,
    )


def window(claim: Claim, p: CorrelationParams) -> tuple[datetime, datetime, str] | None:
    """Time window in which records are considered relevant to the claim."""
    s, e = claim.time_start, claim.time_end
    if s is None:
        return None
    exact, approx = timedelta(minutes=p.exact_tolerance_minutes), timedelta(minutes=p.approximate_tolerance_minutes)
    open_w = timedelta(hours=p.open_window_hours)
    match claim.time_precision:
        case "exact":
            return s - exact, s + exact, f"±{p.exact_tolerance_minutes} min of the stated time"
        case "approximate":
            return s - approx, s + approx, f"±{p.approximate_tolerance_minutes} min (approximate time)"
        case "after":
            return s, (e or s + open_w), f"from the stated time up to {p.open_window_hours} h later"
        case "before":
            return s - open_w, s, f"up to {p.open_window_hours} h before the stated time"
        case "range":
            return s - exact, (e or s) + exact, "the stated time range"
        case _:
            return s - approx, s + approx, f"±{p.approximate_tolerance_minutes} min"


def in_window(rec: EvidenceRecord, w: tuple[datetime, datetime, str] | None) -> bool:
    if rec.timestamp is None:
        return False
    return w is None or (w[0] <= rec.timestamp <= w[1])


def belongs_to(rec: EvidenceRecord, devices: set[str], phones: set[str]) -> bool:
    if rec.device_id and rec.device_id.strip().lower() in devices:
        return True
    if rec.record_type in {"call", "sms"}:
        if rec.direction == "outgoing":
            return phone_key(rec.phone_from) in phones
        if rec.direction == "incoming":
            return phone_key(rec.phone_to) in phones
        return phone_key(rec.phone_from) in phones or phone_key(rec.phone_to) in phones
    return False


def claim_time_label(claim: Claim, tz: str) -> str:
    when = fmt_local(claim.time_start, tz, seconds=False) if claim.time_start else "no time stated"
    prefix = {"approximate": "≈ ", "after": "after ", "before": "before ", "range": ""}.get(claim.time_precision, "")
    label = f"{prefix}{when}"
    if claim.time_precision == "range" and claim.time_end:
        label += f" – {fmt_local(claim.time_end, tz, with_date=False, seconds=False)}"
    if "time_start" in (claim.inferred_fields or []):
        label += " (inferred)"
    return label


def time_attr(claim: Claim, rec: EvidenceRecord, ctx: Context, w: tuple | None, result: str) -> dict[str, Any]:
    diff = (rec.timestamp - claim.time_start).total_seconds() if claim.time_start and rec.timestamp else None
    detail = ""
    if diff is not None:
        detail = f"Record is {humanize_delta(diff)} {'after' if diff >= 0 else 'before'} the claimed time"
        if w:
            detail += f"; window: {w[2]}"
    return {
        "attribute": "Time",
        "claim_value": f"{claim.time_text or '—'} → {claim_time_label(claim, ctx.tz)}",
        "evidence_value": fmt_local(rec.timestamp, ctx.tz),
        "result": result,
        "detail": detail,
    }


def seconds_between(claim: Claim, rec: EvidenceRecord) -> int | None:
    if claim.time_start and rec.timestamp:
        return int((rec.timestamp - claim.time_start).total_seconds())
    return None


def common_limitations(claim: Claim, records: list[EvidenceRecord], ctx: Context) -> list[str]:
    out: list[str] = []
    types = {r.record_type for r in records}
    if "location" in types:
        out += [LIMIT_LOCATION, LIMIT_ACCURACY]
    if types & {"call", "sms"}:
        out.append(LIMIT_CALL)
    if "wifi" in types:
        out.append(LIMIT_WIFI)
    if "cctv" in types:
        out.append(LIMIT_CCTV)
    if "time_start" in (claim.inferred_fields or []):
        out.append("The claim's time was inferred from another part of the statement; it was not stated explicitly.")
    if "date_rollover" in (claim.inferred_fields or []) or "date" in (claim.inferred_fields or []):
        out.append("The calendar date of the claim was taken from the statement/case reference date, not stated.")
    if claim.time_precision == "approximate":
        out.append("The claimed time is approximate; the tolerance window is an analytical assumption, not a fact.")
    if any(r.parse_warnings for r in records):
        out.append("Some records had no timezone in the source and were interpreted in the case timezone.")
    if any(ctx.items[r.evidence_item_id].is_synthetic for r in records if r.evidence_item_id in ctx.items):
        out.append("Synthetic demonstration data — not a real investigation.")
    if claim.extraction_method.startswith("llm") and claim.review_status == "pending":
        out.append("This claim was extracted by an AI model and has not yet been reviewed by an investigator.")
    return list(dict.fromkeys(out))


def unverifiable(claim: Claim, rule_id: str, reason: str, ctx: Context) -> Draft:
    return Draft(
        status=UNVERIFIABLE,
        rule_id=rule_id,
        title="Cannot be checked against the available records",
        explanation=reason,
        confidence="low",
        uncertainty="No comparison was possible, so no assessment is made.",
        limitations=common_limitations(claim, [], ctx),
    )


def speaker_ids(claim: Claim, speaker: Person | None) -> tuple[set[str], set[str]]:
    return person_devices(speaker), person_phones(speaker)


# "I was not at home" may arrive as presence+negated or absence+negated; both mean absence.
_NEGATED = {
    "presence": "absence",
    "absence": "absence",
    "communication": "no_communication",
    "no_communication": "no_communication",
}


def effective_event(claim: Claim) -> str | None:
    """What the claim asserts once negation is applied, or None if no rule can test it."""
    if claim.polarity != "negated":
        return claim.event_type
    return _NEGATED.get(claim.event_type)


def _names(person: Person | None) -> set[str]:
    return {n.strip().lower() for n in [person.name, *(person.aliases or [])] if n and n.strip()} if person else set()


def _is_about_speaker(claim: Claim, ctx: Context, speaker: Person) -> bool:
    """Whether the speaker's own records can test this claim.

    A claim about another person or a thing ("the jewellery was missing from my house") must
    not be compared with where the speaker's phone was.
    """
    subject = (claim.subject or "").strip().lower()
    me = _names(speaker) | {"speaker", "the speaker", "i", "me", "we"}
    parts = {re.sub(r"\s*\(speaker\)$", "", part).strip() for part in re.split(r"\s+and\s+|\s*[,&]\s*", subject)}
    if not subject or parts & me:
        return True
    if claim.event_type in {"device_off", "device_on"}:  # "Arjun's phone", "my phone"
        return any(re.match(rf"{re.escape(name)}['’]s\b", subject) for name in me) or subject.startswith("my ")
    # "Vikram called me": contact between the two people is checked in both directions.
    if effective_event(claim) == "communication":
        return bool(parts & _names(ctx.persons.get(claim.counterpart_person_id or "")))
    return False


# ---- rules ------------------------------------------------------------------


def _place_matches(label: str | None, loc: Location) -> bool:
    """A camera location names the reference location (its name or one of its keywords)."""
    if not label or not label.strip():
        return False
    text = label.strip().lower()
    names = {loc.name.strip().lower(), *(k.strip().lower() for k in (loc.keywords or []) if k and k.strip())}
    return text in names or loc.name.strip().lower() in text


def _sighting_end(rec: EvidenceRecord) -> datetime:
    value = (rec.raw or {}).get("end_timestamp")
    try:
        end = datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        end = None
    return end if end and end.tzinfo and rec.timestamp and end >= rec.timestamp else rec.timestamp


def _vclock(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    m, sec = divmod(whole, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


_CLAIMED = {"departure": "left", "absence": "away", "arrival": "arrived", "presence": "there"}


def video_moment(rec: EvidenceRecord, play_from: datetime, claim: Claim, ctx: Context) -> dict[str, Any] | None:
    """Where in the video the finding can be seen: the video this sighting came from, the position to play
    from (clamped to the sighting), and where the person is first and last seen in it. None if unknown."""
    name = (rec.raw or {}).get("video_filename")
    video = next((i for i in ctx.items.values() if i.category == "video" and name and i.original_filename == name), None)
    if video is None or video.recording_started_at is None or rec.timestamp is None:
        return None
    start, end = rec.timestamp, _sighting_end(rec)
    at = min(max(play_from, start), end)
    base = video.recording_started_at
    seen_from, last_seen, play = ((x - base).total_seconds() for x in (start, end, at))
    if play < 0:
        return None

    def hms(x: datetime) -> str:
        local = to_local(x, ctx.tz)
        return local.strftime("%H:%M:%S") if local else "—"

    et = effective_event(claim) or claim.event_type
    claimed = f"{_CLAIMED.get(et, et)} {claim.time_text or claim_time_label(claim, ctx.tz)}".strip()
    camera = rec.device_id or video.camera_id or "the camera"
    return {
        "evidence_item_id": video.id, "evidence_code": video.evidence_code, "camera_id": rec.device_id or video.camera_id,
        "play_from_seconds": round(play, 2), "play_from_at": at.isoformat(), "play_from_label": hms(at),
        "seen_from_seconds": round(seen_from, 2), "seen_from_at": start.isoformat(), "seen_from_label": hms(start),
        "last_seen_seconds": round(last_seen, 2), "last_seen_at": end.isoformat(), "last_seen_label": hms(end),
        "claimed": claimed,
        "summary": (f"Seen on {camera} from {hms(start)} to {hms(end)} (video {_vclock(seen_from)} – {_vclock(last_seen)}). "
                    f"Claimed: {claimed}."),
    }


def rule_cctv_sighting(claim: Claim, ctx: Context, speaker: Person | None, loc: Location | None) -> Draft | None:
    """Investigator-confirmed CCTV sightings of the speaker at the claimed place.

    * seen there after a claimed departure, or during a claimed absence -> potential contradiction
    * seen there at a time that fits a claimed arrival or presence (or before a departure) -> consistent
    * not seen while analysed footage of the place covers the claimed time -> insufficient evidence
      ("not seen on this camera; this does not show where the person was"). Never a contradiction.
    Returns None when there are neither sightings nor footage of the place, so other rules apply.
    """
    et = effective_event(claim)
    if loc is None or speaker is None or claim.time_start is None or et not in {"arrival", "presence", "absence", "departure"}:
        return None
    sightings = [r for r in ctx.records if r.record_type == "cctv" and r.person_id == speaker.id and r.timestamp
                 and _place_matches(r.location_label, loc)]
    footage = [f for f in ctx.footage if _place_matches(f[0], loc)]
    if not sightings and not footage:
        return None
    rule_id = f"CCTV-SIGHTING-{et.upper()}"
    t, m = claim.time_start, CCTV_CLOCK_MARGIN
    w = window(claim, ctx.params)
    when = claim.time_text or claim_time_label(claim, ctx.tz)

    def span(r: EvidenceRecord) -> str:
        return f"{fmt_local(r.timestamp, ctx.tz)} – {fmt_local(_sighting_end(r), ctx.tz, with_date=False)}"

    def draft(status: str, primary: EvidenceRecord, title: str, explanation: str, note: str, others: list, play_from: datetime) -> Draft:
        d = Draft(status=status, rule_id=rule_id, title=title, explanation=explanation,
                  time_difference_seconds=seconds_between(claim, primary), confidence="medium",
                  uncertainty="Depends on the investigator's confirmation of the face match and on the camera clock (allowance 60 s).",
                  limitations=[LIMIT_SIGHTING],
                  evidence=[(primary, "primary", note)] + [(r, "supporting", "Another confirmed sighting at this place.") for r in others[:3]])
        d.attributes.append({"attribute": "Place", "claim_value": f"{claim.location_text or '—'} → {loc.name}",
                             "evidence_value": f"{primary.location_label} (camera {primary.device_id or '—'})", "result": "match",
                             "detail": "The camera location names this reference location."})
        d.attributes.append({"attribute": "Person", "claim_value": claim.speaker or speaker.name, "evidence_value": f"{speaker.name} (investigator-confirmed)",
                             "result": "match", "detail": "Confirmed by an investigator in Find in CCTV; not an automatic identification."})
        moment = video_moment(primary, play_from, claim, ctx)
        if moment:  # where the investigator can see it: "Play from ..." on the finding
            d.attributes.append({"attribute": "Video moment", "claim_value": moment["claimed"],
                                 "evidence_value": f"{moment['evidence_code']} at {_vclock(moment['play_from_seconds'])} ({moment['play_from_label']})",
                                 "result": "info", "detail": moment["summary"], "video_moment": moment})
        _finish(d, claim, ctx)
        return d

    if et == "departure":
        # The first moment the person is seen at the place after the claimed departure (plus the clock allowance).
        after = sorted((r for r in sightings if _sighting_end(r) > t + m), key=lambda r: (max(r.timestamp, t + m), r.timestamp))
        if after:
            r = after[0]
            late = (_sighting_end(r) - t).total_seconds()
            return draft(CONTRADICTION, r, "Confirmed CCTV sighting after the claimed departure — requires review",
                         f"The claim states that {claim.speaker} left {loc.name} ({when}). An investigator-confirmed CCTV sighting shows "
                         f"{speaker.name} at {loc.name} {span(r)}, until {humanize_delta(late)} after the claimed time."
                         + (" The claimed time is approximate; compare the difference with how approximate it was." if claim.time_precision == "approximate" else ""),
                         "Confirmed sighting at the place after the claimed departure.", after[1:], t + m)
        before = [r for r in sightings if r.timestamp <= t + m]
        if before:
            r = max(before, key=lambda x: x.timestamp)
            return draft(CONSISTENT, r, "Confirmed CCTV sighting before the claimed departure",
                         f"The claim states that {claim.speaker} left {loc.name} ({when}). {speaker.name} was confirmed on CCTV at {loc.name} "
                         f"{span(r)}, before the claimed departure, and not after it.", "Confirmed sighting before the claimed departure.", before[:-1], r.timestamp)
        lo, hi = t, t
    elif et == "absence":
        start, end = t, (claim.time_end or t)
        during = [r for r in sightings if r.timestamp < end - m and _sighting_end(r) > start + m]
        if during:
            r = during[0]
            return draft(CONTRADICTION, r, "Confirmed CCTV sighting during the claimed absence — requires review",
                         f"The claim states that {claim.speaker} was not at {loc.name} ({when}). An investigator-confirmed CCTV sighting shows "
                         f"{speaker.name} at {loc.name} {span(r)}, which overlaps the claimed absence.",
                         "Confirmed sighting at the place during the claimed absence.", during[1:], max(r.timestamp, start))
        lo, hi = start, end
    else:  # arrival / presence
        lo, hi = (w[0], w[1]) if w else (t, t)
        fits = [r for r in sightings if r.timestamp <= hi and _sighting_end(r) >= lo]
        if fits:
            r = min(fits, key=lambda x: abs((x.timestamp - t).total_seconds()))
            verb = "arrived at" if et == "arrival" else "was at"
            return draft(CONSISTENT, r, "Confirmed CCTV sighting consistent with the claim",
                         f"The claim states that {claim.speaker} {verb} {loc.name} ({when}). An investigator-confirmed CCTV sighting shows "
                         f"{speaker.name} at {loc.name} {span(r)}" + (f", within the analysis window ({w[2]})." if w else "."),
                         "Confirmed sighting at the place at a time that fits the claim.", [x for x in fits if x is not r], r.timestamp)
    if et in {"arrival", "presence"}:  # "covers the claimed time": the stated time itself, not the tolerance window
        lo, hi = t, (claim.time_end or t)
    covering = [f for f in footage if f[1] <= lo and f[2] >= hi]
    if not covering:
        return None
    cam = covering[0]
    d = Draft(status=INSUFFICIENT, rule_id=rule_id, title="Not seen on this camera",
              explanation=(f"The claim concerns {loc.name} ({when}). Analysed CCTV of {loc.name} ({cam[3]}) covers this time, and no "
                           f"investigator-confirmed sighting of {speaker.name} there exists for it: {NOT_SEEN}."),
              confidence="low", uncertainty="Not being confirmed on camera neither supports nor questions the claim.",
              limitations=[LIMIT_SIGHTING, "The camera may not show the whole place, and not every face is visible or matched."])
    _finish(d, claim, ctx)
    return d


def rule_location(claim: Claim, ctx: Context, speaker: Person | None) -> Draft:
    """arrival / presence / absence / departure at a place."""
    et = effective_event(claim)
    rule_id = f"LOC-{et.upper()}"
    loc = next((l for l in ctx.locations if l.id == claim.location_id), None)
    cctv = rule_cctv_sighting(claim, ctx, speaker, loc)
    if cctv is not None and (cctv.status != INSUFFICIENT or loc is None or loc.latitude is None):
        return cctv
    if loc is None or loc.latitude is None:
        return unverifiable(
            claim,
            rule_id,
            f"The place in the claim ('{claim.location_text or 'not stated'}') could not be resolved to a reference "
            "location with coordinates. Add it under Case → Overview → Reference locations, then re-run the analysis.",
            ctx,
        )
    devices, _ = speaker_ids(claim, speaker)
    if not devices:
        return unverifiable(claim, rule_id, "No device is associated with the speaker, so location records cannot be linked.", ctx)
    w = window(claim, ctx.params)
    if w is None:
        return unverifiable(claim, rule_id, "The claim has no usable time reference, so it cannot be compared with timed records.", ctx)

    radius = max(loc.radius_m, ctx.params.location_radius_m)
    loc_recs = [r for r in ctx.records if r.record_type == "location" and r.device_id and r.device_id.lower() in devices]
    in_w = [r for r in loc_recs if in_window(r, w)]

    def is_near(r: EvidenceRecord) -> bool:
        d = distance_to(r, loc)
        return d is not None and d <= radius + (r.accuracy_m or 0)

    near = [r for r in in_w if is_near(r)]
    far = [r for r in in_w if not is_near(r) and distance_to(r, loc) is not None]
    wifi = [
        r
        for r in ctx.records
        if r.record_type == "wifi"
        and r.device_id
        and r.device_id.lower() in devices
        and in_window(r, w)
        and (r.location_label or "") in (loc.wifi_ssids or [])
        and (r.event or "").startswith("connect")
    ]
    anchor = claim.time_start

    def by_time(r: EvidenceRecord) -> float:
        return abs((r.timestamp - anchor).total_seconds()) if anchor and r.timestamp else 0

    positive = near if et in {"arrival", "presence"} else far
    negative = far if et in {"arrival", "presence"} else near
    if et == "departure":
        # after leaving, records should be away from the place
        positive = [r for r in in_w if r.timestamp and anchor and r.timestamp >= anchor and not is_near(r)]
        negative = [r for r in in_w if r.timestamp and anchor and r.timestamp > anchor + timedelta(minutes=ctx.params.approximate_tolerance_minutes) and is_near(r)]

    draft: Draft
    if positive:
        primary = sorted(positive, key=by_time)[0]
        d = distance_to(primary, loc) or 0
        diff = seconds_between(claim, primary)
        supporting = [r for r in positive if r is not primary][:3]
        wifi_support = wifi if et in {"arrival", "presence"} else []
        verb = {"arrival": "arrived at", "presence": "was at", "absence": "was not at", "departure": "left"}[et]
        draft = Draft(
            status=CONSISTENT,
            rule_id=rule_id,
            title=f"Location records are potentially consistent with the claim",
            explanation=(
                f"The claim states that {claim.speaker} {verb} {loc.name} ({claim.time_text or 'time as stated'}). "
                f"A location record for device {primary.device_id}, which is associated with {claim.speaker}, "
                f"places the device {fmt_distance(d)} from {loc.name} at {fmt_local(primary.timestamp, ctx.tz)}"
                + (f", {humanize_delta(diff)} {'after' if diff >= 0 else 'before'} the claimed time" if diff is not None else "")
                + f". This is within the analysis window ({w[2]})"
                + (f" and Wi-Fi records show the device connecting to {', '.join(sorted({r.location_label or '' for r in wifi_support}))}." if wifi_support else ".")
            ),
            time_difference_seconds=diff,
            confidence="high" if claim.time_precision == "exact" and d <= radius / 2 else "medium",
            evidence=[(primary, "primary", "Closest-in-time location record within the window.")]
            + [(r, "supporting", "Another location record within the window.") for r in supporting]
            + [(r, "supporting", f"Wi-Fi connection to an SSID registered for {loc.name}.") for r in wifi_support[:2]],
        )
        draft.uncertainty = (
            "The match depends on the tolerance window and the reported accuracy of the location source. "
            "It shows the device's reported position, not the person's."
        )
    elif negative:
        primary = sorted(negative, key=by_time)[0]
        d = distance_to(primary, loc) or 0
        diff = seconds_between(claim, primary)
        draft = Draft(
            status=CONTRADICTION,
            rule_id=rule_id,
            title="Location record potentially inconsistent with the claim — requires review",
            explanation=(
                f"The claim places {claim.speaker} {'at' if et != 'absence' else 'away from'} {loc.name} "
                f"({claim.time_text or 'time as stated'}). Within the analysis window ({w[2]}), a location record for "
                f"associated device {primary.device_id} places it {fmt_distance(d)} from {loc.name} "
                f"at {fmt_local(primary.timestamp, ctx.tz)}."
            ),
            time_difference_seconds=diff,
            confidence="medium",
            uncertainty="The device may not have been with the person, and location accuracy varies.",
            evidence=[(primary, "primary", "Location record within the window that does not match the claimed place.")]
            + [(r, "supporting", "Additional record within the window.") for r in negative[1:3]],
        )
    else:
        reason = (
            f"No location records for the associated device(s) fall within the analysis window ({w[2]})."
            if loc_recs
            else "No location records exist for the device(s) associated with the speaker."
        )
        draft = Draft(
            status=INSUFFICIENT,
            rule_id=rule_id,
            title="Insufficient location evidence for this claim",
            explanation=f"The claim concerns {loc.name} ({claim.time_text or 'time as stated'}). {reason}",
            confidence="low",
            uncertainty="Without records in the window, the claim can neither be supported nor questioned.",
        )

    # Context: later records placing the device elsewhere (the statement may not address them).
    if et == "arrival" and w is not None:
        horizon = w[1] + timedelta(hours=ctx.params.open_window_hours)
        later = [
            r
            for r in loc_recs
            if r.timestamp and w[1] < r.timestamp <= horizon and not is_near(r) and distance_to(r, loc) is not None
        ]
        for r in later[:3]:
            named = _nearest_named_location(r, ctx, exclude=loc)
            where = f"near {named[0].name}" if named else f"{fmt_distance(distance_to(r, loc) or 0)} from {loc.name}"
            draft.evidence.append(
                (
                    r,
                    "context",
                    f"Later record: the associated device is reported {where} at {fmt_local(r.timestamp, ctx.tz)}. "
                    "The statement does not say whether the speaker stayed at this place; potentially relevant, requires review.",
                )
            )
        if later:
            draft.explanation += (
                f" Note: {len(later)} later location record(s) place the associated device away from {loc.name} "
                "after the claimed arrival. The statement does not address this period, so this is shown as context only."
            )
    _finish(draft, claim, ctx, loc_name=loc.name)
    return draft


def _nearest_named_location(rec: EvidenceRecord, ctx: Context, exclude: Location | None = None) -> tuple[Location, float] | None:
    best: tuple[Location, float] | None = None
    for l in ctx.locations:
        if exclude and l.id == exclude.id:
            continue
        d = distance_to(rec, l)
        if d is not None and d <= max(l.radius_m, ctx.params.location_radius_m) + (rec.accuracy_m or 0):
            if best is None or d < best[1]:
                best = (l, d)
    return best


def rule_device_power(claim: Claim, ctx: Context, speaker: Person | None) -> Draft:
    turning_off = effective_event(claim) == "device_off"
    rule_id = "DEV-OFF" if turning_off else "DEV-ON"
    devices, _ = speaker_ids(claim, speaker)
    if not devices:
        return unverifiable(claim, rule_id, "No device is associated with the speaker, so device activity cannot be linked.", ctx)
    w = window(claim, ctx.params)
    if w is None:
        return unverifiable(claim, rule_id, "The claim has no usable time reference.", ctx)
    target = OFF_EVENTS if turning_off else ON_EVENTS
    dev_recs = [r for r in ctx.records if r.device_id and r.device_id.lower() in devices]
    events = [r for r in dev_recs if r.record_type == "device_event" and (r.event or "") in target and in_window(r, w)]
    word = "switched off" if turning_off else "switched on"

    if events:
        primary = min(events, key=lambda r: abs(seconds_between(claim, r) or 0))
        diff = seconds_between(claim, primary)
        draft = Draft(
            status=CONSISTENT,
            rule_id=rule_id,
            title=f"Device activity record potentially consistent with the claim",
            explanation=(
                f"The claim states that {claim.speaker} {word} their phone ({claim.time_text or 'time as stated'}). "
                f"A device activity record for associated device {primary.device_id} shows a '{primary.event}' event at "
                f"{fmt_local(primary.timestamp, ctx.tz)}"
                + (f" ({humanize_delta(diff)} {'after' if diff >= 0 else 'before'} the claimed time)" if diff is not None else "")
                + "."
            ),
            time_difference_seconds=diff,
            confidence="high" if claim.time_precision == "exact" and abs(diff or 0) <= 120 else "medium",
            uncertainty="The record shows a device event; it does not show who operated the device.",
            evidence=[(primary, "primary", f"'{primary.event}' event within the window.")],
        )
    else:
        after = [r for r in dev_recs if in_window(r, w) and r.timestamp and claim.time_start and r.timestamp > claim.time_start]
        if turning_off and after:
            primary = after[0]
            draft = Draft(
                status=CONTRADICTION,
                rule_id=rule_id,
                title="Device activity potentially inconsistent with the claim — requires review",
                explanation=(
                    f"No shutdown event was found near the claimed time, and records show activity from the associated "
                    f"device at {fmt_local(primary.timestamp, ctx.tz)}, after the time the phone was said to be switched off."
                ),
                time_difference_seconds=seconds_between(claim, primary),
                confidence="low",
                uncertainty="Device logs may be incomplete; network-side records can be delayed.",
                evidence=[(primary, "primary", "Activity after the claimed switch-off time.")],
            )
        else:
            draft = Draft(
                status=INSUFFICIENT,
                rule_id=rule_id,
                title="Insufficient device activity evidence",
                explanation=f"No device activity records for the associated device(s) fall within the analysis window ({w[2]}).",
                confidence="low",
                uncertainty="Without records in the window, no assessment is made.",
            )

    if turning_off and claim.time_start:
        horizon = claim.time_start + timedelta(hours=ctx.params.open_window_hours)
        later = [r for r in dev_recs if r.timestamp and w[1] < r.timestamp <= horizon]
        for r in later[:4]:
            draft.evidence.append(
                (r, "context", "Later activity of the associated device. The statement does not say the phone stayed off; shown as context.")
            )
        if later:
            draft.explanation += (
                f" Note: {len(later)} later record(s) show activity from the associated device after this time "
                f"(first at {fmt_local(later[0].timestamp, ctx.tz)}). The claim does not state that the device "
                "remained off, so these are context, not a contradiction."
            )
        draft.limitations.append(LIMIT_SHUTDOWN)
    _finish(draft, claim, ctx)
    return draft


def _comms(ctx: Context, devices: set[str], phones: set[str], other: set[str], w: tuple | None) -> tuple[list, list]:
    """Return (speaker→other, other→speaker) call/SMS records within the window."""
    out, inc = [], []
    for r in ctx.records:
        if r.record_type not in {"call", "sms"} or not in_window(r, w):
            continue
        f, t = phone_key(r.phone_from), phone_key(r.phone_to)
        speaker_side_from = f in phones or (r.direction == "outgoing" and r.device_id and r.device_id.lower() in devices)
        speaker_side_to = t in phones or (r.direction == "incoming" and r.device_id and r.device_id.lower() in devices)
        if speaker_side_from and t in other:
            out.append(r)
        elif speaker_side_to and f in other:
            inc.append(r)
    return out, inc


def _cdr_covers(ctx: Context, devices: set[str], phones: set[str], w: tuple | None) -> bool:
    items = {
        r.evidence_item_id
        for r in ctx.records
        if r.record_type in {"call", "sms"} and belongs_to(r, devices, phones)
    }
    if not items:
        return False
    if w is None:
        return True
    # The call-record file must overlap the analysis window for an absence of records to mean anything.
    return any(
        ctx.items[i].earliest_timestamp is not None
        and ctx.items[i].latest_timestamp is not None
        and ctx.items[i].earliest_timestamp <= w[1]
        and ctx.items[i].latest_timestamp >= w[0]
        for i in items
    )


def rule_communication(claim: Claim, ctx: Context, speaker: Person | None) -> Draft:
    negated = effective_event(claim) == "no_communication"
    rule_id = "COMM-NONE" if negated else "COMM-CONTACT"
    other = ctx.persons.get(claim.counterpart_person_id or "")
    if other is None:
        return unverifiable(claim, rule_id, "The other person in the claim could not be matched to a person in this case.", ctx)
    other_phones = person_phones(other)
    devices, phones = speaker_ids(claim, speaker)
    if not other_phones:
        return unverifiable(claim, rule_id, f"No phone number is registered for {other.name}, so call records cannot be matched.", ctx)
    if not (devices or phones):
        return unverifiable(claim, rule_id, "No phone number or device is associated with the speaker.", ctx)

    w = window(claim, ctx.params)
    if w is None and not negated:
        return unverifiable(claim, rule_id, "The claim has no usable time reference.", ctx)
    if w is None:
        w_desc = "across all available records"
    else:
        w_desc = w[2]
    outgoing, incoming = _comms(ctx, devices, phones, other_phones, w)
    covers = _cdr_covers(ctx, devices, phones, w)
    period = (
        f"between {fmt_local(w[0], ctx.tz, seconds=False)} and {fmt_local(w[1], ctx.tz, seconds=False)}" if w else "in the records"
    )

    if negated:
        if outgoing:
            primary = outgoing[0]
            diff = seconds_between(claim, primary)
            draft = Draft(
                status=CONTRADICTION,
                rule_id=rule_id,
                title=f"Outgoing contact to {other.name}'s number — potential inconsistency requiring review",
                explanation=(
                    f"The claim states that {claim.speaker} did not contact {other.name} "
                    f"({claim.time_text or 'no time stated'}). Call/SMS records show {len(outgoing)} outgoing "
                    f"contact(s) from a number/device associated with {claim.speaker} to a number registered for "
                    f"{other.name} {period}. The first is at {fmt_local(primary.timestamp, ctx.tz)}: "
                    f"{describe_record(primary)}."
                ),
                time_difference_seconds=diff,
                confidence="medium",
                uncertainty=(
                    "The record links numbers/devices, not people. Who used the phone, and whether the claim's time "
                    "reference was understood correctly, require investigator review."
                ),
                evidence=[(primary, "primary", f"Outgoing record to {other.name}'s registered number within the window.")]
                + [(r, "supporting", "Further outgoing record to the same number.") for r in outgoing[1:4]],
            )
        elif covers:
            draft = Draft(
                status=CONSISTENT,
                rule_id=rule_id,
                title=f"No outgoing contact to {other.name} found in the call records",
                explanation=(
                    f"The claim states that {claim.speaker} did not contact {other.name}. The call/SMS records provided "
                    f"contain no outgoing contact from {claim.speaker}'s associated numbers/devices to {other.name}'s "
                    f"number {period}."
                ),
                confidence="low",
                uncertainty="This is based on the absence of a record, which is weaker than a positive match.",
                limitations=[LIMIT_ABSENCE],
            )
        else:
            draft = Draft(
                status=INSUFFICIENT,
                rule_id=rule_id,
                title="No call records cover this period",
                explanation=f"No call/SMS records for {claim.speaker}'s associated numbers/devices cover the period {w_desc}.",
                confidence="low",
                uncertainty="Without call records for the period, no assessment is made.",
            )
        for r in incoming[:3]:
            draft.evidence.append(
                (r, "context", f"Incoming contact from {other.name}'s registered number. This alone does not contradict a claim of not contacting them.")
            )
        # Location / CCTV context around the other person's residence during the window
        res = residence_of(other, ctx)
        if res is not None:
            near_res = [
                r
                for r in ctx.records
                if r.record_type == "location"
                and r.device_id
                and r.device_id.lower() in devices
                and in_window(r, w)
                and (distance_to(r, res) or 1e12) <= max(res.radius_m, ctx.params.location_radius_m) + (r.accuracy_m or 0)
            ]
            for r in near_res[:3]:
                draft.evidence.append(
                    (r, "context", f"Associated device reported {fmt_distance(distance_to(r, res) or 0)} from {res.name} during this period. Potentially relevant; requires review.")
                )
            cctv = [
                r
                for r in ctx.records
                if r.record_type == "cctv"
                and in_window(r, w)
                and (distance_to(r, res) or 1e12) <= max(res.radius_m, ctx.params.location_radius_m) * 2
            ]
            for r in cctv[:3]:
                draft.evidence.append(
                    (r, "context", f"CCTV metadata near {res.name} during this period. It does not identify the individual recorded.")
                )
            if near_res or cctv:
                draft.explanation += (
                    f" Additional context: {len(near_res)} location record(s) of the associated device near {res.name}"
                    + (f" and {len(cctv)} CCTV metadata record(s) near that address" if cctv else "")
                    + " fall in the same period. These are shown for review and are not treated as proof of presence or identity."
                )
                draft.limitations.append(LIMIT_LOCATION)
                if cctv:
                    draft.limitations.append(LIMIT_CCTV)
    else:
        matches = outgoing + incoming
        if matches:
            primary = min(matches, key=lambda r: abs(seconds_between(claim, r) or 0))
            diff = seconds_between(claim, primary)
            draft = Draft(
                status=CONSISTENT,
                rule_id=rule_id,
                title=f"Call record potentially consistent with contact with {other.name}",
                explanation=(
                    f"The claim states that {claim.speaker} contacted {other.name} ({claim.time_text or 'time as stated'}). "
                    f"A record at {fmt_local(primary.timestamp, ctx.tz)} shows: {describe_record(primary)}"
                    + (f" — {humanize_delta(diff)} from the claimed time." if diff is not None else ".")
                ),
                time_difference_seconds=diff,
                confidence="high" if claim.time_precision == "exact" else "medium",
                uncertainty="The record links numbers/devices, not people.",
                evidence=[(primary, "primary", "Closest matching call/SMS record within the window.")]
                + [(r, "supporting", "Further contact record within the window.") for r in matches if r is not primary][:3],
            )
        elif covers:
            draft = Draft(
                status=CONTRADICTION,
                rule_id=rule_id,
                title=f"No call record found for the claimed contact with {other.name} — requires review",
                explanation=(
                    f"The claim states that {claim.speaker} contacted {other.name} ({claim.time_text}). The call/SMS "
                    f"records provided cover this period but contain no contact between their registered numbers {period}."
                ),
                confidence="low",
                uncertainty="Contact may have happened through channels not covered by these records.",
                limitations=[LIMIT_ABSENCE],
            )
        else:
            draft = Draft(
                status=INSUFFICIENT,
                rule_id=rule_id,
                title="No call records cover this period",
                explanation=f"No call/SMS records for the associated numbers cover the analysis window ({w_desc}).",
                confidence="low",
                uncertainty="Without call records for the period, no assessment is made.",
            )
    _finish(draft, claim, ctx)
    return draft


def _finish(draft: Draft, claim: Claim, ctx: Context, loc_name: str | None = None) -> None:
    """Add comparison attributes for the primary record and the standard limitations."""
    records = [r for r, _, _ in draft.evidence]
    primary = next((r for r, role, _ in draft.evidence if role == "primary"), None)
    w = window(claim, ctx.params)
    if primary is not None:
        result = "match" if draft.status == CONSISTENT else ("mismatch" if draft.status == CONTRADICTION else "info")
        time_result = "match" if in_window(primary, w) else "info"
        draft.attributes.append(time_attr(claim, primary, ctx, w, time_result))
        src = ctx.items.get(primary.evidence_item_id)
        if primary.device_id:
            draft.attributes.append(
                {
                    "attribute": "Device",
                    "claim_value": f"Device(s) associated with {claim.speaker}",
                    "evidence_value": primary.device_id,
                    "result": "match",
                    "detail": "Association entered by the investigator in the case's person record (not proof of use).",
                }
            )
        if primary.record_type in {"call", "sms"}:
            other = ctx.persons.get(claim.counterpart_person_id or "")
            draft.attributes.append(
                {
                    "attribute": "Counterpart number",
                    "claim_value": other.name if other else "—",
                    "evidence_value": f"{primary.phone_from} → {primary.phone_to} ({primary.direction or 'direction n/a'})",
                    "result": "match",
                    "detail": f"Number registered for {other.name}: {', '.join(other.phone_numbers)}" if other else "",
                }
            )
            draft.attributes.append(
                {
                    "attribute": "Polarity",
                    "claim_value": "Claims NO contact" if effective_event(claim) == "no_communication" else "Claims contact",
                    "evidence_value": "Contact recorded",
                    "result": result,
                    "detail": "",
                }
            )
        if primary.record_type == "location" and loc_name:
            loc = next((l for l in ctx.locations if l.id == claim.location_id), None)
            d = distance_to(primary, loc) if loc else None
            draft.attributes.append(
                {
                    "attribute": "Location",
                    "claim_value": f"{claim.location_text or '—'} → {loc_name}",
                    "evidence_value": f"{primary.latitude:.5f}, {primary.longitude:.5f}"
                    + (f" (±{primary.accuracy_m:.0f} m)" if primary.accuracy_m else ""),
                    "result": result,
                    "detail": f"{fmt_distance(d)} from the reference point (radius {max(loc.radius_m, ctx.params.location_radius_m):.0f} m)" if d is not None and loc else "",
                }
            )
        if primary.record_type == "device_event":
            draft.attributes.append(
                {
                    "attribute": "Event",
                    "claim_value": claim.event_type.replace("_", " "),
                    "evidence_value": primary.event or "—",
                    "result": result,
                    "detail": "",
                }
            )
        if src:
            draft.attributes.append(
                {
                    "attribute": "Source",
                    "claim_value": f"Statement sentence (chars {claim.char_start}–{claim.char_end})",
                    "evidence_value": f"{src.label} · {src.original_filename} · row {primary.row_index}",
                    "result": "info",
                    "detail": f"SHA-256 {src.sha256[:16]}…",
                }
            )
    draft.limitations = list(dict.fromkeys([*draft.limitations, *common_limitations(claim, records, ctx)]))


RULES = {
    "arrival": rule_location,
    "presence": rule_location,
    "absence": rule_location,
    "departure": rule_location,
    "device_off": rule_device_power,
    "device_on": rule_device_power,
    "communication": rule_communication,
    "no_communication": rule_communication,
}


def evaluate(claim: Claim, ctx: Context, speaker: Person | None) -> Draft:
    """Apply the rule matching the claim's event type. `speaker` is the person who made the statement."""
    rule = RULES.get(claim.event_type)
    if rule is None:
        draft = unverifiable(
            claim,
            "GENERIC",
            "No deterministic rule covers this kind of claim. It needs manual review by the investigator.",
            ctx,
        )
        w = window(claim, ctx.params)
        if w is not None:
            nearby = [r for r in ctx.records if in_window(r, w)][:6]
            for r in nearby:
                draft.evidence.append(
                    (r, "context", f"Recorded within the claim's time window ({w[2]}). Shown for manual review; not compared automatically.")
                )
            if nearby:
                draft.explanation += (
                    f" {len(nearby)} record(s) fall within the claim's time window and are listed as context for manual review."
                )
                draft.limitations = list(dict.fromkeys([*draft.limitations, *common_limitations(claim, nearby, ctx)]))
        return draft
    if speaker is None:
        return unverifiable(claim, "NO-SPEAKER", "The statement is not linked to a person in this case.", ctx)
    if not _is_about_speaker(claim, ctx, speaker):
        return unverifiable(
            claim,
            "OTHER-SUBJECT",
            f"This claim is about '{claim.subject}', not about {speaker.name}. {speaker.name}'s own device and phone records "
            "cannot confirm or question it, so no automatic comparison was made. Please review it manually.",
            ctx,
        )
    if effective_event(claim) is None:
        return unverifiable(
            claim,
            "NEGATED",
            f"The claim says that something did not happen ('{claim.event_type.replace('_', ' ')}'). No rule can test that "
            "reliably, so no automatic comparison was made. Please review it manually.",
            ctx,
        )
    return rule(claim, ctx, speaker)
