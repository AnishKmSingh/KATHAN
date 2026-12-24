"""Clothing descriptions from statements, and ranking the people in a case's CCTV by clothing.

A clothing match only narrows down who to look at. It is never an identification: many people wear
the same colours, clothes change, and lighting shifts colours. The result never names anyone and
never gives a probability of identity; it lists, per described item, what was measured.

Measurement uses only what the video analysis already saved: for each tracked person, one cropped
frame (the best-scored one) and the whole frame it came from. No video is re-read, no model is run,
nothing leaves this computer. Colours are pixel statistics (Pillow + NumPy).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailed
from app.db.base import utcnow
from app.models import ClothingDescription, EvidenceItem, Person, Statement, User, VideoAppearance, VideoJob
from app.services import access, audit, storage

NOTICE = "Clothing match only – not an identification. Requires investigator confirmation."
METHOD = ("Measured on one saved frame per tracked person (the frame the video analysis kept), from pixel colours "
          "of the upper body, lower body and head. Brightness is evened out against the whole frame. No face, "
          "height or body-language analysis.")

# Colours an investigator can choose for a description.
COLOURS = ("white", "cream", "grey", "black", "navy", "blue", "red", "maroon", "pink", "orange", "yellow",
           "green", "purple", "brown")
# For each described colour: the measured pixel colours that count as it.
ACCEPT: dict[str, set[str]] = {
    "white": {"white", "cream", "light grey"},
    "cream": {"cream", "white", "light grey"},
    "grey": {"light grey", "dark grey"},
    "black": {"black/dark", "dark grey"},
    "navy": {"black/dark", "blue"},
    "blue": {"blue"},
    "red": {"red"},
    "maroon": {"red", "brown", "black/dark"},
    "pink": {"pink", "red"},
    "orange": {"orange", "brown"},
    "yellow": {"yellow"},
    "green": {"green"},
    "purple": {"purple"},
    "brown": {"brown", "orange"},
}
LIGHT = {"white", "cream", "light grey"}
MATCH_SHARE = 0.30  # described colour covers at least this much of the body part: seen
PARTIAL_SHARE = 0.12  # at least this much: partly seen
MIN_PERSON_PX = 60  # people shorter than this (original pixels) are too small to judge clothing
LOW_LIGHT_P75 = 110  # the frame's 75th-percentile brightness below this: colours are less reliable

# Body parts, as fractions of the person's box: (top, bottom, left, right).
PARTS = {"head": (0.02, 0.11, 0.38, 0.62), "top": (0.20, 0.50, 0.25, 0.75), "bottom": (0.58, 0.90, 0.25, 0.75)}


# ---- measuring -------------------------------------------------------------------------------


def pixel_names(hsv: np.ndarray) -> np.ndarray:
    """A colour name for every pixel. `hsv` is N x 3 in Pillow's scale (all channels 0-255)."""
    hue, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    names = np.where(val >= 170, "white", np.where(val >= 110, "light grey", "dark grey")).astype(object)
    cream = (sat >= 45) & (sat < 110) & (hue >= 10) & (hue < 45) & (val >= 120)
    names[cream] = "cream"
    coloured = (sat >= 70) & (val >= 55) & ~cream
    for name, lo, hi in (("red", 0, 11), ("orange", 11, 25), ("yellow", 25, 45), ("green", 45, 120), ("blue", 120, 190),
                         ("purple", 190, 225), ("pink", 225, 240), ("red", 240, 256)):
        names[coloured & (hue >= lo) & (hue < hi)] = name
    names[coloured & (hue >= 8) & (hue < 28) & (val < 130)] = "brown"
    names[(val < 55) | ((val < 95) & (sat < 80))] = "black/dark"
    return names


@dataclass
class PartColours:
    shares: dict[str, float]  # measured colour -> share of the part's pixels

    def top(self, n: int = 2) -> list[tuple[str, float]]:
        return sorted(self.shares.items(), key=lambda kv: -kv[1])[:n]

    def share(self, names: set[str]) -> float:
        return round(sum(v for k, v in self.shares.items() if k in names), 3)


