"""Search across cases: the same person, phone number, device ID or other identifier in several cases.

Only cases the investigator is a member of are read; others are never queried, counted or named.
Matching is deterministic. A match is a lead for an investigator to check, never a conclusion:
two people with the same name are not assumed to be the same person, and no score is combined
from different kinds of evidence.

Investigator decisions (confirmed / rejected / needs review) are kept in the append-only audit log,
which records who decided what and when, and cannot be changed afterwards.
"""

import hashlib
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError, ValidationFailed
from app.correlation.rules import person_devices, person_phones, phone_key
from app.models import AuditLog, Case, CaseMember, EvidenceItem, EvidenceRecord, Person, Statement, User
from app.schemas.cross_case import (
    ActivityEntry,
    CaseMatch,
    CrossCaseEntity,
    Occurrence,
    PairLink,
    PersonRef,
    PhotoChoice,
    SearchResult,
    Verification,
    VerifyRequest,
)
from app.schemas.cases import role_label
from app.services import access, audit
from app.services.evidence import CATEGORY_LABELS

ENTITY_TYPE = "cross_case_match"
MAX_ENTITIES = 20
_PHONE_IN_TEXT = re.compile(r"\+?\d[\d\s().-]{5,}\d")
FACE_NOTE = (
    "KATHAN does not compare faces. A face search finds the same photograph file (identical SHA-256) in other cases. "
    "Facial similarity would need a face-recognition model on the server; none is installed, and photographs are "
    "never sent to an outside service."
)


# ---- normalising ------------------------------------------------------------


