"""Ask KATHAN: a case chatbot that answers from the case's own records.

How an answer is made:
- KATHAN's own code does every lookup and count ("tools" below): objects and people in the analysed videos,
  statements and claims, the timeline, analysis findings and Find in CCTV results.
- An AI model (the configured OpenAI or Gemini provider) chooses which lookups to run and words the answer.
  It receives only the text results of those lookups: never a video, frame, photo or face.
- Every fact in an answer carries a source ([S1], [S2]...) that the page turns into a link: a video moment
  (played with the green box), a claim or an evidence item.
- Without an AI provider (or with assistant_use_llm off) simple questions are answered by fixed rules:
  "how many chairs", "when does a laptop appear", and nothing is sent anywhere.

Detection results are what the detector found, not certainties; possible face matches are not identifications.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFoundError, ServiceUnavailable, ValidationFailed
from app.models import (
    AssistantConversation,
    AssistantMessage,
    Case,
    Claim,
    EvidenceItem,
    Finding,
    Person,
    Statement,
    User,
    VideoAppearance,
    VideoDetection,
    VideoFaceReview,
    VideoJob,
)
from app.services import audit
from app.video.labels import LABELS, OBJECT_LABELS

MAX_QUESTION = 1000
MAX_HISTORY = 8
MAX_LIST = 25

# Words people use -> detector labels. Plurals are handled by stripping a final "s".
SYNONYMS = {
    "people": "person", "persons": "person", "man": "person", "men": "person", "woman": "person", "women": "person",
    "phone": "cell phone", "phones": "cell phone", "mobile": "cell phone", "mobiles": "cell phone", "cellphone": "cell phone",
    "bag": "backpack", "bags": "backpack", "purse": "handbag", "luggage": "suitcase", "notebook": "laptop", "macbook": "laptop",
    "bike": "motorcycle", "scooter": "motorcycle", "cycle": "bicycle", "seat": "chair", "seats": "chair",
}
LABEL_NAME = {"cell phone": "phone"}


def _clock(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


@dataclass
class Context:
    db: Session
    user: User
    case: Case
    sources: list[dict] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.case.timezone or "UTC")

    def when(self, t: datetime | None) -> str | None:
        return t.astimezone(self.tz).strftime("%d %b %Y %H:%M:%S") if t else None

    def source(self, **s: Any) -> str:
        ref = f"S{len(self.sources) + 1}"
        self.sources.append({"ref": ref, **s})
        return ref


# ---- lookups --------------------------------------------------------------------------------------------------


def _videos(ctx: Context) -> list[tuple[EvidenceItem, VideoJob | None]]:
    """The case's current, approved videos and the newest completed analysis of each."""
    out = []
    items = ctx.db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == ctx.case.id, EvidenceItem.category == "video",
                                                      EvidenceItem.is_current, EvidenceItem.approval_status == "approved")
                           .order_by(EvidenceItem.evidence_code))
    for item in items:
        job = ctx.db.scalar(select(VideoJob).where(VideoJob.evidence_item_id == item.id, VideoJob.kind == "analysis",
                                                   VideoJob.status == "completed").order_by(VideoJob.created_at.desc()).limit(1))
        out.append((item, job))
    return out


def _searched(job: VideoJob) -> list[str]:
    """The object types this analysis looked for (older analyses looked only for people and vehicles)."""
    classes = ((job.stats or {}).get("model") or {}).get("classes")
    return list(classes) if classes else ["person", "bicycle", "car", "motorcycle", "bus", "truck"]


def _pick_videos(ctx: Context, evidence_code: str | None) -> list[tuple[EvidenceItem, VideoJob | None]]:
    videos = _videos(ctx)
    if evidence_code:
        videos = [v for v in videos if v[0].evidence_code.lower() == evidence_code.strip().lower()]
    return videos


def _video_note(item: EvidenceItem, job: VideoJob | None, label: str) -> str | None:
    if job is None:
        return f"{item.evidence_code} has not been analysed by AI Video Intelligence yet."
    if label not in _searched(job):
        return (f"{item.evidence_code} was analysed before KATHAN looked for {label}s: analyse it again "
                f"(AI Video Intelligence) to search it for {label}s.")
    return None


def tool_case_overview(ctx: Context) -> dict:
    db, case = ctx.db, ctx.case
    persons = list(db.scalars(select(Person).where(Person.case_id == case.id).order_by(Person.created_at)))
    names = {p.id: p.name for p in persons}
    statements = list(db.scalars(select(Statement).where(Statement.case_id == case.id).order_by(Statement.created_at)))
    claims = Counter(db.scalars(select(Claim.statement_id).where(Claim.case_id == case.id, Claim.review_status != "rejected")))
    evidence = list(db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id, EvidenceItem.is_current)
                               .order_by(EvidenceItem.evidence_code)))
    videos = {item.id: job for item, job in _videos(ctx)}
    out_evidence = []
    for e in evidence:
        row: dict[str, Any] = {"code": e.evidence_code, "category": e.category, "title": e.title, "approval": e.approval_status,
                               "source": ctx.source(kind="evidence", evidence_id=e.id, evidence_code=e.evidence_code, label=e.title)}
        if e.category == "video":
            job = videos.get(e.id)
            row |= {"camera": " · ".join(x for x in (e.camera_id, e.camera_location) if x) or None,
                    "recording_start": ctx.when(e.recording_started_at) or "not set",
                    "analysed": bool(job), "duration_seconds": ((job.video_info or {}).get("duration_seconds") if job else None),
                    "detected_counts": (dict(db.execute(select(VideoAppearance.label, func.count()).where(VideoAppearance.job_id == job.id)
                                                        .group_by(VideoAppearance.label)).all()) if job else {}),
                    "object_types_searched": _searched(job) if job else []}
        elif e.record_count:
            row["records"] = e.record_count
        out_evidence.append(row)
    return {
        "case": {"title": case.title, "case_number": case.case_number, "category": case.category,
                 "incident_date": str(case.incident_date) if case.incident_date else None, "timezone": case.timezone},
        "people": [{"name": p.name, "role": p.role, "phones": p.phone_numbers, "devices": p.device_ids} for p in persons],
        "statements": [{"title": s.title, "person": names.get(s.person_id), "language": s.language, "claims": claims.get(s.id, 0),
                        "source": ctx.source(kind="statement", statement_id=s.id, label=s.title)} for s in statements],
        "evidence": out_evidence,
    }