@dataclass
class Measured:
    parts: dict[str, PartColours | None] = field(default_factory=dict)
    low_light: bool = False
    too_small: bool = False
    height_px: float = 0.0
    error: str | None = None


def measure_image(crop, frame, box: list[float], crop_origin: tuple[float, float], scale: float) -> Measured:  # noqa: ANN001
    """Colours of the head, upper and lower body of the person at `box` (original-frame pixels).

    `crop` is the saved crop image and `crop_origin`/`scale` map original-frame pixels into it.
    `frame` is the saved (scaled) whole frame, used only to even out brightness."""
    x1, y1, x2, y2 = box
    out = Measured(height_px=y2 - y1)
    if out.height_px < MIN_PERSON_PX:
        out.too_small = True
    gain = 1.0
    if frame is not None:
        values = np.asarray(frame.convert("HSV"))[:, :, 2]
        p75 = float(np.percentile(values, 75))
        out.low_light = p75 < LOW_LIGHT_P75
        gain = max(1.0, min(2.5, 150.0 / max(1.0, p75)))
    ox, oy = crop_origin
    bx1, by1, bx2, by2 = (x1 - ox) * scale, (y1 - oy) * scale, (x2 - ox) * scale, (y2 - oy) * scale
    w, h = bx2 - bx1, by2 - by1
    for part, (top, bottom, left, right) in PARTS.items():
        region = crop.crop((int(bx1 + w * left), int(by1 + h * top), int(bx1 + w * right), int(by1 + h * bottom)))
        hsv = np.asarray(region.convert("HSV")).reshape(-1, 3).astype(float)
        if len(hsv) < 12:
            out.parts[part] = None
            continue
        hsv[:, 2] = np.clip(hsv[:, 2] * gain, 0, 255)
        names = pixel_names(hsv.astype(int))
        values, counts = np.unique(names, return_counts=True)
        out.parts[part] = PartColours({str(v): round(float(c) / len(names), 3) for v, c in zip(values, counts, strict=True)})
    return out


@lru_cache(maxsize=4096)
def _measure_cached(crop_path: str, frame_path: str | None, box: tuple[float, ...], frame_w: int, frame_h: int) -> Measured:
    from PIL import Image

    try:
        with Image.open(storage.absolute_path(crop_path)) as im:
            crop = im.convert("RGB")
        frame = None
        if frame_path:
            try:
                with Image.open(storage.absolute_path(frame_path)) as im:
                    frame = im.convert("RGB")
            except OSError:
                frame = None
    except OSError:
        return Measured(error="The saved frame of this person could not be read.")
    x1, y1, x2, y2 = box
    # The analysis saved the box with a 15 % margin on each side, clipped to the frame, then possibly enlarged.
    mx, my = (x2 - x1) * 0.15, (y2 - y1) * 0.15
    cx1, cy1 = max(0, int(x1 - mx)), max(0, int(y1 - my))
    cx2 = min(frame_w, int(x2 + mx)) if frame_w else int(x2 + mx)
    scale = crop.width / max(1, cx2 - cx1)
    return measure_image(crop, frame, list(box), (cx1, cy1), scale)


def measure(a: VideoAppearance, job: VideoJob) -> Measured:
    if not a.crop_path:
        return Measured(error="No saved frame for this person.")
    info = job.video_info or {}
    return _measure_cached(a.crop_path, a.frame_path, tuple(float(v) for v in a.best_box), int(info.get("width") or 0),
                           int(info.get("height") or 0))


# ---- comparing -------------------------------------------------------------------------------


def _words(share: float) -> str:
    return "most" if share >= 0.5 else "some" if share >= 0.25 else "a little" if share >= 0.1 else "hardly any"


def _measured_text(p: PartColours | None) -> str:
    if p is None:
        return "not visible"
    return ", ".join(f"{name} ({_words(s)})" for name, s in p.top(2) if s >= 0.1) or "mixed"