def normalize_name(text: str) -> str:
    """'  ROHAN  verma ' and 'Rohan Vermá' both become 'rohan verma'."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.casefold()).split())


def normalize_device(text: str) -> str:
    return text.strip().lower()


def normalize_other(text: str) -> str:
    """Emails and registration numbers: case, spaces and hyphens do not matter ('MH 12-AB 1234' = 'mh12ab1234')."""
    return re.sub(r"[\s-]+", "", text).lower()


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _name_matches(query_tokens: list[str], name: str) -> bool:
    """Every word typed starts a word of the name: 'roh ver' finds 'Rohan Verma'."""
    words = name.split()
    return all(any(w.startswith(t) for w in words) for t in query_tokens)


def _phrase(text: str, flexible: bool = False) -> re.Pattern[str]:
    """A whole-word pattern. Flexible: spaces and hyphens may appear between characters."""
    if flexible:
        body = r"[\s-]*".join(re.escape(ch) for ch in text if not ch.isspace() and ch != "-")
    else:
        body = r"\s+".join(re.escape(w) for w in text.split())
    return re.compile(rf"(?<![\w@.]){body}(?![\w@])", re.IGNORECASE)


def _excerpt(text: str, start: int, end: int, room: int = 70) -> str:
    a, b = max(0, start - room), min(len(text), end + room)
    return ("…" if a else "") + " ".join(text[a:b].split()) + ("…" if b < len(text) else "")


# ---- what the investigator may read -------------------------------------------------


def _cases(db: Session, user: User) -> dict[str, Case]:
    return {c.id: c for c in db.scalars(select(Case).where(Case.id.in_(access.member_case_ids(user))))}


def _person_ref(p: Person) -> PersonRef:
    return PersonRef(
        id=p.id, name=p.name, role=p.role, aliases=list(p.aliases or []), phone_numbers=list(p.phone_numbers or []),
        device_ids=list(p.device_ids or []), photo_updated_at=p.photo_updated_at if p.photo_path else None,
    )


class _Collector:
    """Gathers what was found, case by case, for one entity."""

    def __init__(self, cases: dict[str, Case]) -> None:
        self.cases = cases
        self.people: dict[str, dict[str, Person]] = defaultdict(dict)
        self.occurrences: dict[str, list[Occurrence]] = defaultdict(list)
        self._seen: set[tuple[str, str, str]] = set()

    def person(self, p: Person, matched: str, why: str) -> None:
        self.people[p.case_id][p.id] = p
        self.add(p.case_id, Occurrence(
            source_type="person", source_id=p.id, label=f"{p.name} · {role_label(p.role)}",
            detail=why, matched_value=matched, path=f"/cases/{p.case_id}/overview",
        ))

    def add(self, case_id: str, occ: Occurrence) -> None:
        mark = (occ.source_type, occ.source_id, occ.matched_value)
        if mark not in self._seen:
            self._seen.add(mark)
            self.occurrences[case_id].append(occ)

    def case_ids(self) -> list[str]:
        ids = set(self.people) | set(self.occurrences)
        return sorted(ids, key=lambda i: (self.cases[i].incident_date is None, self.cases[i].incident_date, self.cases[i].case_number))


def _statement_hits(db: Session, case_ids: Iterable[str], patterns: dict[str, re.Pattern[str]], col: _Collector, what: str) -> None:
    """Statements whose text contains one of the patterns. `patterns`: shown value -> pattern."""
    for st in db.scalars(select(Statement).where(Statement.case_id.in_(list(case_ids)))):
        for shown, pattern in patterns.items():
            m = pattern.search(st.text or "")
            if m:
                col.add(st.case_id, Occurrence(
                    source_type="statement", source_id=st.id, label=st.title, detail=f"{what} {shown} is mentioned",
                    matched_value=shown, excerpt=_excerpt(st.text, m.start(), m.end()), path=f"/cases/{st.case_id}/statements",
                ))


def _phone_in_statements(db: Session, case_ids: Iterable[str], keys: dict[str, str], col: _Collector) -> None:
    """keys: normalised phone key -> number as recorded."""
    for st in db.scalars(select(Statement).where(Statement.case_id.in_(list(case_ids)))):
        for m in _PHONE_IN_TEXT.finditer(st.text or ""):
            k = phone_key(m.group())
            if k in keys:
                col.add(st.case_id, Occurrence(
                    source_type="statement", source_id=st.id, label=st.title, detail=f"Phone number {keys[k]} is mentioned",
                    matched_value=keys[k], excerpt=_excerpt(st.text, m.start(), m.end()), path=f"/cases/{st.case_id}/statements",
                ))


def _record_groups(db: Session, condition, what: str, shown: str, col: _Collector, case_ids: list[str]) -> None:  # noqa: ANN001
    """Current evidence rows matching `condition`, one entry per evidence file."""
    rows = db.execute(
        select(
            EvidenceItem.id, EvidenceItem.case_id, EvidenceItem.evidence_code, EvidenceItem.title, EvidenceItem.category,
            func.count(EvidenceRecord.id), func.min(EvidenceRecord.timestamp), func.max(EvidenceRecord.timestamp),
        )
        .join(EvidenceRecord, EvidenceRecord.evidence_item_id == EvidenceItem.id)
        .where(EvidenceItem.case_id.in_(case_ids), EvidenceItem.is_current, EvidenceItem.approval_status == "approved", condition)
        .group_by(EvidenceItem.id)
    )
    for item_id, case_id, code, title, category, n, first, last in rows:
        col.add(case_id, Occurrence(
            source_type="evidence", source_id=item_id, label=f"{code} · {title}",
            detail=f"{n} {CATEGORY_LABELS.get(category, 'record').split(' (')[0].lower()} {'row' if n == 1 else 'rows'} with {what} {shown}",
            matched_value=shown, rows=n, first_at=first, last_at=last, category=category, path=f"/cases/{case_id}/evidence",
        ))


def _digits(column):  # noqa: ANN001, ANN202
    return func.right(func.regexp_replace(func.coalesce(column, ""), r"\D", "", "g"), 10)


def _phone_records(db: Session, keys: dict[str, str], col: _Collector, case_ids: list[str]) -> None:
    for k, shown in keys.items():
        _record_groups(db, or_(_digits(EvidenceRecord.phone_from) == k, _digits(EvidenceRecord.phone_to) == k), "phone number", shown, col, case_ids)


def _device_records(db: Session, devices: dict[str, str], col: _Collector, case_ids: list[str]) -> None:
    for d, shown in devices.items():
        _record_groups(db, func.lower(func.trim(EvidenceRecord.device_id)) == d, "device ID", shown, col, case_ids)


# ---- turning findings into an entity ---------------------------------------------------


def _pairs(col: _Collector, kind: str) -> list[PairLink]:
    """Why each pair of cases is connected, judged person by person."""
    links: list[PairLink] = []
    ids = col.case_ids()
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if kind in ("phone", "device", "other"):
                links.append(PairLink(case_a=a, case_b=b, person_a=None, person_b=None, match_type="exact_identifier",
                                      reasons=[f"The same {'phone number' if kind == 'phone' else 'device ID' if kind == 'device' else 'identifier'} is recorded in both cases"]))
                continue
            people_a, people_b = list(col.people[a].values()), list(col.people[b].values())
            if kind == "face":
                links.append(PairLink(case_a=a, case_b=b, person_a=people_a[0].name if people_a else None, person_b=people_b[0].name if people_b else None,
                                      match_type="possible_identity", reasons=["The same photograph file (identical SHA-256) is stored in both cases"]))
                continue
            if not people_a or not people_b:  # only mentioned in a statement
                links.append(PairLink(case_a=a, case_b=b, person_a=people_a[0].name if people_a else None, person_b=people_b[0].name if people_b else None,
                                      match_type="name", reasons=["The name appears in both cases, but one case only mentions it in a statement"]))
                continue
            best: PairLink | None = None
            for pa in people_a:
                for pb in people_b:
                    phones, devices = person_phones(pa) & person_phones(pb), person_devices(pa) & person_devices(pb)
                    shown_phones = [n for n in pa.phone_numbers if phone_key(n) in phones]
                    shown_devices = [d for d in pa.device_ids if d.strip().lower() in devices]
                    reasons = [f"Same name: {pa.name} / {pb.name}"]
                    if shown_phones:
                        reasons.append(f"Same phone number: {', '.join(shown_phones)}")
                    if shown_devices:
                        reasons.append(f"Same device ID: {', '.join(shown_devices)}")
                    if phones or devices:
                        link = PairLink(case_a=a, case_b=b, person_a=pa.name, person_b=pb.name, match_type="possible_identity", reasons=reasons)
                    else:
                        if person_phones(pa) and person_phones(pb):
                            reasons.append("Different phone numbers are recorded, so this may be a different person")
                        elif person_devices(pa) and person_devices(pb):
                            reasons.append("Different device IDs are recorded, so this may be a different person")
                        else:
                            reasons.append("No phone number or device ID to compare")
                        link = PairLink(case_a=a, case_b=b, person_a=pa.name, person_b=pb.name, match_type="name", reasons=reasons)
                    if best is None or (link.match_type == "possible_identity" and best.match_type == "name"):
                        best = link
            assert best
            links.append(best)
    return links


def _names(cases: dict[str, Case], ids: list[str]) -> str:
    """'A, B and C', with Case IDs when titles repeat."""
    titles = [cases[i].title for i in ids]
    shown = [f"{cases[i].title} ({cases[i].case_number})" if titles.count(cases[i].title) > 1 else cases[i].title for i in ids]
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _insight(kind: str, label: str, cases: dict[str, Case], ids: list[str], links: list[PairLink], col: _Collector) -> str:
    """Written from the matches themselves, never from a template example."""
    if len(ids) == 1:
        return f"{label} was found in one of your cases only: {_names(cases, ids)}. There is nothing to compare across cases yet."
    where = _names(cases, ids)
    if kind == "person":
        text = f"{label} appears in {len(ids)} of your cases: {where}."
        roles = {i: " and ".join(sorted({role_label(p.role) for p in col.people[i].values()})) for i in ids if col.people[i]}
        if roles and len(set(roles.values())) == 1 and len(roles) == len(ids):
            text += f" Recorded as {next(iter(roles.values()))} in {'both' if len(ids) == 2 else f'all {len(ids)}'} cases."
        elif roles:
            text += " Recorded as " + "; ".join(f"{r} in {_names(cases, [i])}" for i, r in roles.items()) + "."
        strong = [l for l in links if l.match_type == "possible_identity"]
        weak = [l for l in links if l.match_type == "name"]
        if strong:
            shared = sorted({r.split(": ", 1)[1] for l in strong for r in l.reasons if r.startswith(("Same phone", "Same device"))})
            linked = sorted({c for l in strong for c in (l.case_a, l.case_b)}, key=ids.index)
            scope = ("both cases" if len(ids) == 2 else f"all {len(ids)} cases") if len(linked) == len(ids) else _names(cases, linked)
            text += f" The same {'phone number and device ID' if any(r.startswith('Same phone') for l in strong for r in l.reasons) and any(r.startswith('Same device') for l in strong for r in l.reasons) else 'identifier'} ({', '.join(shared)}) {'are' if len(shared) > 1 else 'is'} recorded in {scope}."
        if weak:
            only = sorted({c for l in weak for c in (l.case_a, l.case_b)} - {c for l in strong for c in (l.case_a, l.case_b)}, key=ids.index)
            if only:
                text += f" In {_names(cases, only)} only the name matches, so it may be a different person."
    else:
        what = {"phone": "Phone number", "device": "Device ID", "other": "Identifier", "face": "The same photograph"}[kind]
        holders = sorted({p.name for people in col.people.values() for p in people.values()})
        text = f"{what} {label if kind != 'face' else ''}".strip() + f" appears in {len(ids)} of your cases: {where}."
        if holders:
            text += f" It is recorded for {', '.join(holders)}."
    files = sum(1 for occ in col.occurrences.values() for o in occ if o.source_type == "evidence")
    if files:
        text += f" {files} evidence {'file contains' if files == 1 else 'files contain'} it."
    return text + " This is a lead to check, not a finding."


def _verifications(db: Session, key: str, allowed: set[str]) -> list[Verification]:
    out = []
    for e in db.scalars(select(AuditLog).where(AuditLog.entity_type == ENTITY_TYPE, AuditLog.entity_id == _key_hash(key)).order_by(AuditLog.created_at.desc())):
        if e.details.get("key") != key or not set(e.details.get("case_ids", [])) <= allowed:
            continue  # decided about a case this investigator cannot see: not shown
        out.append(Verification(status=e.details["status"], note=e.details.get("note", ""), actor_name=e.actor_name,
                                created_at=e.created_at, case_numbers=e.details.get("case_numbers", [])))
    return out


def _entity(db: Session, kind: str, key: str, label: str, value: str, col: _Collector, allowed: set[str], warnings: list[str] | None = None) -> CrossCaseEntity:
    cases = col.cases
    ids = col.case_ids()
    links = _pairs(col, kind)
    people = [p for i in ids for p in col.people[i].values()]
    photo = next((p for p in people if p.photo_path), None)
    history = _verifications(db, key, allowed)
    classes = sorted({l.match_type for l in links}, key=["exact_identifier", "possible_identity", "name"].index)
    if history:
        classes.insert(0, {"confirmed": "human_verified", "rejected": "rejected", "needs_review": "needs_review"}[history[0].status])
    phones = list(dict.fromkeys(n for p in people for n in p.phone_numbers))
    devices = list(dict.fromkeys(d for p in people for d in p.device_ids))
    occurrences = [o for i in ids for o in col.occurrences[i]]
    leads = dict(db.execute(select(CaseMember.case_id, User.full_name).join(User, User.id == CaseMember.user_id).where(CaseMember.case_id.in_(ids), CaseMember.role == "owner")).all())
    return CrossCaseEntity(
        key=key, kind=kind, label=label, value=value,
        photo_person_id=photo.id if photo else None, photo_updated_at=photo.photo_updated_at if photo else None,
        roles=list(dict.fromkeys(role_label(p.role) for p in people)),
        phone_numbers=phones, device_ids=devices, case_count=len(ids),
        statement_count=len({o.source_id for o in occurrences if o.source_type == "statement"}),
        evidence_count=len({o.source_id for o in occurrences if o.source_type == "evidence"}),
        classifications=classes, insight=_insight(kind, label, cases, ids, links, col), links=links,
        cases=[
            CaseMatch(
                case_id=i, case_number=cases[i].case_number, title=cases[i].title, category=cases[i].category, status=cases[i].status,
                incident_date=cases[i].incident_date, timezone=cases[i].timezone, lead=leads.get(i), people=[_person_ref(p) for p in col.people[i].values()],
                occurrences=sorted(col.occurrences[i], key=lambda o: ["person", "statement", "evidence"].index(o.source_type)),
            )
            for i in ids
        ],
        verification=history[0] if history else None, history=history, warnings=warnings or [],
    )


# ---- the searches ---------------------------------------------------------------------------


def _people(db: Session, case_ids: list[str]) -> list[Person]:
    return list(db.scalars(select(Person).where(Person.case_id.in_(case_ids)).order_by(Person.name)))


def _add_person_evidence(db: Session, col: _Collector) -> None:
    """For a person found by name: evidence rows with their own phone numbers and device IDs, in the same case."""
    for case_id, people in col.people.items():
        phones = {k: n for p in people.values() for n in p.phone_numbers if (k := phone_key(n))}
        devices = {d.strip().lower(): d for p in people.values() for d in p.device_ids if d.strip()}
        _phone_records(db, phones, col, [case_id])
        _device_records(db, devices, col, [case_id])


def _identity_clusters(people: list[Person]) -> list[list[Person]]:
    """People with the same name, grouped by shared phone numbers or device IDs. A name alone never joins two people."""
    parent = {p.id: p.id for p in people}

    def root(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(people):
        for b in people[i + 1:]:
            if person_phones(a) & person_phones(b) or person_devices(a) & person_devices(b):
                parent[root(a.id)] = root(b.id)
    groups: dict[str, list[Person]] = defaultdict(list)
    for p in people:
        groups[root(p.id)].append(p)
    return sorted(groups.values(), key=lambda g: (-len({p.case_id for p in g}), min(p.id for p in g)))


def _search_person(db: Session, cases: dict[str, Case], q: str, allowed: set[str]) -> tuple[str, list[CrossCaseEntity]]:
    norm = normalize_name(q)
    tokens = norm.split()
    if len(norm) < 2:
        raise ValidationFailed("Enter at least two letters of a name.")
    ids = list(cases)
    groups: dict[str, list[tuple[Person, str]]] = defaultdict(list)  # normalised name -> people and what matched
    for p in _people(db, ids):
        primary = normalize_name(p.name)
        if _name_matches(tokens, primary):
            groups[primary].append((p, "name"))
        elif any(_name_matches(tokens, normalize_name(a)) for a in p.aliases or []):
            groups[primary].append((p, "alias"))
    if not groups and len(tokens) >= 2:
        groups[norm] = []  # a full name that is not a case person may still be mentioned in statements
    entities = []
    for name, found in groups.items():
        people = [p for p, _ in found]
        how = {p.id: h for p, h in found}
        label_default = people[0].name if people else " ".join(w.capitalize() for w in q.split())
        spoken = {p.name.strip() for p in people} | {a.strip() for p in people for a in p.aliases or [] if len(a.strip()) > 3} or {label_default}
        mentions = _Collector(cases)
        _statement_hits(db, ids, {s: _phrase(s) for s in spoken}, mentions, "The name")
        mention_only = [c for c in mentions.occurrences if c not in {p.case_id for p in people}]
        clusters = _identity_clusters(people) or [[]]
        for cluster in clusters:
            col = _Collector(cases)
            for p in cluster:
                col.person(p, p.name, "Recorded in the case's people" + (" (matched an alias)" if how[p.id] == "alias" else ""))
                for st in db.scalars(select(Statement).where(Statement.person_id == p.id)):
                    col.add(st.case_id, Occurrence(source_type="statement", source_id=st.id, label=st.title, detail=f"Statement given by {p.name}",
                                                   matched_value=p.name, path=f"/cases/{st.case_id}/statements"))
            for case_id in {p.case_id for p in cluster} | set(mention_only):
                for occ in mentions.occurrences.get(case_id, []):
                    col.add(case_id, occ)
            _add_person_evidence(db, col)
            others = [c for c in clusters if c is not cluster]
            warnings = [
                f"Another person named {o[0].name} is recorded in {_names(cases, sorted({p.case_id for p in o}))} with no shared phone number or device ID. "
                "They are listed separately and may be a different person." for o in others
            ]
            if col.case_ids():
                suffix = f":{min(p.id for p in cluster)}" if len(clusters) > 1 else ""
                entities.append(_entity(db, "person", f"person:{name}{suffix}", cluster[0].name if cluster else label_default, name, col, allowed, warnings))
    entities.sort(key=lambda e: -e.case_count)
    return norm, entities[:MAX_ENTITIES]


def _search_phone(db: Session, cases: dict[str, Case], q: str, allowed: set[str]) -> tuple[str, list[CrossCaseEntity]]:
    k = phone_key(q)
    if not k:
        raise ValidationFailed("Enter a phone number with at least 7 digits.")
    ids = list(cases)
    col = _Collector(cases)
    for p in _people(db, ids):
        for n in p.phone_numbers or []:
            if phone_key(n) == k:
                col.person(p, n, f"Phone number {n} is recorded for this person")
    # Shown as recorded in a case, not as typed.
    shown = next((n for ps in col.people.values() for p in ps.values() for n in p.phone_numbers if phone_key(n) == k), q.strip())
    _phone_records(db, {k: shown}, col, ids)
    _phone_in_statements(db, ids, {k: shown}, col)
    return k, [_entity(db, "phone", f"phone:{k}", shown, k, col, allowed)] if col.case_ids() else []


def _search_device(db: Session, cases: dict[str, Case], q: str, allowed: set[str]) -> tuple[str, list[CrossCaseEntity]]:
    d = normalize_device(q)
    if len(d) < 3:
        raise ValidationFailed("Enter a device ID of at least 3 characters.")
    ids = list(cases)
    col = _Collector(cases)
    for p in _people(db, ids):
        for dev in p.device_ids or []:
            if normalize_device(dev) == d:
                col.person(p, dev, f"Device ID {dev} is recorded for this person")
    shown = next((x for ps in col.people.values() for p in ps.values() for x in p.device_ids if normalize_device(x) == d), q.strip())
    _device_records(db, {d: shown}, col, ids)
    _statement_hits(db, ids, {shown: _phrase(shown)}, col, "Device ID")
    return d, [_entity(db, "device", f"device:{d}", shown, d, col, allowed)] if col.case_ids() else []


def _raw_values(raw: Any) -> Iterable[str]:
    if isinstance(raw, dict):
        for v in raw.values():
            yield from _raw_values(v)
    elif isinstance(raw, list):
        for v in raw:
            yield from _raw_values(v)
    elif raw is not None and not isinstance(raw, bool):
        yield str(raw)


def _search_other(db: Session, cases: dict[str, Case], q: str, allowed: set[str]) -> tuple[str, list[CrossCaseEntity]]:
    """Any exact value: an email address, a vehicle registration, an IMEI or a transaction ID, wherever it is recorded."""
    n = normalize_other(q)
    if len(n) < 4:
        raise ValidationFailed("Enter at least 4 characters.")
    ids = list(cases)
    shown = q.strip()
    col = _Collector(cases)
    for p in _people(db, ids):
        if any(normalize_other(v) == n for v in [*(p.aliases or []), *(p.device_ids or [])]) or re.search(_phrase(shown, flexible=True), p.notes or ""):
            col.person(p, shown, "Recorded in this person's details")
    hits: dict[tuple[str, str], list[EvidenceRecord]] = defaultdict(list)
    rows = db.execute(
        select(EvidenceRecord, EvidenceItem.evidence_code, EvidenceItem.title, EvidenceItem.category)
        .join(EvidenceItem, EvidenceItem.id == EvidenceRecord.evidence_item_id)
        .where(EvidenceItem.case_id.in_(ids), EvidenceItem.is_current, EvidenceItem.approval_status == "approved")
        .execution_options(yield_per=500)
    )
    labels, categories = {}, {}
    for r, code, title, category in rows:
        if any(normalize_other(v) == n for v in _raw_values(r.raw)):
            hits[(r.case_id, r.evidence_item_id)].append(r)
            labels[r.evidence_item_id] = f"{code} · {title}"
            categories[r.evidence_item_id] = category
    for (case_id, item_id), recs in hits.items():
        times = [r.timestamp for r in recs if r.timestamp]
        col.add(case_id, Occurrence(
            source_type="evidence", source_id=item_id, label=labels[item_id], detail=f"{len(recs)} {'row' if len(recs) == 1 else 'rows'} contain {shown}",
            matched_value=shown, rows=len(recs), first_at=min(times) if times else None, last_at=max(times) if times else None, category=categories[item_id], path=f"/cases/{case_id}/evidence",
        ))
    _statement_hits(db, ids, {shown: _phrase(shown, flexible=True)}, col, "The value")
    return n, [_entity(db, "other", f"other:{n}", shown, n, col, allowed)] if col.case_ids() else []


def _search_face(db: Session, cases: dict[str, Case], q: str, allowed: set[str]) -> tuple[str, list[CrossCaseEntity]]:
    """The same photograph file in other cases. This is not face recognition: see FACE_NOTE."""
    ref = db.get(Person, q.strip())
    if ref is None or ref.case_id not in cases or not ref.photo_sha256 or not ref.photo_path:
        raise NotFoundError("Choose a person with a photograph from one of your cases.")
    col = _Collector(cases)
    for p in db.scalars(select(Person).where(Person.case_id.in_(list(cases)), Person.photo_sha256 == ref.photo_sha256)):
        col.person(p, "photograph", "The same photograph file is stored for this person" if p.id != ref.id else "Reference photograph")
    return ref.photo_sha256, [_entity(db, "face", f"face:{ref.photo_sha256}", ref.name, ref.photo_sha256, col, allowed)]


SEARCHES = {"person": _search_person, "phone": _search_phone, "device": _search_device, "other": _search_other, "face": _search_face}


def search(db: Session, user: User, kind: str, q: str, *, record: bool = True) -> SearchResult:
    if kind not in SEARCHES:
        raise ValidationFailed("Unknown search type.")
    q = q.strip()[:200]
    if not q:
        raise ValidationFailed("Enter something to search for.")
    cases = _cases(db, user)
    normalized, entities = SEARCHES[kind](db, cases, q, set(cases))
    if record:
        shown = "a photograph" if kind == "face" else f"'{q}'"
        audit.record(
            db, action="cross_case.searched", user=user, entity_type=ENTITY_TYPE,
            summary=f"Searched across cases by {kind.replace('other', 'identifier')} for {shown}: {len(entities)} {'result' if len(entities) == 1 else 'results'}",
            details={"kind": kind, "query": q if kind != "face" else None, "results": len(entities)},
        )
        db.commit()
    return SearchResult(kind=kind, query=q, normalized=normalized, entities=entities, notes=[FACE_NOTE] if kind == "face" else [])


def find_entity(db: Session, user: User, kind: str, q: str, key: str) -> CrossCaseEntity:
    """Search again and pick one result. The entity is rebuilt from current data, with current access."""
    entity = next((e for e in search(db, user, kind, q, record=False).entities if e.key == key), None)
    if entity is None:
        raise NotFoundError("This match is not among your cases.")
    return entity


def verify(db: Session, user: User, data: VerifyRequest) -> CrossCaseEntity:
    """Record an investigator's decision about a match. Kept in the append-only audit log."""
    entity = find_entity(db, user, data.kind, data.query, data.key)
    if entity.case_count < 2:
        raise ValidationFailed("A match needs at least two cases.")
    for c in entity.cases:
        role = access.role_in(db, c.case_id, user)
        if role is None or access.ROLES.index(role) < access.ROLES.index("analyst"):
            raise ForbiddenError(f"Deciding about a match needs the Analyst role or higher in every case it involves. Your role in {c.case_number} is {(role or 'none').capitalize()}.")
    word = {"confirmed": "Confirmed", "rejected": "Rejected", "needs_review": "Marked for review"}[data.status]
    audit.record(
        db, action=f"cross_case.{data.status}", user=user, entity_type=ENTITY_TYPE, entity_id=_key_hash(entity.key),
        summary=f"{word} the cross-case match '{entity.label}' ({len(entity.cases)} cases)",
        details={"key": entity.key, "label": entity.label, "status": data.status, "note": data.note.strip(),
                 "case_ids": [c.case_id for c in entity.cases], "case_numbers": [c.case_number for c in entity.cases]},
    )
    db.commit()
    return find_entity(db, user, data.kind, data.query, data.key)


