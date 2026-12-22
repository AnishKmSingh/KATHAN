"""Evidence gaps and follow-up tasks: AI gap generation, investigator review, AI follow-up tasks."""

from fastapi import APIRouter, status

from app.api.deps import DB, AnalystCase, CurrentUser, ViewCase
from app.models import Case
from app.schemas.gaps import GapCreate, GapsOverview, GapUpdate, ReviewRequest, TaskUpdate
from app.services import gap_tasks as tasks
from app.services import gaps as svc

router = APIRouter(tags=["gaps"])


def _overview(db, case_id: str, user) -> GapsOverview:  # noqa: ANN001
    return svc.overview(db, db.get(Case, case_id), user)


@router.get("/cases/{case_id}/gaps", response_model=GapsOverview)
def get_gaps(case: ViewCase, db: DB, user: CurrentUser) -> GapsOverview:
    return svc.overview(db, case, user)


@router.post("/cases/{case_id}/gaps/analyze", response_model=GapsOverview)
def analyze(case: AnalystCase, db: DB, user: CurrentUser) -> GapsOverview:
    """Re-run the correlation engine, read policy requirements, then ask the AI for evidence gaps."""
    svc.run_gap_analysis(db, case, user)
    return svc.overview(db, case, user)


@router.post("/cases/{case_id}/gaps", response_model=GapsOverview, status_code=status.HTTP_201_CREATED)
def add_gap(case: AnalystCase, data: GapCreate, db: DB, user: CurrentUser) -> GapsOverview:
    """Add a gap manually. It starts as open and the AI suggests its follow-up tasks."""
    tasks.create_manual_gap(db, case, data, user)
    return svc.overview(db, case, user)


@router.patch("/gaps/{gap_id}", response_model=GapsOverview)
def edit_gap(gap_id: str, data: GapUpdate, db: DB, user: CurrentUser) -> GapsOverview:
    gap = tasks.get_gap(db, gap_id, user, "analyst")
    tasks.update_gap(db, gap, data, user)
    return _overview(db, gap.case_id, user)


@router.post("/gaps/{gap_id}/review", response_model=GapsOverview)
def review_gap(gap_id: str, data: ReviewRequest, db: DB, user: CurrentUser) -> GapsOverview:
    gap = tasks.get_gap(db, gap_id, user, "analyst")
    case_id = gap.case_id
    tasks.review_gap(db, gap, data, user)
    return _overview(db, case_id, user)


@router.post("/gaps/{gap_id}/tasks/generate", response_model=GapsOverview)
def generate_tasks(gap_id: str, db: DB, user: CurrentUser) -> GapsOverview:
    gap = tasks.get_gap(db, gap_id, user, "analyst")
    case_id = gap.case_id
    tasks.generate_tasks(db, gap, user)
    return _overview(db, case_id, user)


@router.post("/tasks/{task_id}/review", response_model=GapsOverview)
def review_task(task_id: str, data: ReviewRequest, db: DB, user: CurrentUser) -> GapsOverview:
    task = tasks.get_task(db, task_id, user, "analyst")
    case_id = task.case_id
    tasks.review_task(db, task, data, user)
    return _overview(db, case_id, user)


@router.patch("/tasks/{task_id}", response_model=GapsOverview)
def edit_task(task_id: str, data: TaskUpdate, db: DB, user: CurrentUser) -> GapsOverview:
    task = tasks.get_task(db, task_id, user, "analyst")
    case_id = task.case_id
    tasks.update_task(db, task, data, user)
    return _overview(db, case_id, user)