PART_LABEL = {"top": "Top", "bottom": "Bottom", "head": "Cap / headwear"}


def compare_part(part: str, described: str, m: Measured) -> dict:
    """One described item against what was measured: match | partial | no_match | unclear."""
    colours = [c for c in described.split("/") if c]
    p = m.parts.get(part)
    item = {"part": part, "label": PART_LABEL[part], "described": described, "measured": _measured_text(p), "status": "unclear",
            "note": None, "share": 0.0}
    if m.error:
        item["note"] = m.error
        return item
    if p is None:
        item["note"] = "Not visible in the saved frame."
        return item
    if m.too_small:
        item["note"] = f"The person is only {m.height_px:.0f} px tall in the video; too small to judge clothing."
        return item
    shares = [p.share(ACCEPT.get(c, {c})) for c in colours]
    total = p.share(set().union(*(ACCEPT.get(c, {c}) for c in colours)))
    if part == "head":
        light, dark = p.share(LIGHT), p.share({"black/dark", "dark grey"})
        described_light = all(c in ("white", "cream", "grey") for c in colours)
        described_dark = all(c in ("black", "navy") for c in colours)
        if described_light and light >= 0.6:
            item["note"] = "Light colour at the head: could be a cap, or the wall behind the head."
        elif not described_dark and dark >= 0.5:
            item["status"] = "no_match"
            item["note"] = "The head looks dark (hair or dark headwear)."
        elif described_dark:
            item["note"] = "Dark at the head could be hair; a dark cap cannot be told apart."
        elif not described_light and total >= MATCH_SHARE:
            item["status"] = "match"
            item["share"] = total
        return item
    item["share"] = total
    if all(s >= PARTIAL_SHARE for s in shares) and total >= MATCH_SHARE and max(shares) >= 0.2:
        item["status"] = "match"
    elif max(shares) >= (MATCH_SHARE if len(shares) > 1 else PARTIAL_SHARE):
        item["status"] = "partial"
    else:
        item["status"] = "no_match"
    if item["status"] == "no_match" and "blue" in colours and p.share({"black/dark"}) >= 0.5:
        item["status"] = "partial"
        item["note"] = "Dark blue (such as jeans) often looks black on CCTV."
    if m.low_light and item["status"] != "match":
        dull = p.share({"brown", "orange", "dark grey"})
        if any(c in ("white", "cream") for c in colours) and dull >= MATCH_SHARE:
            item["status"] = "partial"
            item["note"] = "Dark video: a light colour can look brown, orange or grey here."
        elif item["note"] is None:
            item["note"] = "Dark video: colours are less reliable."
    return item


def compare(desc: ClothingDescription, m: Measured) -> dict:
    items = [compare_part(part, colour, m) for part, colour in
             (("top", desc.top_colour), ("bottom", desc.bottom_colour), ("head", desc.headwear_colour)) if colour]
    for thing in desc.carried or []:
        items.append({"part": "carried", "label": "Carrying", "described": thing, "measured": "not measured", "status": "not_measured", "share": 0.0,
                      "note": "Bags and laptops are not measured from the saved frames. Check the video."})
    matched = sum(1 for i in items if i["status"] == "match")
    partial = sum(1 for i in items if i["status"] == "partial")
    rank = matched + 0.5 * partial - 0.25 * sum(1 for i in items if i["status"] == "no_match")
    seen = [i["share"] for i in items if i["status"] in ("match", "partial", "no_match")]
    strength = round(sum(seen) / len(seen), 3) if seen else 0.0  # orders equal ranks; not shown as a score
    return {"items": items, "strength": strength, "matched": matched, "partial": partial, "compared": sum(1 for i in items if i["status"] != "not_measured"),
            "no_match": sum(1 for i in items if i["status"] == "no_match"), "rank": rank, "low_light": m.low_light}


# ---- descriptions ----------------------------------------------------------------------------


