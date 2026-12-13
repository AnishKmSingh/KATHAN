from fastapi import APIRouter

from app.api.deps import DB, AnalystCase, CurrentUser, ViewCase
from app.correlation.engine import run_correlation
from app.models import CorrelationRun
from app.schemas.analysis import AnalysisOverview, CorrelationParams, CorrelationRunOut, FindingDetail, ReviewRequest
from app.services import analysis as svc

router = APIRouter(tags=["analysis"])


@router.get("/analysis/defaults", response_model=CorrelationParams)
def default_parameters(_user: CurrentUser) -> CorrelationParams:
    return CorrelationParams()


@router.post("/cases/{case_id}/analysis/run", response_model=AnalysisOverview)
def run_analysis(case: AnalystCase, db: DB, user: CurrentUser, params: CorrelationParams | None = None) -> AnalysisOverview:
    run_correlation(db, case, params or CorrelationParams(), user)
    run, findings = svc.case_findings(db, case)
    return AnalysisOverview(run=svc.run_out(db, run), findings=[svc.finding_detail(db, f) for f in findings])


@router.get("/cases/{case_id}/analysis", response_model=AnalysisOverview)
def get_analysis(case: ViewCase, db: DB) -> AnalysisOverview:
    run, findings = svc.case_findings(db, case)
    return AnalysisOverview(
        run=svc.run_out(db, run) if run else None, findings=[svc.finding_detail(db, f) for f in findings]
    )


@router.get("/cases/{case_id}/analysis/runs", response_model=list[CorrelationRunOut])
def list_runs(case: ViewCase, db: DB) -> list[CorrelationRunOut]:
    from sqlalchemy import select

    runs = db.scalars(
        select(CorrelationRun).where(CorrelationRun.case_id == case.id).order_by(CorrelationRun.created_at.desc())
    )
    return [svc.run_out(db, r) for r in runs]


@router.get("/findings", response_model=list[FindingDetail])
def list_findings(
    db: DB, user: CurrentUser, review_status: str | None = None, status: str | None = None
) -> list[FindingDetail]:
    return [svc.finding_detail(db, f) for f in svc.open_findings_across_cases(db, user, review_status, status)]


@router.get("/findings/{finding_id}", response_model=FindingDetail)
def get_finding(finding_id: str, db: DB, user: CurrentUser) -> FindingDetail:
    return svc.finding_detail(db, svc.get_finding(db, finding_id, user))


@router.post("/findings/{finding_id}/review", response_model=FindingDetail)
def review_finding(finding_id: str, data: ReviewRequest, db: DB, user: CurrentUser) -> FindingDetail:
    finding = svc.review_finding(db, svc.get_finding(db, finding_id, user, "analyst"), data, user)
    return svc.finding_detail(db, finding)
