from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.correlation.engine import latest_run
from app.models import Case, Report, User
from app.reports.pdf import build_report_pdf
from app.services import access, audit, storage


def generate_report(db: Session, case: Case, user: User) -> Report:
    n = (db.scalar(select(func.count(Report.id)).where(Report.case_id == case.id)) or 0) + 1
    code = f"RPT-{n:03d}"
    pdf = build_report_pdf(db, case, code, user)
    relative = f"cases/{case.id}/reports/{case.case_number}_{code}.pdf"
    size, sha = storage.save_bytes(pdf, relative)
    run = latest_run(db, case.id)
    report = Report(
        case_id=case.id,
        report_code=code,
        generated_by_id=user.id,
        stored_path=relative,
        file_size=size,
        sha256=sha,
        based_on_run_id=run.id if run else None,
    )
    db.add(report)
    db.flush()
    audit.record(
        db,
        action="report.generated",
        summary=f"Generated PDF report {code}",
        user=user,
        case_id=case.id,
        entity_type="report",
        entity_id=report.id,
        details={"sha256": sha, "size": size},
    )
    db.commit()
    db.refresh(report)
    return report


def get_report(db: Session, report_id: str, user: User, role: str = "viewer") -> Report:
    report = db.get(Report, report_id)
    if not report:
        raise NotFoundError("Report not found.")
    access.require(db, user, report.case_id, role, not_found="Report not found.")
    return report