def tool_count_objects(ctx: Context, label: str, evidence_code: str | None = None) -> dict:
    """How many of an object type the detector found in each analysed video."""
    db = ctx.db
    results, notes = [], []
    for item, job in _pick_videos(ctx, evidence_code):
        if note := _video_note(item, job, label):
            notes.append(note)
            continue
        tracks = db.scalar(select(func.count()).select_from(VideoAppearance).where(VideoAppearance.job_id == job.id,
                                                                                    VideoAppearance.label == label)) or 0
        row: dict[str, Any] = {"video": item.evidence_code, "camera": item.camera_id, "location": item.camera_location,
                               "tracked_separately": tracks, "most_visible_at_once": 0}
        if tracks:
            per_frame = db.execute(
                select(VideoDetection.frame_number, func.min(VideoDetection.seconds), func.count(func.distinct(VideoDetection.track_id)))
                .where(VideoDetection.job_id == job.id, VideoDetection.label == label)
                .group_by(VideoDetection.frame_number).order_by(func.count(func.distinct(VideoDetection.track_id)).desc(),
                                                                VideoDetection.frame_number).limit(1)
            ).first()
            if per_frame:
                _, seconds, n = per_frame
                row |= {"most_visible_at_once": n, "at_video_time": _clock(seconds), "at_recorded_time": _recorded(ctx, item, seconds)}
                best = db.scalar(select(VideoAppearance).where(VideoAppearance.job_id == job.id, VideoAppearance.label == label,
                                                               VideoAppearance.start_seconds <= seconds + 0.5,
                                                               VideoAppearance.end_seconds >= seconds - 0.5)
                                 .order_by(VideoAppearance.max_confidence.desc()).limit(1))
                if best:
                    row["source"] = ctx.source(kind="video", evidence_id=item.id, evidence_code=item.evidence_code, appearance_id=best.id,
                                               seconds=seconds, label=f"{_name(label)} in {item.evidence_code} at {_clock(seconds)}")
        results.append(row)
    return {
        "object": label, "videos": results, "not_searched": notes,
        "how_counted": ("most_visible_at_once = the most seen in one analysed frame: the best estimate of how many there are. "
                        "tracked_separately can count the same object more than once if it was hidden and seen again. "
                        "Objects hidden behind others, out of shot or very small are missed; the detector can also be wrong."),
    }


def _recorded(ctx: Context, item: EvidenceItem, seconds: float) -> str | None:
    if not item.recording_started_at:
        return None
    from datetime import timedelta

    return ctx.when(item.recording_started_at + timedelta(seconds=seconds))


def _name(label: str) -> str:
    return LABEL_NAME.get(label, label)