def _check_colour(value: str | None, field_name: str) -> str | None:
    if value is None or value == "":
        return None
    value = value.strip().lower()
    parts = value.split("/")
    if not parts or any(p not in COLOURS for p in parts) or len(parts) > 2:
        raise ValidationFailed(f"{field_name}: choose one or two of {', '.join(COLOURS)} (two as e.g. red/white).")
    return value


def _clean(data: dict) -> dict:
    out = {}
    for key, label in (("top_colour", "Top"), ("bottom_colour", "Bottom"), ("headwear_colour", "Cap / headwear")):
        if key in data:
            out[key] = _check_colour(data[key], label)
    if "carried" in data:
        out["carried"] = [c.strip()[:60] for c in (data["carried"] or []) if c and c.strip()][:5]
    if "person_name" in data:
        name = (data["person_name"] or "").strip()
        if not name:
            raise ValidationFailed("Give the name of the person described, or 'Unknown person'.")
        out["person_name"] = name[:200]
    if "quote" in data:
        out["quote"] = (data["quote"] or "").strip()[:2000] or None
    return out


def _description(db: Session, user: User, description_id: str, role: str) -> ClothingDescription:
    d = db.get(ClothingDescription, description_id)
    if not d:
        raise NotFoundError("Clothing description not found.")
    access.require(db, user, d.case_id, role, not_found="Clothing description not found.")
    return d


def list_descriptions(db: Session, case_id: str) -> list[ClothingDescription]:
    return list(db.scalars(select(ClothingDescription).where(ClothingDescription.case_id == case_id).order_by(ClothingDescription.created_at)))


def _same_case(db: Session, case_id: str, statement_id: str | None, person_id: str | None) -> None:
    if statement_id:
        st = db.get(Statement, statement_id)
        if not st or st.case_id != case_id:
            raise ValidationFailed("That statement is not in this case.")
    if person_id:
        p = db.get(Person, person_id)
        if not p or p.case_id != case_id:
            raise ValidationFailed("That person is not in this case.")


def _summary(d: ClothingDescription) -> str:
    bits = [f"top {d.top_colour}" if d.top_colour else "", f"bottom {d.bottom_colour}" if d.bottom_colour else "",
            f"cap/headwear {d.headwear_colour}" if d.headwear_colour else "", ", ".join(d.carried or [])]
    return "; ".join(b for b in bits if b) or "no items"


def _snapshot(d: ClothingDescription) -> dict:
    return {"person_name": d.person_name, "person_id": d.person_id, "statement_id": d.statement_id, "top_colour": d.top_colour,
            "bottom_colour": d.bottom_colour, "headwear_colour": d.headwear_colour, "carried": list(d.carried or []), "quote": d.quote}


def create_description(db: Session, user: User, case_id: str, data: dict) -> ClothingDescription:
    clean = _clean({"person_name": data.get("person_name"), "top_colour": data.get("top_colour"), "bottom_colour": data.get("bottom_colour"),
                    "headwear_colour": data.get("headwear_colour"), "carried": data.get("carried"), "quote": data.get("quote")})
    _same_case(db, case_id, data.get("statement_id"), data.get("person_id"))
    if not any(clean.get(k) for k in ("top_colour", "bottom_colour", "headwear_colour", "carried")):
        raise ValidationFailed("Describe at least one item: top, bottom, cap/headwear or something carried.")
    d = ClothingDescription(case_id=case_id, statement_id=data.get("statement_id") or None, person_id=data.get("person_id") or None,
                            created_by_id=user.id, **clean)
    db.add(d)
    db.flush()
    audit.record(db, action="clothing.description_added", summary=f"Clothing description added for {d.person_name}: {_summary(d)}",
                 user=user, case_id=case_id, entity_type="clothing_description", entity_id=d.id, details=_snapshot(d))
    db.commit()
    db.refresh(d)
    return d


