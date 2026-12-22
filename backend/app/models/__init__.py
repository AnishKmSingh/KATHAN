"""ORM models. Importing this package registers every table on Base.metadata."""

from app.models.analysis import CorrelationRun, Finding, FindingEvidence, ReviewAction
from app.models.audit import AuditLog, Report
from app.models.case import Case, CaseMember, Location, Person
from app.models.evidence import EvidenceItem, EvidenceNotification, EvidenceRecord
from app.models.statement import Claim, Statement
from app.models.user import OtpChallenge, RevokedSession, User
from app.models.video import (
    VideoAppearance,
    VideoDetection,
    VideoEmbedding,
    VideoJob,
    VideoPlateRead,
    VideoTarget,
    VideoTargetReview,
    VideoWorkerStatus,
)

__all__ = [
    "AuditLog",
    "Case",
    "CaseMember",
    "Claim",
    "CorrelationRun",
    "EvidenceItem",
    "EvidenceNotification",
    "EvidenceRecord",
    "Finding",
    "FindingEvidence",
    "Location",
    "OtpChallenge",
    "Person",
    "Report",
    "ReviewAction",
    "RevokedSession",
    "Statement",
    "User",
    "VideoAppearance",
    "VideoDetection",
    "VideoEmbedding",
    "VideoJob",
    "VideoPlateRead",
    "VideoTarget",
    "VideoTargetReview",
    "VideoWorkerStatus",
]