def _holders(ctx: Context, job: VideoJob, a: VideoAppearance) -> list[dict]:
    """Tracked people whose box contains this object's centre in the same frame: who it was with, never whose it is."""
    db = ctx.db
    obj = list(db.scalars(select(VideoDetection).where(VideoDetection.appearance_id == a.id).limit(2000)))
    frames = {d.frame_number: d for d in obj}
    if not frames:
        return []
    people = db.execute(
        select(VideoDetection.frame_number, VideoDetection.appearance_id, VideoDetection.x1, VideoDetection.y1, VideoDetection.x2, VideoDetection.y2)
        .where(VideoDetection.job_id == job.id, VideoDetection.label == "person", VideoDetection.frame_number.in_(list(frames)))
    ).all()
    together: Counter[str] = Counter()
    for frame, pid, x1, y1, x2, y2 in people:
        d = frames[frame]
        cx, cy = (d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            together[pid] += 1
    out = []
    for pid, n in together.most_common(3):
        if n < max(2, len(frames) // 5):
            continue
        p = db.get(VideoAppearance, pid)
        confirmed = db.scalars(select(Person.name).join(VideoFaceReview, VideoFaceReview.person_id == Person.id)
                               .where(VideoFaceReview.appearance_id == pid, VideoFaceReview.status == "confirmed")).all()
        out.append({"tracked_person": p.number if p else None, "frames_together": n, "frames_of_object": len(frames),
                    "identified_by_investigator_as": list(confirmed) or None})
    return out


def tool_find_objects(ctx: Context, label: str, evidence_code: str | None = None) -> dict:
    """When and where an object type (or people) appears in the analysed videos."""
    db = ctx.db
    found, notes = [], []
    for item, job in _pick_videos(ctx, evidence_code):
        if note := _video_note(item, job, label):
            notes.append(note)
            continue
        rows = list(db.scalars(select(VideoAppearance).where(VideoAppearance.job_id == job.id, VideoAppearance.label == label)
                               .order_by(VideoAppearance.start_seconds).limit(MAX_LIST)))
        for a in rows:
            row = {"video": item.evidence_code, "camera": item.camera_id, "location": item.camera_location,
                   "track": a.number, "video_time": f"{_clock(a.start_seconds)}–{_clock(a.end_seconds)}",
                   "recorded_time": _recorded(ctx, item, a.start_seconds), "detector_confidence": round(a.max_confidence, 2),
                   "source": ctx.source(kind="video", evidence_id=item.id, evidence_code=item.evidence_code, appearance_id=a.id,
                                        seconds=a.best_seconds, label=f"{_name(label).capitalize()} {a.number} in {item.evidence_code} at {_clock(a.start_seconds)}")}
            if label != "person":
                row["seen_with_tracked_people"] = _holders(ctx, job, a)
            found.append(row)
    return {"object": label, "appearances": found, "not_searched": notes,
            "note": "detector_confidence is the detector's score, not a probability. 'seen_with_tracked_people' means the object was "
                    "inside a person's box in those frames (carried, held or just in front of them): it does not show whose it is. "
                    "The video cannot show an object's brand or owner."}


def tool_search_claims(ctx: Context, person: str | None = None, keywords: str | None = None) -> dict:
    """Claims from the case's statements, optionally for one person and/or containing words."""
    db = ctx.db
    persons = {p.id: p.name for p in db.scalars(select(Person).where(Person.case_id == ctx.case.id))}
    statements = {s.id: s for s in db.scalars(select(Statement).where(Statement.case_id == ctx.case.id))}
    wanted = None
    if person:
        q = person.strip().lower()
        wanted = {pid for pid, n in persons.items() if q in n.lower() or n.lower() in q or _similar(q, n.lower())}
        if not wanted:
            return {"claims": [], "note": f"No person called '{person}' in this case. People: {', '.join(persons.values())}."}
    words = [w for w in re.findall(r"\w+", (keywords or "").lower()) if len(w) > 2]
    out = []
    for c in db.scalars(select(Claim).where(Claim.case_id == ctx.case.id, Claim.review_status != "rejected").order_by(Claim.claim_code)):
        st = statements.get(c.statement_id)
        speaker_id = st.person_id if st else None
        if wanted and not ({speaker_id, c.counterpart_person_id} & wanted):
            continue
        text = f"{c.normalized_claim} {c.original_sentence}".lower()
        if words and not any(w in text or w.rstrip("s") in text for w in words):
            continue
        out.append({"code": c.claim_code, "speaker": persons.get(speaker_id) or c.speaker, "claim": c.normalized_claim,
                    "original_sentence": c.original_sentence, "event_type": c.event_type,
                    "stated_time": ctx.when(c.time_start) or "no time stated", "time_precision": c.time_precision,
                    "place": c.location_text, "review_status": c.review_status,
                    "source": ctx.source(kind="claim", claim_id=c.id, claim_code=c.claim_code, statement_id=c.statement_id,
                                         label=f"{c.claim_code}: {c.normalized_claim[:80]}")})
        if len(out) >= 60:
            break
    return {"claims": out, "note": "Claims are what people said in their statements, not established facts."}


def _similar(a: str, b: str) -> bool:
    """Spelling variants of a name (Samrit / Samriddh, Ananya / Ananaya): same first three letters."""
    return len(a) >= 3 and len(b) >= 3 and a[:3] == b[:3]


def tool_timeline(ctx: Context, person: str | None = None) -> dict:
    from app.services.timeline import build_timeline

    tl = build_timeline(ctx.db, ctx.case)
    names = {p.id: p.name for p in tl.persons}
    wanted = {pid for pid, n in names.items() if person and (person.lower() in n.lower() or _similar(person.lower(), n.lower()))}
    events = [e for e in tl.events if not person or set(e.person_ids) & wanted]
    out = []
    for e in events[:60]:
        src = (ctx.source(kind="claim", claim_id=e.source_ref.get("claim_id"), claim_code=e.source_ref.get("claim_code"),
                          statement_id=e.source_ref.get("statement_id"), label=e.label[:90]) if e.kind == "claim"
               else ctx.source(kind="evidence", evidence_id=e.source_ref.get("evidence_item_id"), label=e.label[:90]))
        out.append({"time": ctx.when(e.start), "kind": e.lane, "event": e.label, "people": [names.get(p) for p in e.person_ids],
                    "source": src})
    return {"events": out, "claims_without_time": len(tl.excluded_without_time),
            "videos_without_recording_start": [v["evidence_code"] for v in tl.videos_without_time]}


def tool_findings(ctx: Context) -> dict:
    from app.correlation.engine import latest_run

    run = latest_run(ctx.db, ctx.case.id)
    if not run:
        return {"findings": [], "note": "The analysis (Analysis tab) has not been run for this case yet."}
    claims = {c.id: c for c in ctx.db.scalars(select(Claim).where(Claim.case_id == ctx.case.id))}
    out = []
    for f in ctx.db.scalars(select(Finding).where(Finding.run_id == run.id).order_by(Finding.finding_code).limit(60)):
        c = claims.get(f.claim_id)
        out.append({"code": f.finding_code, "status": f.status.replace("_", " "), "title": f.title, "explanation": f.explanation,
                    "claim": c.claim_code if c else None, "confidence": f.confidence, "review_status": f.review_status,
                    "source": ctx.source(kind="claim", claim_id=f.claim_id, claim_code=c.claim_code if c else None,
                                         statement_id=c.statement_id if c else None, label=f"{f.finding_code}: {f.title[:80]}")})
    return {"findings": out, "note": "Findings are rule-based comparisons for an investigator to review, not conclusions."}


def tool_cctv_face_matches(ctx: Context, person: str) -> dict:
    from app.services.video_faces import search_person

    people = list(ctx.db.scalars(select(Person).where(Person.case_id == ctx.case.id)))
    q = person.strip().lower()
    match = next((p for p in people if q in p.name.lower() or p.name.lower() in q or _similar(q, p.name.lower())), None)
    if not match:
        return {"note": f"No person called '{person}' in this case. People: {', '.join(p.name for p in people)}."}
    r = search_person(ctx.db, ctx.user, match.id)
    moments = []
    for m in r["moments"][:10]:
        moments.append({"video": m["evidence_code"], "video_time": f"{_clock(m['start_seconds'])}–{_clock(m['end_seconds'])}",
                        "recorded_time": ctx.when(m["recorded_start"]), "face_similarity": m["score"], "strength": m["strength"],
                        "investigator_review": (m["review"] or {}).get("status") or "not reviewed",
                        "source": ctx.source(kind="video", evidence_id=m["evidence_id"], evidence_code=m["evidence_code"],
                                             appearance_id=m["appearance_id"], seconds=m["face_seconds"], face_id=m["face_id"],
                                             label=f"Possible match: {match.name} in {m['evidence_code']} at {_clock(m['face_seconds'])}")})
    return {"person": match.name, "photo": (r["reference"] or {}).get("status") or "no photograph added",
            "moments": moments, "videos": [{"video": v["evidence_code"], "status": v["status"], "message": v["message"]} for v in r["videos"]],
            "note": "face_similarity is a similarity score (not a probability). Only moments marked 'confirmed' were checked by an "
                    "investigator; the others are possible matches that need confirmation."}


# ---- people meeting: collisions, handovers, talking close together ----------------------------------------------

CONTACT_IOU = 0.05  # boxes overlap at least this much (intersection over union)...
CONTACT_GAP = 0.6  # ...or their centres are closer than this many box heights
EVENT_GAP_SECONDS = 1.5  # contact frames closer than this belong to one meeting


def _who(ctx: Context, item: EvidenceItem, job: VideoJob, appearance_ids: set[str]) -> dict[str, dict]:
    """Who each tracked person may be: investigator-confirmed names, and the closest face match among the case's people.

    A face match is a similarity score for an investigator to check, never an identification."""
    import numpy as np

    from app.models import PersonFaceReference, VideoFace
    from app.services.video_faces import latest_face_job

    db = ctx.db
    threshold = get_settings().video_face_threshold
    out: dict[str, dict] = {aid: {"confirmed_as": [], "rejected_as": [], "possible_face_match": None} for aid in appearance_ids}
    for aid, name, status in db.execute(
        select(VideoFaceReview.appearance_id, Person.name, VideoFaceReview.status).join(Person, Person.id == VideoFaceReview.person_id)
        .where(VideoFaceReview.appearance_id.in_(appearance_ids), VideoFaceReview.status.in_(("confirmed", "rejected")))
    ):
        out[aid]["confirmed_as" if status == "confirmed" else "rejected_as"].append(name)
    faces_job = latest_face_job(db, job.id, ("completed",))
    refs = [(p.name, np.frombuffer(r.vector, np.float32)) for r, p in db.execute(
        select(PersonFaceReference, Person).join(Person, Person.id == PersonFaceReference.person_id)
        .where(Person.case_id == ctx.case.id, PersonFaceReference.status == "ready")) if r.vector]
    if faces_job and refs:
        best: dict[str, tuple[float, str]] = {}
        for f in db.scalars(select(VideoFace).where(VideoFace.job_id == faces_job.id, VideoFace.appearance_id.in_(appearance_ids))):
            v = np.frombuffer(f.vector, np.float32)
            for name, ref in refs:
                if name in out[f.appearance_id]["rejected_as"]:
                    continue
                score = float(np.dot(ref, v))
                if f.appearance_id not in best or score > best[f.appearance_id][0]:
                    best[f.appearance_id] = (score, name)
        for aid, (score, name) in best.items():
            out[aid]["possible_face_match"] = {"person": name, "face_similarity": round(score, 3),
                                               "strength": "possible" if score >= threshold else "weak"}
    for aid, w in out.items():
        if not w["confirmed_as"] and w["possible_face_match"] is None:
            w["note"] = "no usable face seen" if faces_job else "faces not indexed for this video"
    return out


def _names(w: dict, threshold_only: bool = True) -> set[str]:
    names = set(w["confirmed_as"])
    m = w.get("possible_face_match")
    if m and (m["strength"] == "possible" or not threshold_only):
        names.add(m["person"])
    return names


def tool_people_meeting(ctx: Context, person_a: str | None = None, person_b: str | None = None, evidence_code: str | None = None) -> dict:
    """Moments in the videos when two tracked people come into contact or very close: a collision, a handover, a meeting."""
    db = ctx.db
    people = {p.name for p in db.scalars(select(Person).where(Person.case_id == ctx.case.id))}

    def resolve(q: str | None) -> str | None:
        if not q:
            return None
        q = q.strip().lower()
        return next((n for n in people if q in n.lower() or n.lower() in q or _similar(q, n.lower())), None)

    wanted = [n for n in (resolve(person_a), resolve(person_b)) if n]
    events, notes = [], []
    for item, job in _pick_videos(ctx, evidence_code):
        if job is None:
            notes.append(f"{item.evidence_code} has not been analysed by AI Video Intelligence yet.")
            continue
        numbers = dict(db.execute(select(VideoAppearance.id, VideoAppearance.number).where(VideoAppearance.job_id == job.id,
                                                                                         VideoAppearance.category == "person")).all())
        frames: dict[int, list] = {}
        for aid, frame, sec, x1, y1, x2, y2 in db.execute(
            select(VideoDetection.appearance_id, VideoDetection.frame_number, VideoDetection.seconds,
                   VideoDetection.x1, VideoDetection.y1, VideoDetection.x2, VideoDetection.y2)
            .where(VideoDetection.job_id == job.id, VideoDetection.label == "person")
        ):
            frames.setdefault(frame, []).append((aid, sec, x1, y1, x2, y2))
        contacts: dict[tuple[str, str], list[tuple[float, float, float]]] = {}
        for boxes in frames.values():
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    a, b = sorted((boxes[i], boxes[j]), key=lambda x: x[0])
                    ix = max(0.0, min(a[4], b[4]) - max(a[2], b[2]))
                    iy = max(0.0, min(a[5], b[5]) - max(a[3], b[3]))
                    inter = ix * iy
                    union = (a[4] - a[2]) * (a[5] - a[3]) + (b[4] - b[2]) * (b[5] - b[3]) - inter
                    iou = inter / union if union > 0 else 0.0
                    height = ((a[5] - a[3]) + (b[5] - b[3])) / 2 or 1.0
                    gap = (((a[2] + a[4]) / 2 - (b[2] + b[4]) / 2) ** 2 + ((a[3] + a[5]) / 2 - (b[3] + b[5]) / 2) ** 2) ** 0.5 / height
                    if iou >= CONTACT_IOU or gap <= CONTACT_GAP:
                        contacts.setdefault((a[0], b[0]), []).append((a[1], iou, gap))
        found = []
        for (a, b), hits in contacts.items():
            hits.sort()
            run = [hits[0]]
            for h in hits[1:] + [None]:
                if h is not None and h[0] - run[-1][0] <= EVENT_GAP_SECONDS:
                    run.append(h)
                    continue
                closest = max(run, key=lambda r: (r[1], -r[2]))
                found.append((a, b, run[0][0], run[-1][0], closest[0], closest[1], closest[2], len(run)))
                if h is not None:
                    run = [h]
        if not found:
            continue
        who = _who(ctx, item, job, {x for f in found for x in f[:2]})
        for a, b, start, end, at, iou, gap, n in found:
            names_a, names_b = _names(who[a]), _names(who[b])
            match = "none"
            if len(wanted) == 2 and ((wanted[0] in names_a and wanted[1] in names_b) or (wanted[1] in names_a and wanted[0] in names_b)):
                match = "both"
            elif wanted and any(w in names_a | names_b for w in wanted):
                match = "one"
            events.append({
                "video": item.evidence_code, "camera": item.camera_id, "location": item.camera_location,
                "video_time": _clock(start) if end - start < 0.5 else f"{_clock(start)}–{_clock(end)}",
                "closest_at_video_time": _clock(at), "closest_seconds": round(at, 2), "recorded_time": _recorded(ctx, item, at),
                "contact": "boxes overlap" if iou >= CONTACT_IOU else "very close", "overlap": round(iou, 2), "frames_in_contact": n,
                "person_1": {"tracked_person": numbers.get(a), **who[a]}, "person_2": {"tracked_person": numbers.get(b), **who[b]},
                "matches_the_people_asked_about": match if wanted else None,
                "_rank": ({"both": 0, "one": 1, "none": 2}[match], -iou, gap),
                "source": ctx.source(kind="video", evidence_id=item.id, evidence_code=item.evidence_code, appearance_id=a, other_appearance_id=b,
                                     seconds=at, label=f"People {numbers.get(a)} and {numbers.get(b)} meet in {item.evidence_code} at {_clock(at)}"),
            })
    events.sort(key=lambda e: e.pop("_rank"))
    return {
        "people_asked_about": wanted or None, "events": events[:12], "more_events": max(0, len(events) - 12), "not_searched": notes,
        "how_found": ("KATHAN compares the boxes of every two tracked people in each analysed frame (about 5 per second). 'boxes overlap' or "
                      "'very close' can be a collision, a handover or a conversation, but also two people one behind the other as seen by the "
                      "camera: the investigator must watch the moment. video_time is the time in the video file and is always known; "
                      "recorded_time needs the video's recording start. Who each tracked person is comes only from investigator confirmations "
                      "or face similarity (a possible match, not an identification); 'weak' face matches must not be treated as matches."),
    }


TOOLS: dict[str, tuple[Any, str, dict]] = {
    "case_overview": (tool_case_overview, "The case: people, statements, evidence items and what was detected in each video.", {}),
    "count_objects": (tool_count_objects, "Count an object type (or people/vehicles) in the analysed videos.", {
        "label": {"type": "string", "enum": list(LABELS)},
        "evidence_code": {"type": ["string", "null"], "description": "One video, e.g. EV-001; null for all videos."}}),
    "find_objects": (tool_find_objects, "When and where an object type (or people) appears in the videos, and which tracked people it was with.", {
        "label": {"type": "string", "enum": list(LABELS)},
        "evidence_code": {"type": ["string", "null"], "description": "One video, e.g. EV-001; null for all videos."}}),
    "search_claims": (tool_search_claims, "Claims from the statements. Filter by person name and/or keywords (null for all).", {
        "person": {"type": ["string", "null"]}, "keywords": {"type": ["string", "null"]}}),
    "timeline": (tool_timeline, "Events with a clock time, in order. Optionally one person's.", {"person": {"type": ["string", "null"]}}),
    "people_meeting": (tool_people_meeting, "Moments in the CCTV when two tracked people collide, touch or come very close (meeting, handover), "
                       "with the video timestamp and who each person may be. Use for any question about people meeting, colliding or passing "
                       "something.", {
        "person_a": {"type": ["string", "null"]}, "person_b": {"type": ["string", "null"]},
        "evidence_code": {"type": ["string", "null"], "description": "One video, e.g. EV-001; null for all videos."}}),
    "findings": (tool_findings, "Results of the case analysis: supported claims and potential contradictions.", {}),
    "cctv_face_matches": (tool_cctv_face_matches, "Find in CCTV: moments a tracked person's face is similar to a case person's photograph.", {
        "person": {"type": "string"}}),
}


def _tool_specs() -> list[dict]:
    return [{"type": "function", "function": {"name": name, "description": desc, "strict": True,
                                              "parameters": {"type": "object", "properties": props, "required": list(props),
                                                             "additionalProperties": False}}}
            for name, (_, desc, props) in TOOLS.items()]


def run_tool(ctx: Context, name: str, args: dict) -> dict:
    if name not in TOOLS:
        return {"error": f"Unknown lookup {name}."}
    fn = TOOLS[name][0]
    ctx.tools_used.append(name)
    try:
        return fn(ctx, **{k: v for k, v in args.items() if k in TOOLS[name][2]})
    except (TypeError, ValueError) as exc:
        return {"error": str(exc)}


SYSTEM = """You are "Ask KATHAN", the assistant inside KATHAN, an investigation-support system. Today you help with one case.

Rules:
- Answer ONLY from the results of the lookups (tools). Use them before answering any question about the case. Never use general knowledge about the case's people, places or objects.
- Every fact you state must cite the source reference(s) given in the lookup results, written like [S3]. Do not invent references.
- Numbers (counts, times, scores) must be copied exactly from lookup results. For "how many", give most_visible_at_once as the count, and say briefly how it was counted and what can be missed.
- Never claim to identify a person from video. A face similarity is a possible match unless the lookup says it was confirmed by an investigator. Scores are not probabilities.
- The video cannot show whose an object is, or its brand or model. If asked, say so plainly and point to what the statements say instead.
- Statements and claims are what people said, not facts. Say "X says ..." for them.
- If the lookups do not contain the answer, say what is missing and how the investigator can get it (e.g. analyse a video again, set a recording start time, add a photo).
- Video moments: the time inside the video (e.g. "EV-002 at 0:05") is always known, even when the recording start is not set. Always give it, and add the clock time only when the lookup has one. Never say a CCTV moment cannot be found just because the recording start is missing.
- For people meeting, colliding, bumping into each other or handing something over, use people_meeting (not the timeline: the timeline holds statement times, not CCTV moments). Give the best moment first, say who each tracked person may be and how sure that is, and ask the investigator to watch the moment.
- When a question is about something a person said happened, also check the CCTV lookups if the event could be visible in the videos, and say whether the video shows it.
- Be short and clear: a direct answer first, then the key details. Plain language; no markdown headings. Answer in the language of the question."""


def _openai(messages: list[dict], tools: list[dict]) -> dict:
    s = get_settings()
    try:
        r = httpx.post("https://api.openai.com/v1/chat/completions",
                       headers={"Authorization": f"Bearer {s.openai_api_key.get_secret_value()}"},
                       json={"model": s.openai_model, "messages": messages, "temperature": 0.1} | ({"tools": tools} if tools else {}),
                       timeout=s.assistant_timeout_seconds)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]
    except httpx.HTTPStatusError as exc:
        raise ServiceUnavailable(f"OpenAI API error {exc.response.status_code}: {exc.response.text[:300]}") from exc
    except (httpx.HTTPError, KeyError, IndexError) as exc:
        raise ServiceUnavailable(f"OpenAI API request failed: {exc}") from exc


# The AI call, replaceable in tests.
chat_completion = _openai


def _ask_llm(ctx: Context, question: str, history: list[dict]) -> str:
    s = get_settings()
    messages: list[dict] = [{"role": "system", "content": SYSTEM},
                            {"role": "system", "content": f"Case: {ctx.case.title} ({ctx.case.case_number}). Times are in {ctx.case.timezone}."}]
    messages += [{"role": h["role"], "content": h["content"]} for h in history]
    messages.append({"role": "user", "content": question})
    tools = _tool_specs()
    for _ in range(s.assistant_max_tool_rounds):
        reply = chat_completion(messages, tools)
        calls = reply.get("tool_calls") or []
        if not calls:
            return (reply.get("content") or "").strip()
        messages.append({"role": "assistant", "content": reply.get("content"), "tool_calls": calls})
        for call in calls:
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = run_tool(ctx, call["function"]["name"], args)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)[:30000]})
    # Out of lookup rounds: answer from what was found, without more lookups.
    messages.append({"role": "user", "content": "Answer now from the lookups above."})
    return (chat_completion(messages, []).get("content") or "").strip()