def update_description(db: Session, user: User, description_id: str, data: dict) -> ClothingDescription:
    d = _description(db, user, description_id, "editor")
    before = _snapshot(d)
    clean = _clean(data)
    if "person_id" in data or "statement_id" in data:
        _same_case(db, d.case_id, data.get("statement_id"), data.get("person_id"))
        if "person_id" in data:
            d.person_id = data["person_id"] or None
        if "statement_id" in data:
            d.statement_id = data["statement_id"] or None
    for key, value in clean.items():
        setattr(d, key, value)
    if not any((d.top_colour, d.bottom_colour, d.headwear_colour, d.carried)):
        raise ValidationFailed("Describe at least one item: top, bottom, cap/headwear or something carried.")
    d.updated_at = utcnow()
    audit.record(db, action="clothing.description_updated", summary=f"Clothing description for {d.person_name} changed: {_summary(d)}",
                 user=user, case_id=d.case_id, entity_type="clothing_description", entity_id=d.id,
                 details={"before": before, "after": _snapshot(d)})
    db.commit()
    db.refresh(d)
    return d


def delete_description(db: Session, user: User, description_id: str) -> None:
    d = _description(db, user, description_id, "editor")
    audit.record(db, action="clothing.description_deleted", summary=f"Clothing description for {d.person_name} removed",
                 user=user, case_id=d.case_id, entity_type="clothing_description", entity_id=d.id, details=_snapshot(d))
    db.delete(d)
    db.commit()


# ---- ranking ---------------------------------------------------------------------------------


def _videos(db: Session, case_id: str) -> list[EvidenceItem]:
    return list(db.scalars(
        select(EvidenceItem).where(EvidenceItem.case_id == case_id, EvidenceItem.category == "video", EvidenceItem.is_current,
                                   EvidenceItem.approval_status == "approved").order_by(EvidenceItem.evidence_code)
    ))


def _at(item: EvidenceItem, seconds: float):  # noqa: ANN202
    from datetime import timedelta

    return item.recording_started_at + timedelta(seconds=seconds) if item.recording_started_at else None


def matches(db: Session, user: User, description_id: str) -> dict:
    """Every tracked person in the case's analysed videos, ranked by how well their clothing fits the description."""
    d = _description(db, user, description_id, "viewer")
    out: dict = {"description_id": d.id, "notice": NOTICE, "method": METHOD, "videos": [], "people": []}
    for item in _videos(db, d.case_id):
        job = db.scalar(select(VideoJob).where(VideoJob.evidence_item_id == item.id, VideoJob.kind == "analysis", VideoJob.status == "completed")
                        .order_by(VideoJob.created_at.desc()).limit(1))
        video = {"evidence_id": item.id, "evidence_code": item.evidence_code, "title": item.title, "people": 0,
                 "message": None if job else "Not analysed yet. Analyse it in AI Video Intelligence first."}
        out["videos"].append(video)
        if not job:
            continue
        for a in db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == job.id, VideoAppearance.category == "person")
                            .order_by(VideoAppearance.number)):
            video["people"] += 1
            result = compare(d, measure(a, job))
            out["people"].append({
                "appearance_id": a.id, "number": a.number, "evidence_id": item.id, "evidence_code": item.evidence_code,
                "video_title": item.title, "camera_id": item.camera_id, "camera_location": item.camera_location,
                "start_seconds": a.start_seconds, "end_seconds": a.end_seconds, "best_seconds": a.best_seconds,
                "recorded_start": _at(item, a.start_seconds), "recorded_end": _at(item, a.end_seconds), **result,
            })
    out["people"].sort(key=lambda p: (-p["rank"], -p["strength"], p["evidence_code"], p["start_seconds"]))
    return out


# ---- suggestions from statement text ---------------------------------------------------------

