"""Collects every endpoint module.

`/` and `/health` stay at the root; the application API lives under `/api`.
"""

from fastapi import APIRouter

from app.api.routes import analysis, auth, cases, clothing, departments, evidence, health, root, statements, workspace
from app.api.routes import cross_case, gaps, video

api_router = APIRouter()
api_router.include_router(root.router)
api_router.include_router(health.router)

app_api = APIRouter(prefix="/api")
for module in (auth, cases, departments, statements, clothing, evidence, analysis, workspace):
    app_api.include_router(module.router)
app_api.include_router(cross_case.router)  # search across cases
app_api.include_router(video.router)  # AI video intelligence
app_api.include_router(gaps.router)  # evidence gaps and follow-up tasks
# Also reachable as /api/health through the frontend proxy (hidden from the docs to avoid a duplicate).
app_api.add_api_route("/health", health.health_check, methods=["GET"], include_in_schema=False)
api_router.include_router(app_api)
