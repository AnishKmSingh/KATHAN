"""Dashboard, timeline, network, reports, audit log and system configuration."""

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import DB, AnalystCase, CurrentUser, ViewCase
from app.core.config import get_settings
from app.correlation import ENGINE_VERSION
from app.models import AuditLog, Case, Report, User
from app.schemas.misc import (
    AssistantAnswer,
    AssistantConversationDetail,
    AssistantConversationOut,
    AssistantQuestion,
)
from app.schemas.misc import AuditLogOut, AuditPage, DashboardOut, NetworkOut, ReportOut, TimelineOut
from app.services import reports as report_service
from app.services import access, storage
from app.services.dashboard import build_dashboard
from app.services.network import build_network
from app.services.timeline import build_timeline

router = APIRouter(tags=["workspace"])


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: DB, user: CurrentUser) -> DashboardOut:
    return build_dashboard(db, user)


@router.post("/cases/{case_id}/assistant", response_model=AssistantAnswer)
def ask_kathan(case: ViewCase, data: AssistantQuestion, db: DB, user: CurrentUser) -> dict:
    """Ask KATHAN: answers from the case's records, each fact linked to its source."""
    from app.services.assistant import ask

    return ask(db, user, case, data.question, data.conversation_id)


@router.get("/cases/{case_id}/assistant/conversations", response_model=list[AssistantConversationOut])
def assistant_conversations(case: ViewCase, db: DB, user: CurrentUser) -> list[dict]:
    """Your saved Ask KATHAN chats in this case, newest first. Other people's chats are never listed."""
    from app.services.assistant import list_conversations

    return list_conversations(db, user, case)


@router.get("/cases/{case_id}/assistant/conversations/{conversation_id}", response_model=AssistantConversationDetail)
def assistant_conversation(case: ViewCase, conversation_id: str, db: DB, user: CurrentUser) -> dict:
    from app.services.assistant import get_conversation

    return get_conversation(db, user, case, conversation_id)


@router.delete("/cases/{case_id}/assistant/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_assistant_conversation(case: ViewCase, conversation_id: str, db: DB, user: CurrentUser) -> None:
    from app.services.assistant import delete_conversation

    delete_conversation(db, user, case, conversation_id)


@router.get("/cases/{case_id}/timeline", response_model=TimelineOut)
def timeline(case: ViewCase, db: DB) -> TimelineOut:
    return build_timeline(db, case)


@router.get("/cases/{case_id}/network", response_model=NetworkOut)
def network(case: ViewCase, db: DB) -> NetworkOut:
    return build_network(db, case)


def _report_out(db, r: Report) -> ReportOut:  # noqa: ANN001
    out = ReportOut.model_validate(r)
    case = db.get(Case, r.case_id)
    user = db.get(User, r.generated_by_id) if r.generated_by_id else None
    out.case_number = case.case_number if case else None
    out.case_title = case.title if case else None
    out.generated_by_name = user.full_name if user else None
    return out


@router.post("/cases/{case_id}/reports", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(case: AnalystCase, db: DB, user: CurrentUser) -> ReportOut:
    return _report_out(db, report_service.generate_report(db, case, user))


@router.get("/cases/{case_id}/reports", response_model=list[ReportOut])
def case_reports(case: ViewCase, db: DB) -> list[ReportOut]:
    rows = db.scalars(select(Report).where(Report.case_id == case.id).order_by(Report.created_at.desc()))
    return [_report_out(db, r) for r in rows]


@router.get("/reports", response_model=list[ReportOut])
def all_reports(db: DB, user: CurrentUser) -> list[ReportOut]:
    return [_report_out(db, r) for r in db.scalars(select(Report).where(Report.case_id.in_(access.member_case_ids(user))).order_by(Report.created_at.desc()))]


@router.get("/reports/{report_id}/download")
def download_report(report_id: str, db: DB, user: CurrentUser) -> FileResponse:
    r = report_service.get_report(db, report_id, user)
    case = db.get(Case, r.case_id)
    name = f"KATHAN_{case.case_number if case else 'case'}_{r.report_code}.pdf"
    return FileResponse(storage.absolute_path(r.stored_path), filename=name, media_type="application/pdf")


@router.get("/audit", response_model=AuditPage)
def audit_log(
    db: DB,
    user: CurrentUser,
    case_id: str | None = None,
    action: str | None = None,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> AuditPage:
    stmt = select(AuditLog).where(access.visible_audit(user))
    if case_id:
        stmt = stmt.where(AuditLog.case_id == case_id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if q:
        stmt = stmt.where(AuditLog.summary.ilike(f"%{q}%") | AuditLog.actor_name.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    numbers = dict(db.execute(select(Case.id, Case.case_number)).all())
    items = []
    for entry in db.scalars(stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)):
        out = AuditLogOut.model_validate(entry)
        out.case_number = numbers.get(entry.case_id) or entry.case_number
        items.append(out)
    return AuditPage(total=total, items=items)


@router.get("/system/config")
def system_config(_user: CurrentUser) -> dict:
    """Which optional services are configured (never returns keys)."""
    s = get_settings()
    return {
        "llm": {
            "provider": s.llm_provider,
            "configured": s.llm_configured,
            "model": s.openai_model if s.llm_provider == "openai" else (s.gemini_model if s.llm_provider == "gemini" else None),
            "fallback": "Deterministic demonstration fallback (rule-based, no AI)",
        },
        "speech_to_text": {
            "provider": s.stt_active_provider,
            "configured": s.stt_configured,
            "model": s.sarvam_stt_model if s.sarvam_configured else s.openai_stt_model if s.stt_configured else None,
        },
        "translation": {"provider": "sarvam" if s.sarvam_configured else "none", "configured": s.sarvam_configured,
                        "model": s.sarvam_translate_model if s.sarvam_configured else None},
        "correlation_engine": ENGINE_VERSION,
        "max_upload_mb": s.max_upload_mb,
        "email_otp": {"configured": s.email_configured, "sender": s.email_sender if s.email_configured else None, "allowed_domains": s.allowed_email_domain_list, "signup_restricted": s.signup_restricted},
        "environment": s.app_env,
    }