# ---- fixed rules, used without an AI provider ---------------------------------------------------------------------


def find_label(question: str) -> str | None:
    words = re.findall(r"[a-z]+", question.lower())
    text = " ".join(words)
    if "cell phone" in text or "mobile phone" in text:
        return "cell phone"
    for w in words:
        for cand in (w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith("es") else w):
            if cand in LABELS:
                return cand
            if cand in SYNONYMS:
                return SYNONYMS[cand]
        if w in SYNONYMS:
            return SYNONYMS[w]
    return None


def _ask_rules(ctx: Context, question: str) -> str:
    q = question.lower()
    if re.search(r"collid|collision|bump|crash|clash|meet|met\b|hand(?:ed|s)? over|handover|together|touch|takra", q):
        names = [p.name for p in ctx.db.scalars(select(Person).where(Person.case_id == ctx.case.id))]
        words = re.findall(r"\w+", q)
        asked = [n for n in names if any(w == n.lower() or _similar(w, n.lower()) for w in words)]
        code = m[0].upper() if (m := re.search(r"ev-\d+", q)) else None
        r = run_tool(ctx, "people_meeting", {"person_a": asked[0] if asked else None, "person_b": asked[1] if len(asked) > 1 else None,
                                             "evidence_code": code})
        if not r["events"]:
            return "\n".join(r["not_searched"] or ["No two tracked people come into contact in the analysed videos."])

        def who(p: dict) -> str:
            if p["confirmed_as"]:
                return f"person {p['tracked_person']} (confirmed by an investigator as {', '.join(p['confirmed_as'])})"
            m = p.get("possible_face_match")
            if m and m["strength"] == "possible":
                return f"person {p['tracked_person']} (face similar to {m['person']}, {m['face_similarity']}: possible match)"
            return f"person {p['tracked_person']} (not identified)"

        lines = ["Moments when two tracked people come into contact, best first:"]
        for e in r["events"][:5]:
            lines.append(f"• {e['video']} at {e['closest_at_video_time']}" + (f" ({e['recorded_time']})" if e.get("recorded_time") else "")
                         + f": {who(e['person_1'])} and {who(e['person_2'])}, {e['contact']} [{e['source']}].")
        return "\n".join(lines) + ("\n\nWatch each moment: overlapping boxes can also be one person standing behind the other. "
                                   "Face matches are possible matches for an investigator to confirm, not identifications.")
    label = find_label(question)
    code = m[0].upper() if (m := re.search(r"ev-\d+", q)) else None
    if label and re.search(r"how many|count|number of|kitne|kitni", q):
        r = run_tool(ctx, "count_objects", {"label": label, "evidence_code": code})
        lines = []
        for v in r["videos"]:
            if v["most_visible_at_once"]:
                at = f" at {v['at_video_time']}" + (f" ({v['at_recorded_time']})" if v.get("at_recorded_time") else "")
                lines.append(f"{v['video']}: up to {v['most_visible_at_once']} {_name(label)}{'s' if v['most_visible_at_once'] != 1 else ''} "
                             f"visible at once{at}{f' [{v['source']}]' if v.get('source') else ''}.")
            else:
                lines.append(f"{v['video']}: no {_name(label)} detected.")
        lines += r["not_searched"]
        return "\n".join(lines or ["This case has no analysed videos."]) + "\n\nThe count is the most seen in one analysed frame. Hidden, very small or out-of-shot objects are missed, and the detector can be wrong."
    if label:
        r = run_tool(ctx, "find_objects", {"label": label, "evidence_code": code})
        lines = []
        for a in r["appearances"]:
            when = f" ({a['recorded_time']})" if a.get("recorded_time") else ""
            withp = a.get("seen_with_tracked_people") or []
            who = ""
            if withp:
                p = withp[0]
                named = f", identified by an investigator as {', '.join(p['identified_by_investigator_as'])}" if p["identified_by_investigator_as"] else ""
                who = f", with tracked person {p['tracked_person']}{named}"
            lines.append(f"{a['video']} {a['video_time']}{when}: {_name(label)} {a['track']}{who} [{a['source']}].")
        lines += r["not_searched"]
        if not r["appearances"] and not r["not_searched"]:
            lines.append(f"No {_name(label)} was detected in the analysed videos.")
        return "\n".join(lines) + ("\n\nThe video cannot show whose an object is, or its brand." if label != "person" else "")
    return ("Without an AI provider I can only answer questions about objects in the videos, like \"How many chairs are in EV-001?\" "
            "or \"When does a laptop appear?\". Ask your administrator to set up an AI provider for other questions.")