def activity(db: Session, user: User, kind: str, q: str, key: str) -> list[ActivityEntry]:
    """When the matching people, statements and files were added, and the decisions about the match."""
    entity = find_entity(db, user, kind, q, key)
    case_ids = [c.case_id for c in entity.cases]
    sources = {o.source_id for c in entity.cases for o in c.occurrences} | {p.id for c in entity.cases for p in c.people}
    numbers = {c.case_id: c.case_number for c in entity.cases}
    rows = db.scalars(
        select(AuditLog)
        .where(or_(
            AuditLog.case_id.in_(case_ids) & (AuditLog.entity_id.in_(sources) | AuditLog.action.in_(("case.created", "case.status_changed"))),
            (AuditLog.entity_type == ENTITY_TYPE) & (AuditLog.entity_id == _key_hash(key)),
        ))
        .order_by(AuditLog.created_at.desc())
        .limit(100)
    )
    out = []
    for e in rows:
        if e.entity_type == ENTITY_TYPE and not set(e.details.get("case_ids", [])) <= set(numbers):
            continue
        if e.action == "cross_case.searched":
            continue
        out.append(ActivityEntry(id=e.id, case_id=e.case_id, case_number=numbers.get(e.case_id or ""), action=e.action,
                                 summary=e.summary, actor_name=e.actor_name, created_at=e.created_at))
    return out


def photo_choices(db: Session, user: User) -> list[PhotoChoice]:
    cases = _cases(db, user)
    people = db.scalars(select(Person).where(Person.case_id.in_(list(cases)), Person.photo_path.is_not(None)).order_by(Person.name))
    return [
        PhotoChoice(person_id=p.id, name=p.name, role=role_label(p.role), case_id=p.case_id, case_number=cases[p.case_id].case_number,
                    case_title=cases[p.case_id].title, photo_updated_at=p.photo_updated_at)
        for p in people
    ]


__all__ = ["search", "verify", "activity", "photo_choices", "find_entity", "normalize_name", "normalize_other"]
