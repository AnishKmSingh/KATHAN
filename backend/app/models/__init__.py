"""ORM models. Importing this package registers every table on Base.metadata."""

from app.models.analysis import CorrelationRun, Finding, FindingEvidence, ReviewAction
from app.models.audit import AuditLog, Report
from app.models.case import Case, CaseMember, Location, Person
from app.models.evidence import EvidenceItem, EvidenceNotification, EvidenceRecord
from app.models.gaps import EvidenceGap, FollowUpTask, GapAnalysisRun, GapEvent, GapLink, PolicyRequirement, PolicyScan, TaskClaim
from app.models.statement import Claim, Statement
from app.models.user import OtpChallenge, RevokedSession, User

__all__ = [
    "AuditLog",
    "Case",
    "CaseMember",
    "Claim",
    "CorrelationRun",
    "EvidenceItem",
    "EvidenceNotification",
    "EvidenceRecord",
    "EvidenceGap",
    "FollowUpTask",
    "TaskClaim",
    "GapAnalysisRun",
    "GapEvent",
    "GapLink",
    "PolicyRequirement",
    "PolicyScan",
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
]