_COLOUR_WORDS = {
    "white": "white", "whitish": "white", "off-white": "cream", "cream": "cream", "beige": "cream",
    "grey": "grey", "gray": "grey", "greyish": "grey", "black": "black", "blackish": "black", "dark": "black", "navy": "navy",
    "blue": "blue", "bluish": "blue", "red": "red", "reddish": "red", "maroon": "maroon", "pink": "pink", "orange": "orange",
    "yellow": "yellow", "yellowish": "yellow", "green": "green", "greenish": "green", "purple": "purple", "brown": "brown",
}
_GARMENTS = {
    "top": ("hoodie", "hoody", "jacket", "shirt", "t-shirt", "tshirt", "tee", "top", "sweater", "sweatshirt", "kurta", "coat",
            "blazer", "jumper", "pullover", "vest", "uniform"),
    "bottom": ("pants", "trousers", "jeans", "shorts", "lower", "track pants", "trackpants", "joggers", "skirt", "pyjama", "pajama"),
    "head": ("cap", "hat", "helmet", "turban", "beanie", "scarf"),
}
_CARRIED = ("laptop bag", "backpack", "bag", "laptop", "suitcase", "box", "packet")
_COLOUR_RE = "|".join(sorted((re.escape(w) for w in _COLOUR_WORDS), key=len, reverse=True))
_GARMENT_RE = "|".join(sorted((re.escape(g) for gs in _GARMENTS.values() for g in gs), key=len, reverse=True))
_PHRASE = re.compile(rf"\b((?:(?:{_COLOUR_RE})(?:\s*(?:,|and|&|/|-|or)\s*|\s+)){{1,3}})(?:colou?red\s+)?({_GARMENT_RE})s?\b", re.I)
_CARRIED_RE = re.compile(rf"\b({'|'.join(re.escape(c) for c in _CARRIED)})s?\b", re.I)


def _part_of(garment: str) -> str:
    g = garment.lower()
    return next(part for part, words in _GARMENTS.items() if g in words)


def suggest(text: str, people: list[tuple[str | None, str]]) -> list[dict]:
    """Clothing phrases in a statement, one suggestion per sentence that has any.

    `people` are (person_id, name) of the case's persons: a sentence that names one is suggested for them.
    Only suggestions: the investigator decides who is described and what to save."""
    out = []
    for sentence in re.split(r"(?<=[.!?।])\s+|\n+", text or ""):
        found: dict[str, list[str]] = {}
        for m in _PHRASE.finditer(sentence):
            colours = []
            for w in re.findall(_COLOUR_RE, m.group(1), re.I):
                c = _COLOUR_WORDS[w.lower()]
                if c not in colours:
                    colours.append(c)
            part = _part_of(m.group(2))
            if part not in found:
                found[part] = colours[:2]
        carried = []
        for m in _CARRIED_RE.finditer(sentence):
            c = m.group(1).lower()
            if c == "bag" and any("bag" in x for x in carried):
                continue
            if c == "laptop" and re.search(r"laptop\s+bag", sentence, re.I):
                continue
            if c not in carried:
                carried.append(c)
        if not found and not carried:
            continue
        if not found and carried and not re.search(r"\b(carry|carrying|carried|holding|held|with|in (his|her|their) hand)", sentence, re.I):
            continue  # "my laptop was stolen" is not a description of what someone carried
        named = [(pid, name) for pid, name in people if name and re.search(rf"\b{re.escape(name.split()[0])}\b", sentence, re.I)]
        out.append({
            "quote": sentence.strip()[:2000],
            "top_colour": "/".join(found["top"]) if found.get("top") else None,
            "bottom_colour": "/".join(found["bottom"]) if found.get("bottom") else None,
            "headwear_colour": "/".join(found["head"]) if found.get("head") else None,
            "carried": carried,
            "people": [{"person_id": pid, "name": name} for pid, name in named],
        })
    return out


def statement_suggestions(db: Session, user: User, statement_id: str) -> dict:
    st = db.get(Statement, statement_id)
    if not st:
        raise NotFoundError("Statement not found.")
    access.require(db, user, st.case_id, "viewer", not_found="Statement not found.")
    english = (st.language or "").lower().startswith("en") or not st.translation_text
    text = st.text if english else st.translation_text
    people = [(p.id, p.name) for p in db.scalars(select(Person).where(Person.case_id == st.case_id))]
    return {"statement_id": st.id, "source": "original" if english else "english_translation",
            "suggestions": suggest(text or "", people)}
