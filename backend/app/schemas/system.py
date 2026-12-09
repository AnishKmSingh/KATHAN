from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    name: str
    tagline: str
    version: str
    docs_url: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    environment: str
    database: Literal["connected", "unavailable"]