# ---- entry point ---------------------------------------------------------------------------------------------------


CONVERSATION_NOT_FOUND = "Conversation not found."


def _conversation(db: Session, user: User, conversation_id: str, case_id: str | None = None) -> AssistantConversation:
    """A chat is private to the person who started it, and only while they can still see its case."""
    from app.services import access

    c = db.get(AssistantConversation, conversation_id)
    if not c or c.user_id != user.id or (case_id and c.case_id != case_id):
        raise NotFoundError(CONVERSATION_NOT_FOUND)
    access.require(db, user, c.case_id, "viewer", not_found=CONVERSATION_NOT_FOUND)
    return c


def _message_out(m: AssistantMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "sources": m.sources or [], "method": m.method,
            "lookups": m.lookups or [], "warnings": m.warnings or [], "sent_to_ai": m.sent_to_ai, "created_at": m.created_at}


def _conversation_out(c: AssistantConversation, messages: int | None = None) -> dict:
    return {"id": c.id, "case_id": c.case_id, "title": c.title, "created_at": c.created_at, "updated_at": c.updated_at, "messages": messages}


def list_conversations(db: Session, user: User, case: Case) -> list[dict]:
    rows = db.execute(
        select(AssistantConversation, func.count(AssistantMessage.id))
        .outerjoin(AssistantMessage, AssistantMessage.conversation_id == AssistantConversation.id)
        .where(AssistantConversation.case_id == case.id, AssistantConversation.user_id == user.id)
        .group_by(AssistantConversation.id).order_by(AssistantConversation.updated_at.desc()).limit(100)
    ).all()
    return [_conversation_out(c, n) for c, n in rows]


