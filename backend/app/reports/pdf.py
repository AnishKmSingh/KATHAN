"""Build the case investigation-support report (PDF, ReportLab).

The report separates SOURCE RECORDS (imported data, quoted as-is) from
SYSTEM-GENERATED INTERPRETATIONS (extracted claims, correlation findings), and
states clearly that it is not a certified forensic report.
"""

import io
from collections import Counter
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Image as RLImage
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction import METHOD_LABELS
from app.core.timeutil import fmt_local
from app.models import (
    AuditLog,
    Case,
    Claim,
    EvidenceItem,
    Location,
    Person,
    Statement,
    User,
)
from app.schemas.cases import case_status_label, role_label
from app.services import access, analysis, photos
from app.services.network import build_network
from app.services.timeline import build_timeline

LOGO = Path(__file__).parent / "assets" / "kathan-mark.png"

TEAL = colors.HexColor("#087d73")
CHARCOAL = colors.HexColor("#202927")
MUTED = colors.HexColor("#5f6b76")
LINE = colors.HexColor("#dfe3e8")
SURFACE = colors.HexColor("#f4f6f7")
STATUS_COLORS = {
    "consistent": colors.HexColor("#15803d"),
    "potential_contradiction": colors.HexColor("#b45309"),
    "insufficient_evidence": colors.HexColor("#64748b"),
    "unverifiable": colors.HexColor("#675a9e"),
}
STATUS_LABELS = {
    "consistent": "Consistent",
    "potential_contradiction": "Potential contradiction",
    "insufficient_evidence": "Insufficient evidence",
    "unverifiable": "Unverifiable",
}
_REPLACE = {"→": "->", "≈": "approx. ", "≥": ">=", "≤": "<=", "✓": "", " ": " "}


def t(value: object) -> str:
    """Escape text for ReportLab paragraphs and replace glyphs missing from the base fonts."""
    s = "" if value is None else str(value)
    for a, b in _REPLACE.items():
        s = s.replace(a, b)
    return escape(s)


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontName="Helvetica", fontSize=9, leading=12.5, textColor=CHARCOAL)
    return {
        "body": body,
        "small": ParagraphStyle("small", parent=body, fontSize=7.8, leading=10, textColor=MUTED),
        "cell": ParagraphStyle("cell", parent=body, fontSize=8, leading=10.5),
        "cellb": ParagraphStyle("cellb", parent=body, fontSize=8, leading=10.5, fontName="Helvetica-Bold"),
        "h1": ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=20, leading=24, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=12.5, leading=16, textColor=TEAL, spaceBefore=12, spaceAfter=6),
        "h3": ParagraphStyle("h3", parent=body, fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=8, spaceAfter=3),
        "quote": ParagraphStyle("quote", parent=body, leftIndent=8, borderPadding=6, backColor=SURFACE, fontName="Helvetica-Oblique"),
        "tag": ParagraphStyle("tag", parent=body, fontSize=7.5, leading=9, textColor=MUTED, alignment=TA_LEFT),
    }


def _table(rows: list[list], widths: list[float], header: bool = True) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), SURFACE), ("LINEBELOW", (0, 0), (-1, 0), 0.8, TEAL)]
    table.setStyle(TableStyle(style))
    return table


