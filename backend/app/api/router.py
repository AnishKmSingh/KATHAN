"""Collects every endpoint module.

`/` and `/health` stay at the root; the application API lives under `/api`.
"""

from fastapi import APIRouter

from app.api.routes import analysis, auth, cases, departments, evidence, health, review, root, statements, workspace

api_router = APIRouter()
api_router.include_router(root.router)
api_router.include_router(health.router)

app_api = APIRouter(prefix="/api")
for module in (auth, cases, departments, statements, evidence, review, analysis, workspace):
    app_api.include_router(module.router)
# Also reachable as /api/health through the frontend proxy (hidden from the docs to avoid a duplicate).
app_api.add_api_route("/health", health.health_check, methods=["GET"], include_in_schema=False)
api_router.include_router(app_api)