def get_conversation(db: Session, user: User, case: Case, conversation_id: str) -> dict:
    c = _conversation(db, user, conversation_id, case.id)
    messages = db.scalars(select(AssistantMessage).where(AssistantMessage.conversation_id == c.id)
                          .order_by(AssistantMessage.created_at, AssistantMessage.role.desc()))
    return _conversation_out(c) | {"items": [_message_out(m) for m in messages]}


def delete_conversation(db: Session, user: User, case: Case, conversation_id: str) -> None:
    """Removes the chat from the list. The questions and answers stay in the case's audit log."""
    c = _conversation(db, user, conversation_id, case.id)
    audit.record(db, action="assistant.conversation_deleted", summary=f"Deleted the Ask KATHAN chat “{c.title}”", user=user,
                 case_id=case.id, entity_type="case", entity_id=case.id, details={"conversation_id": c.id, "title": c.title})
    db.delete(c)
    db.commit()


def ask(db: Session, user: User, case: Case, question: str, conversation_id: str | None = None) -> dict:
    from app.db.base import utcnow

    question = (question or "").strip()
    if not question:
        raise ValidationFailed("Type a question.")
    if len(question) > MAX_QUESTION:
        raise ValidationFailed(f"Keep the question under {MAX_QUESTION} characters.")
    convo = _conversation(db, user, conversation_id, case.id) if conversation_id else None
    history: list[dict] = []
    if convo:
        earlier = list(db.scalars(select(AssistantMessage).where(AssistantMessage.conversation_id == convo.id)
                                  .order_by(AssistantMessage.created_at.desc(), AssistantMessage.role).limit(MAX_HISTORY)))
        # Source numbers start again at S1 for every answer, so old ones are taken out: the AI must not cite them again.
        history = [{"role": m.role, "content": re.sub(r"\s*\[S\d+(?:\s*,\s*S\d+)*\]", "", m.content)[:4000]} for m in reversed(earlier)]
    s = get_settings()
    ctx = Context(db=db, user=user, case=case)
    use_llm = s.assistant_use_llm and s.llm_configured and s.llm_provider == "openai"
    warnings = []
    if use_llm:
        answer, method = _ask_llm(ctx, question, history), f"llm:openai ({s.openai_model})"
    else:
        if s.assistant_use_llm and s.llm_configured:
            warnings.append("Ask KATHAN supports OpenAI only for now; the built-in rules answered.")
        answer, method = _ask_rules(ctx, question), "rules"
    cited = set(re.findall(r"\[(S\d+)\]", answer)) | set(re.findall(r"\b(S\d+)\b", " ".join(re.findall(r"\[([S\d,\s]+)\]", answer))))
    sources = [src for src in ctx.sources if src["ref"] in cited]
    now = utcnow()
    if convo is None:
        convo = AssistantConversation(case_id=case.id, user_id=user.id, title=question[:117] + ("…" if len(question) > 117 else ""), updated_at=now)
        db.add(convo)
        db.flush()
    convo.updated_at = now
    db.add(AssistantMessage(conversation_id=convo.id, role="user", content=question, created_at=now))
    reply = AssistantMessage(conversation_id=convo.id, role="assistant", content=answer, sources=sources, method=method,
                             lookups=ctx.tools_used, warnings=warnings, sent_to_ai=method != "rules", created_at=now)
    db.add(reply)
    audit.record(
        db, action="assistant.asked", summary=f"Asked KATHAN: {question[:200]}", user=user, case_id=case.id,
        entity_type="case", entity_id=case.id,
        details={"question": question, "answer": answer[:4000], "method": method, "lookups": ctx.tools_used, "conversation_id": convo.id,
                 "sources": [{k: v for k, v in src.items() if k in ("ref", "kind", "label")} for src in sources]},
    )
    db.commit()
    return {"answer": answer, "sources": sources, "method": method, "lookups": ctx.tools_used, "warnings": warnings,
            "sent_to_ai": method != "rules", "conversation_id": convo.id, "message_id": reply.id}