class _NumberedCanvas(rl_canvas.Canvas):
    """Canvas that knows the total page count, for 'Page X of Y' footers."""

    def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        self._meta = kwargs.pop("meta")
        super().__init__(*args, **kwargs)
        self._saved: list[dict] = []

    def showPage(self) -> None:  # noqa: N802
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self._decorate(total)
            super().showPage()
        super().save()

    def _decorate(self, total: int) -> None:
        w, h = A4
        m = self._meta
        self.setFillColor(TEAL)
        self.rect(0, h - 4 * mm, w, 4 * mm, stroke=0, fill=1)
        self.setFont("Helvetica-Bold", 9)
        self.setFillColor(CHARCOAL)
        self.drawImage(str(LOGO), 18 * mm, h - 13.6 * mm, width=8.1 * mm, height=7.6 * mm)
        self.drawString(28 * mm, h - 12 * mm, "KATHAN")
        self.setFont("Helvetica", 7.5)
        self.setFillColor(MUTED)
        self.drawString(45 * mm, h - 12 * mm, "From Statement to Verifiable Evidence")
        self.drawRightString(w - 18 * mm, h - 12 * mm, f"{m['case_number']} · {m['report_code']}")
        self.setStrokeColor(LINE)
        self.line(18 * mm, h - 14.5 * mm, w - 18 * mm, h - 14.5 * mm)
        self.line(18 * mm, 15 * mm, w - 18 * mm, 15 * mm)
        self.drawString(18 * mm, 10 * mm, "Investigation-support report. Not a certified forensic report. Requires human review.")
        self.drawRightString(w - 18 * mm, 10 * mm, f"Page {self._pageNumber} of {total}")
        if m["synthetic"]:
            self.setFillColor(colors.HexColor("#675a9e"))
            self.setFont("Helvetica-Bold", 7.5)
            self.drawCentredString(w / 2, h - 19 * mm, "SYNTHETIC DEMONSTRATION DATA — NOT A REAL INVESTIGATION")


PORTRAIT_W, PORTRAIT_H = 15 * mm, 20 * mm  # small 3:4 portrait


def _people_table(persons: list[Person], s: dict[str, ParagraphStyle], W: float) -> Table:
    """People with their role; photographs beside the name when any were provided (none are invented)."""
    portraits = {p.id: photos.portrait(p, 300, 400) for p in persons if p.photo_path}
    portraits = {k: v for k, v in portraits.items() if v}
    if not portraits:
        rows = [[Paragraph(h, s["cellb"]) for h in ["Name", "Role", "Phone numbers", "Devices", "Notes"]]]
        for p in persons:
            rows.append([Paragraph(t(x), s["cell"]) for x in [p.name, role_label(p.role), ", ".join(p.phone_numbers) or "—", ", ".join(p.device_ids) or "—", p.notes or ""]])
        return _table(rows, [W * 0.15, W * 0.17, W * 0.2, W * 0.18, W * 0.3])

    rows = [[Paragraph(h, s["cellb"]) for h in ["Photo", "Name and role", "Phone numbers", "Devices", "Notes"]]]
    for p in persons:
        data = portraits.get(p.id)
        photo = RLImage(io.BytesIO(data), width=PORTRAIT_W, height=PORTRAIT_H) if data else ""
        who = Paragraph(f"<b>{t(p.name)}</b><br/><font color='#5f6b76'>{t(role_label(p.role))}</font>", s["cell"])
        rows.append([photo, who] + [Paragraph(t(x), s["cell"]) for x in [", ".join(p.phone_numbers) or "—", ", ".join(p.device_ids) or "—", p.notes or ""]])
    table = _table(rows, [PORTRAIT_W + 8, W * 0.22, W * 0.2, W * 0.16, W - PORTRAIT_W - 8 - W * 0.58])
    table.setStyle(TableStyle([("VALIGN", (0, 1), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 1), (-1, -1), 4), ("BOTTOMPADDING", (0, 1), (-1, -1), 4)]))
    return table


