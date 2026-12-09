from fastapi import APIRouter

from app import __version__
from app.schemas.system import RootResponse

router = APIRouter(tags=["system"])


@router.get("/", response_model=RootResponse)
def read_root() -> RootResponse:
    """Basic information about the API."""
    return RootResponse(
        name="KATHAN API",
        tagline="From Statement to Verifiable Evidence",
        version=__version__,
        docs_url="/docs",
    )
