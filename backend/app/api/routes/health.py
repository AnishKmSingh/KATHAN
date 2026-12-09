from fastapi import APIRouter

from app import __version__
from app.core.config import get_settings
from app.db.session import check_database_connection
from app.schemas.system import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Report that the backend is running and whether PostgreSQL is reachable.

    The endpoint returns HTTP 200 whenever the API itself is up; the
    `database` field shows the database state separately.
    """
    return HealthResponse(
        status="ok",
        service="kathan-backend",
        version=__version__,
        environment=get_settings().app_env,
        database="connected" if check_database_connection() else "unavailable",
    )