def build_report_pdf(db: Session, case: Case, report_code: str, user: User | None) -> bytes:
    s = _styles()
    tz = case.timezone
    now = datetime.now().astimezone()
    persons = list(db.scalars(select(Person).where(Person.case_id == case.id)))
    pmap = {p.id: p for p in persons}
    locations = list(db.scalars(select(Location).where(Location.case_id == case.id)))
    statements = list(db.scalars(select(Statement).where(Statement.case_id == case.id).order_by(Statement.created_at)))
    claims = list(db.scalars(select(Claim).where(Claim.case_id == case.id).order_by(Claim.claim_code)))
    items = list(db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case.id, EvidenceItem.is_current).order_by(EvidenceItem.evidence_code)))
    run, findings = analysis.case_findings(db, case)
    details = [analysis.finding_detail(db, f) for f in findings]
    W = A4[0] - 36 * mm
    story: list = []
    status_text = case_status_label(case.status)
    if case.status in ("solved", "archived") and case.solved_at:
        status_text += f" (closed {fmt_local(case.solved_at, tz, seconds=False)})"
    if case.is_urgent:
        status_text += " · Urgent"

    # ---- cover / 1. overview -------------------------------------------------
    story += [
        Spacer(1, 6 * mm),
        Paragraph("Investigation Support Report", s["small"]),
        Paragraph(t(case.title), s["h1"]),
        Paragraph(f"{t(case.case_number)} · {t(case.category)} · Status: {t(status_text)}", s["body"]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"Generated {t(fmt_local(now, tz))} by {t(user.full_name if user else 'KATHAN system')}. "
            f"Report ID {t(report_code)}.",
            s["small"],
        ),
        Spacer(1, 4 * mm),
    ]
    notice = (
        "<b>About this report.</b> KATHAN is an investigation-support tool. This report organises statements, "
        "extracted claims and imported digital records, and lists findings produced by a deterministic correlation "
        "engine. Findings are <b>leads for human review, not conclusions</b>. Nothing in this report establishes guilt, "
        "innocence or the truthfulness of any person. A record associated with a device or number does not establish "
        "who used it. This is not a certified forensic report; file hashes show whether stored copies changed, but do "
        "not by themselves establish authenticity or chain of custody."
    )
    story.append(Table([[Paragraph(notice, s["body"])]], colWidths=[W], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SURFACE), ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)])))
    story.append(Spacer(1, 4 * mm))
    legend = (
        "<b>Legend.</b> <font color='#0f766e'>[SOURCE RECORD]</font> = imported data quoted as recorded. "
        "<font color='#675a9e'>[SYSTEM INTERPRETATION]</font> = claim extraction (AI or rule-based) or correlation output."
    )
    story.append(Paragraph(legend, s["small"]))

    counts = Counter(f.status for f in findings)
    story.append(Paragraph("1. Case overview", s["h2"]))
    story.append(Paragraph(t(case.description or "No description recorded."), s["body"]))
    story.append(Spacer(1, 3 * mm))
    summary_rows = [
        ["Statements", str(len(statements)), "Evidence items", str(len(items))],
        ["Claims (not rejected)", str(sum(1 for c in claims if c.review_status != "rejected")),
         "Evidence records", str(sum(i.record_count for i in items))],
        ["Potential contradictions", str(counts.get("potential_contradiction", 0)),
         "Consistent", str(counts.get("consistent", 0))],
        ["Insufficient evidence", str(counts.get("insufficient_evidence", 0)),
         "Unverifiable", str(counts.get("unverifiable", 0))],
    ]
    story.append(_table([[Paragraph(t(c), s["cellb"] if i % 2 == 0 else s["cell"]) for i, c in enumerate(r)] for r in summary_rows],
                        [W * 0.3, W * 0.2, W * 0.3, W * 0.2], header=False))

    # ---- 2. metadata -----------------------------------------------------------
    story.append(Paragraph("2. Case metadata", s["h2"]))
    creator = db.get(User, case.created_by_id) if case.created_by_id else None
    meta = [
        ("Case ID", case.case_number), ("Title", case.title), ("Category", case.category),
        ("Status", status_text), ("Incident date", case.incident_date.isoformat() if case.incident_date else "—"),
        ("Location", case.location or "—"), ("Timezone used", tz), ("Created", fmt_local(case.created_at, tz)),
        ("Created by", creator.full_name if creator else "—"),
        ("Analysis run", f"{run.engine_version}, {fmt_local(run.created_at, tz)}" if run else "No analysis run yet"),
    ]
    story.append(_table([[Paragraph(t(k), s["cellb"]), Paragraph(t(v), s["cell"])] for k, v in meta], [W * 0.28, W * 0.72], header=False))

    # ---- 3. people & entities ----------------------------------------------------
    story.append(Paragraph("3. People and entities", s["h2"]))
    story.append(_people_table(persons, s, W))
    story.append(Paragraph("Phone/device associations are investigator-entered and do not prove use at any given time.", s["small"]))
    if locations:
        story.append(Paragraph("Reference locations", s["h3"]))
        rows = [[Paragraph(h, s["cellb"]) for h in ["Name", "Type", "Coordinates", "Radius", "Wi-Fi SSIDs"]]]
        for l in locations:
            coords = f"{l.latitude:.5f}, {l.longitude:.5f}" if l.latitude is not None else "—"
            rows.append([Paragraph(t(x), s["cell"]) for x in [l.name, l.kind, coords, f"{l.radius_m:.0f} m", ", ".join(l.wifi_ssids) or "—"]])
        story.append(_table(rows, [W * 0.28, W * 0.12, W * 0.25, W * 0.1, W * 0.25]))

    # ---- 4. statements ------------------------------------------------------------
    story.append(Paragraph("4. Statement inventory", s["h2"]))
    for st in statements:
        who = pmap[st.person_id].name if st.person_id and st.person_id in pmap else "Unattributed"
        src = f"{st.source_type.upper()}" + (f" · {st.original_filename} · SHA-256 {st.sha256}" if st.original_filename else " · entered as text")
        block = [
            Paragraph(f"{t(st.title)} — {t(who)}", s["h3"]),
            Paragraph(t(src), s["small"]),
            Paragraph(f"Text status: {t(st.text_status)}; transcription: {t(st.transcription_status)}; "
                      f"claim extraction: {t(METHOD_LABELS.get(st.extraction_method or '', st.extraction_method or 'not run'))}", s["small"]),
            Spacer(1, 2 * mm),
            Paragraph("<font color='#0f766e'>[SOURCE RECORD]</font> " + t(st.text or "(no text)"), s["quote"]),
        ]
        story.append(KeepTogether(block))

    # ---- 5. claims ------------------------------------------------------------------
    story.append(Paragraph("5. Extracted claims", s["h2"]))
    story.append(Paragraph("<font color='#675a9e'>[SYSTEM INTERPRETATION]</font> Claims are split from statements by an AI model "
                           "or the rule-based fallback, as labelled, and may be edited by the investigator.", s["small"]))
    rows = [[Paragraph(h, s["cellb"]) for h in ["ID", "Claim (normalised)", "Original wording", "Time", "Method / review"]]]
    for c in claims:
        time_label = (c.time_text or "—") + (f" -> {fmt_local(c.time_start, tz, seconds=False)}" if c.time_start else "")
        if "time_start" in (c.inferred_fields or []):
            time_label += " (inferred)"
        rows.append([Paragraph(t(x), s["cell"]) for x in [
            c.claim_code, c.normalized_claim, f"“{c.original_sentence}”", time_label,
            f"{METHOD_LABELS.get(c.extraction_method, c.extraction_method)} / {c.review_status}",
        ]])
    story.append(_table(rows, [W * 0.08, W * 0.3, W * 0.27, W * 0.17, W * 0.18]))

    # ---- 6. evidence ----------------------------------------------------------------
    story.append(Paragraph("6. Evidence inventory", s["h2"]))
    rows = [[Paragraph(h, s["cellb"]) for h in ["ID", "Title / file", "Category", "Records", "Period", "SHA-256"]]]
    for i in items:
        period = f"{fmt_local(i.earliest_timestamp, tz, seconds=False)} – {fmt_local(i.latest_timestamp, tz, with_date=False, seconds=False)}" if i.earliest_timestamp else "—"
        rows.append([Paragraph(t(x), s["cell"]) for x in [
            i.label, f"{i.title}\n{i.original_filename}", i.category, f"{i.record_count} ({i.processing_status})",
            period, i.sha256[:24] + "…",
        ]])
    story.append(_table(rows, [W * 0.08, W * 0.28, W * 0.1, W * 0.14, W * 0.2, W * 0.2]))

    # ---- 7 & 8. findings ---------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("7. Correlation findings", s["h2"]))
    if not details:
        story.append(Paragraph("The correlation engine has not been run for this case.", s["body"]))
    else:
        story.append(Paragraph(
            f"<font color='#675a9e'>[SYSTEM INTERPRETATION]</font> Deterministic engine {t(run.engine_version)}; "  # type: ignore[union-attr]
            f"parameters: {t(', '.join(f'{k}={v}' for k, v in run.parameters.items()))}.", s["small"]))  # type: ignore[union-attr]
        rows = [[Paragraph(h, s["cellb"]) for h in ["Finding", "Claim", "Status", "Confidence", "Review"]]]
        for d in details:
            rows.append([
                Paragraph(t(d.finding_code), s["cell"]), Paragraph(t(f"{d.claim.claim_code} · {d.claim.normalized_claim}"), s["cell"]),
                Paragraph(f"<font color='#{STATUS_COLORS[d.status].hexval()[2:]}'><b>{t(STATUS_LABELS[d.status])}</b></font>", s["cell"]),
                Paragraph(t(d.confidence), s["cell"]), Paragraph(t(d.review_status.replace('_', ' ')), s["cell"]),
            ])
        story.append(_table(rows, [W * 0.09, W * 0.42, W * 0.2, W * 0.13, W * 0.16]))

    story.append(Paragraph("8. Potential inconsistencies (detail)", s["h2"]))
    flagged = [d for d in details if d.status == "potential_contradiction"]
    if not flagged:
        story.append(Paragraph("No potential contradictions were identified in the latest analysis run.", s["body"]))
    for d in flagged + [d for d in details if d.status != "potential_contradiction"]:
        color = STATUS_COLORS[d.status].hexval()[2:]
        block = [
            Paragraph(f"{t(d.finding_code)} · <font color='#{color}'>{t(STATUS_LABELS[d.status])}</font> — {t(d.title)}", s["h3"]),
            Paragraph(f"<b>Claim {t(d.claim.claim_code)}</b> <font color='#675a9e'>[SYSTEM INTERPRETATION]</font>: {t(d.claim.normalized_claim)}", s["body"]),
            Paragraph(f"Original statement wording: “{t(d.claim.original_sentence)}” ({t(d.statement_title)})", s["small"]),
            Spacer(1, 1.5 * mm),
            Paragraph(f"<b>Why flagged:</b> {t(d.explanation)}", s["body"]),
        ]
        if d.matching_attributes:
            rows = [[Paragraph(h, s["cellb"]) for h in ["Attribute", "Claim", "Record", "Result"]]]
            for a in d.matching_attributes:
                rows.append([Paragraph(t(a.get(k, "")), s["cell"]) for k in ["attribute", "claim_value", "evidence_value", "result"]])
            block.append(_table(rows, [W * 0.16, W * 0.34, W * 0.36, W * 0.14]))
        for e in d.evidence:
            r = e.record
            block.append(Paragraph(
                f"<font color='#0f766e'>[SOURCE RECORD]</font> <b>{t(e.role)}</b> — {t(r.evidence_code)} row {r.row_index} "
                f"({t(r.original_filename)}): {t(fmt_local(r.timestamp, tz))} · raw: {t(r.raw)}", s["small"]))
        block.append(Paragraph(f"<b>Uncertainty:</b> {t(d.uncertainty)}", s["small"]))
        block.append(Paragraph("<b>Limitations:</b> " + t(" ".join(f"• {x}" for x in d.limitations)), s["small"]))
        story.append(KeepTogether(block[:5]))
        story.extend(block[5:])

    # ---- 9. timeline -------------------------------------------------------------
    story.append(Paragraph("9. Chronological timeline", s["h2"]))
    tl = build_timeline(db, case)
    rows = [[Paragraph(h, s["cellb"]) for h in ["Time", "Origin", "Event", "Source"]]]
    for ev in tl.events:
        origin = ("Statement claim" + (" (time inferred)" if ev.time_inferred else "") if ev.kind == "claim"
                  else "Video recording" if ev.origin == "video_recording" else "Source record")
        rows.append([Paragraph(t(x), s["cell"]) for x in [fmt_local(ev.start, tz), origin, ev.label, ev.source_label]])
    story.append(_table(rows, [W * 0.2, W * 0.15, W * 0.4, W * 0.25]))
    if tl.excluded_without_time:
        story.append(Paragraph("Claims without a time reference (not placed on the timeline): "
                               + t("; ".join(f"{x['claim_code']} {x['label']}" for x in tl.excluded_without_time)), s["small"]))
    if tl.videos_without_time:
        story.append(Paragraph("Videos without a recording start time (not placed on the timeline): "
                               + t("; ".join(f"{x['evidence_code']} {x['label']}" for x in tl.videos_without_time)), s["small"]))

    # ---- 10. network summary -------------------------------------------------------
    story.append(Paragraph("10. Evidence relationship summary", s["h2"]))
    net = build_network(db, case)
    labels = {n.id: n.label for n in net.nodes}
    basis_count = Counter(e.basis for e in net.edges)
    story.append(Paragraph(
        f"{len(net.nodes)} entities and {len(net.edges)} relationships: "
        + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in basis_count.items()) + ".", s["body"]))
    rows = [[Paragraph(h, s["cellb"]) for h in ["From", "Relationship", "To", "Basis"]]]
    for e in [e for e in net.edges if e.label in {"correlated with", "supported by", "context", "made", "associated device", "registered number", "residence"}][:40]:
        rows.append([Paragraph(t(x), s["cell"]) for x in [labels.get(e.source, e.source), e.label, labels.get(e.target, e.target), e.basis.replace("_", " ")]])
    story.append(_table(rows, [W * 0.3, W * 0.18, W * 0.32, W * 0.2]))

    # ---- 11. limitations -----------------------------------------------------------
    story.append(Paragraph("11. Limitations and uncertainties", s["h2"]))
    general = [
        "Findings are produced by deterministic rules with configurable tolerances; different tolerances can change results.",
        "Device- and number-linked records do not establish who used a device or made a call.",
        "Location accuracy varies by source; a nearby reading is not proof of presence.",
        "CCTV metadata does not identify individuals.",
        "Absence of a record only covers the data sources provided.",
        "AI-extracted claims may contain errors and must be reviewed against the original statement.",
        "This report does not certify evidence integrity or chain of custody.",
    ]
    all_limits = list(dict.fromkeys(general + [l for d in details for l in d.limitations]))
    for lim in all_limits:
        story.append(Paragraph(f"• {t(lim)}", s["body"]))

    # ---- 12. review notes --------------------------------------------------------
    story.append(Paragraph("12. Investigator review notes", s["h2"]))
    reviewed = [d for d in details if d.review_actions]
    if not reviewed:
        story.append(Paragraph("No review actions have been recorded on the current findings.", s["body"]))
    for d in reviewed:
        for a in d.review_actions:
            story.append(Paragraph(
                f"{t(d.finding_code)} — <b>{t(analysis.REVIEW_LABELS.get(a.action, a.action))}</b> by {t(a.user_name or '—')} "
                f"on {t(fmt_local(a.created_at, tz))}" + (f": {t(a.note)}" if a.note else ""), s["body"]))

    # ---- 13. audit -------------------------------------------------------------------
    story.append(Paragraph("13. Audit activity", s["h2"]))
    rows = [[Paragraph(h, s["cellb"]) for h in ["Time", "Actor", "Action", "Summary"]]]
    for a in db.scalars(select(AuditLog).where(AuditLog.case_id == case.id, ~access.unapproved_evidence_event()).order_by(AuditLog.created_at)):
        rows.append([Paragraph(t(x), s["cell"]) for x in [fmt_local(a.created_at, tz), a.actor_name, a.action, a.summary]])
    story.append(_table(rows, [W * 0.2, W * 0.18, W * 0.17, W * 0.45]))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=24 * mm, bottomMargin=20 * mm,
        title=f"KATHAN report {case.case_number}", author="KATHAN", subject="Investigation-support report",
    )
    meta = {"case_number": case.case_number, "report_code": report_code, "synthetic": case.is_synthetic}
    doc.build(story, canvasmaker=lambda *a, **k: _NumberedCanvas(*a, meta=meta, **k))
    return buf.getvalue()
