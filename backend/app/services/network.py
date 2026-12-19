"""Evidence relationship network.

Nodes: people, statements, claims, evidence records (only those used by findings),
devices, phone numbers and reference locations.

Every edge states its basis:
  recorded                — directly present in an imported source record
  investigator_confirmed  — entered or confirmed by an investigator
  system_derived          — produced by the deterministic correlation engine / rule-based parsing
  ai_suggested            — produced by an AI model and not yet confirmed by an investigator
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.correlation.engine import latest_run
from app.correlation.rules import distance_to, phone_key
from app.core.timeutil import fmt_local
from app.models import Case, Claim, EvidenceItem, EvidenceRecord, Finding, Location, Person, Statement
from app.schemas.cases import role_label
from app.schemas.misc import NetworkEdge, NetworkNode, NetworkOut
from app.services.describe import describe_record


def build_network(db: Session, case: Case) -> NetworkOut:
    nodes: dict[str, NetworkNode] = {}
    edges: dict[str, NetworkEdge] = {}

    def node(nid: str, type_: str, label: str, sub: str | None = None, **data) -> str:  # noqa: ANN003
        nodes.setdefault(nid, NetworkNode(id=nid, type=type_, label=label, sublabel=sub, data=data))
        return nid

    def edge(src: str, dst: str, label: str, basis: str, detail: str, status: str | None = None, **data) -> None:  # noqa: ANN003
        eid = f"{src}->{dst}:{label}"
        edges.setdefault(eid, NetworkEdge(id=eid, source=src, target=dst, label=label, basis=basis, basis_detail=detail, status=status, data=data))

    persons = list(db.scalars(select(Person).where(Person.case_id == case.id)))
    phone_owner: dict[str, str] = {}
    device_owner: dict[str, str] = {}
    for p in persons:
        pid = node(
            f"person:{p.id}", "person", p.name, role_label(p.role), person_id=p.id, role=role_label(p.role),
            photo_version=p.photo_updated_at.isoformat() if p.photo_updated_at else "",
            notes=p.notes,
        )
        for d in p.device_ids:
            did = node(f"device:{d.lower()}", "device", d, "Device")
            device_owner[d.lower()] = did
            edge(pid, did, "associated device", "investigator_confirmed", "Device–person association entered by the investigator.")
        for ph in p.phone_numbers:
            key = phone_key(ph)
            if key:
                nid = node(f"phone:{key}", "phone", ph, "Phone number")
                phone_owner[key] = nid
                edge(pid, nid, "registered number", "investigator_confirmed", "Number–person association entered by the investigator.")

    locations = list(db.scalars(select(Location).where(Location.case_id == case.id)))
    for loc in locations:
        lid = node(f"location:{loc.id}", "location", loc.name, loc.kind.capitalize(), location_id=loc.id)
        if loc.associated_person_id:
            edge(f"person:{loc.associated_person_id}", lid, "residence" if loc.kind == "residence" else "associated place",
                 "investigator_confirmed", "Reference location entered by the investigator.")

    statements = list(db.scalars(select(Statement).where(Statement.case_id == case.id)))
    for st in statements:
        sid = node(f"statement:{st.id}", "statement", st.title, st.source_type.upper(), statement_id=st.id,
                   source_type=st.source_type, filename=st.original_filename or "")
        if st.person_id:
            edge(f"person:{st.person_id}", sid, "made", "investigator_confirmed", "Statement attributed to this person by the investigator.")

    claims = {
        c.id: c
        for c in db.scalars(select(Claim).where(Claim.case_id == case.id, Claim.review_status != "rejected"))
    }
    for c in claims.values():
        cid = node(f"claim:{c.id}", "claim", c.claim_code, c.normalized_claim, claim_id=c.id, event_type=c.event_type,
                   method=c.extraction_method, review_status=c.review_status, original_sentence=c.original_sentence,
                   statement_id=c.statement_id)
        confirmed = c.review_status in {"accepted", "edited"}
        basis = "investigator_confirmed" if confirmed else ("ai_suggested" if c.extraction_method.startswith("llm") else "system_derived")
        detail = {
            "investigator_confirmed": "Claim reviewed and accepted/edited by the investigator.",
            "ai_suggested": "Claim extracted by an AI model; not yet confirmed by the investigator.",
            "system_derived": "Claim extracted by the rule-based demonstration fallback; not yet confirmed.",
        }[basis]
        edge(f"statement:{c.statement_id}", cid, "contains", basis, detail)
        if c.counterpart_person_id:
            edge(cid, f"person:{c.counterpart_person_id}", "mentions", basis, "Person named in the claim (" + detail.lower() + ")")
        if c.location_id:
            edge(cid, f"location:{c.location_id}", "refers to place", basis, "Place referred to in the claim.")

    run = latest_run(db, case.id)
    if run:
        items = {i.id: i for i in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id))}
        for f in db.scalars(select(Finding).where(Finding.run_id == run.id)):
            if f.claim_id not in claims:
                continue
            # A finding can exist without any record (for example "insufficient evidence"), so the claim carries it too.
            nodes[f"claim:{f.claim_id}"].data.update(
                finding_id=f.id, finding_code=f.finding_code, finding_status=f.status,
                finding_review_status=f.review_status, finding_explanation=f.explanation,
                finding_uncertainty=f.uncertainty, finding_limitations="\n".join(f.limitations),
            )
            for link in f.evidence_links:
                r = db.get(EvidenceRecord, link.evidence_record_id)
                if r is None:
                    continue
                item = items[r.evidence_item_id]
                rid = node(
                    f"record:{r.id}", "evidence", f"{item.label} row {r.row_index}", describe_record(r),
                    record_id=r.id, evidence_item_id=item.id, category=item.category, filename=item.original_filename,
                    timestamp=fmt_local(r.timestamp, case.timezone),
                )
                accepted = f.review_status == "accepted"
                label = {"primary": "correlated with", "supporting": "supported by", "context": "context"}[link.role]
                edge(
                    f"claim:{f.claim_id}", rid, label,
                    "investigator_confirmed" if accepted else "system_derived",
                    f"{f.finding_code} ({f.status.replace('_', ' ')}) — "
                    + ("accepted for further investigation by the investigator." if accepted else f"deterministic rule {f.rule_id}. {link.note}"),
                    status=f.status if link.role != "context" else "context",
                    finding_id=f.id, finding_code=f.finding_code, review_status=f.review_status,
                )
                # record -> device / phone / place (directly recorded or distance-derived)
                if r.device_id:
                    did = device_owner.get(r.device_id.lower()) or node(f"device:{r.device_id.lower()}", "device", r.device_id, "Device")
                    edge(rid, did, "recorded device", "recorded", f"Device ID present in {item.label}, row {r.row_index}.")
                for num, lbl in ((r.phone_from, "from number"), (r.phone_to, "to number")):
                    key = phone_key(num)
                    if key:
                        nid = phone_owner.get(key) or node(f"phone:{key}", "phone", num or key, "Phone number")
                        edge(rid, nid, lbl, "recorded", f"Number present in {item.label}, row {r.row_index}.")
                for loc in locations:
                    d = distance_to(r, loc)
                    if d is not None and d <= loc.radius_m + (r.accuracy_m or 0) + 50:
                        edge(rid, f"location:{loc.id}", "near", "system_derived",
                             f"Computed distance {d:.0f} m from the reference point (radius {loc.radius_m:.0f} m).")

    # Drop isolated phone/device nodes that never connect to anything else.
    connected = {e.source for e in edges.values()} | {e.target for e in edges.values()}
    return NetworkOut(nodes=[n for n in nodes.values() if n.id in connected or n.type in {"person", "statement"}],
                      edges=list(edges.values()), analysed=run is not None)
