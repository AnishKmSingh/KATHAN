"""Create the demo investigator and the synthetic demonstration case (idempotent).

    python -m app.seed            # create if missing
    python -m app.seed --reset    # delete and recreate the demo case (fresh demo)

The demo case is built through the SAME services the UI uses (statement upload,
evidence upload/parsing, claim extraction), from the files in sample_data/.
The correlation engine is deliberately NOT run here: the investigator runs it
during the demonstration.

SYNTHETIC DEMONSTRATION DATA — NOT A REAL INVESTIGATION.
"""

import logging
import shutil
import sys
from datetime import date, datetime

from sqlalchemy import delete, func, select

from app.ai.extraction import run_extraction
from app.core.config import get_settings
from app.core.timeutil import get_zone
from app.db.session import get_sessionmaker
from app.models import AuditLog, Case, User
from app.schemas.cases import CaseCreate, LocationIn, PersonIn
from app.services import access, cases, evidence, statements, users

log = logging.getLogger("kathan.seed")
DEMO_CASE = "CASE-2026-001"
SYNTHETIC = "SYNTHETIC DEMONSTRATION DATA — NOT A REAL INVESTIGATION."
TZ = "Asia/Kolkata"

EVIDENCE_FILES = [
    ("device/arjun_device_activity.csv", "device", "Device activity log — DEV-ARJ-01",
     "Synthetic handset activity export for the device associated with Arjun."),
    ("gps/arjun_device_locations.csv", "gps", "Location history — DEV-ARJ-01",
     "Synthetic location history export for the device associated with Arjun."),
    ("calls/arjun_cdr.csv", "call", "Call detail records — +91-90000-00001",
     "Synthetic operator CDR extract for the number associated with Arjun."),
    ("wifi/arjun_wifi_log.csv", "wifi", "Wi-Fi connection log — DEV-ARJ-01",
     "Synthetic Wi-Fi association log from the device associated with Arjun."),
    ("cctv/residence_gate_camera.json", "cctv", "CCTV metadata — CAM-RES-12",
     "Synthetic analytics metadata from a gate camera near Vikram's residence (no footage)."),
]


def seed(reset: bool = False) -> None:
    settings = get_settings()
    db = get_sessionmaker()()
    try:
        user = users.ensure_seed_account(db)
        db.commit()
        existing = db.scalar(select(Case).where(Case.case_number == DEMO_CASE))
        if existing is not None and reset:
            if not existing.is_synthetic:
                raise SystemExit(f"{DEMO_CASE} is not marked synthetic; refusing to delete it.")
            shutil.rmtree(settings.storage_dir / "cases" / existing.id, ignore_errors=True)
            db.execute(select(func.set_config("kathan.demo_reset", existing.id, True)))  # until this commit
            db.execute(delete(AuditLog).where(AuditLog.case_id == existing.id))
            db.delete(existing)
            db.commit()
            log.info("Deleted the synthetic demo case %s and its stored files.", DEMO_CASE)
        elif existing is not None:
            log.info("Demo case already present — nothing to do.")
            return

        case = cases.create_case(
            db,
            CaseCreate(
                case_number=DEMO_CASE,
                title="The Midnight Contradiction",
                category="Threat / Intimidation",
                incident_date=date(2026, 3, 14),
                location="Fictional residential area (demonstration)",
                timezone=TZ,
                description=(
                    f"{SYNTHETIC} Vikram (complainant) reports a late-night call from Arjun and a masked person "
                    "outside his residence on the night of 14–15 March 2026. Arjun states he was home from about "
                    "11:00 PM, switched off his phone at 11:15 PM and did not contact Vikram afterwards. "
                    "All people, numbers, devices, places and records are fictional."
                ),
                persons=[
                    PersonIn(name="Arjun", role="person_of_interest", phone_numbers=["+91-90000-00001"], device_ids=["DEV-ARJ-01"],
                             notes="Person whose statement is being analysed. Number/device association is synthetic subscriber data."),
                    PersonIn(name="Vikram", role="complainant", phone_numbers=["+91-90000-00002"],
                             notes="Complainant (fictional)."),
                    PersonIn(name="Rohan", role="other", phone_numbers=["+91-90000-00003"],
                             notes="Mentioned in the investigation; spoke with Arjun earlier that evening (fictional)."),
                ],
            ),
            user,
            is_synthetic=True,
        )
        for investigator in db.scalars(select(User).where(User.is_demo.is_(False), User.posting_status == "legacy")):
            access.share_demo_case(db, investigator)
        people = {p.name: p for p in case.persons}
        for loc in [
            LocationIn(name="Arjun's residence (fictional)", kind="residence", latitude=12.93450, longitude=77.62440,
                       radius_m=150, associated_person_id=people["Arjun"].id, wifi_ssids=["Arjun-Home-5G"],
                       keywords=["Arjun's house", "Arjun's residence"]),
            LocationIn(name="Vikram's residence (fictional)", kind="residence", latitude=12.95820, longitude=77.64110,
                       radius_m=150, associated_person_id=people["Vikram"].id,
                       keywords=["Vikram's house", "Vikram's residence", "Vikram's place"]),
            LocationIn(name="Brew & Co. café (fictional)", kind="place", latitude=12.92510, longitude=77.62010,
                       radius_m=120, keywords=["café", "cafe"]),
        ]:
            cases.add_location(db, case, loc, user)

        root = settings.sample_data_dir
        for rel, category, title, source in EVIDENCE_FILES:
            path = root / rel
            with path.open("rb") as fh:
                evidence.upload_evidence(
                    db, case, user, file=fh, filename=path.name, mime_type=None, category=category,
                    title=title, source_description=f"{source} {SYNTHETIC}", is_synthetic=True,
                )

        tz = get_zone(TZ)
        for rel, person, title, when in [
            ("statements/arjun_statement.txt", "Arjun", "Statement of Arjun", datetime(2026, 3, 15, 11, 30, tzinfo=tz)),
            ("statements/vikram_complaint.txt", "Vikram", "Complaint by Vikram", datetime(2026, 3, 15, 1, 40, tzinfo=tz)),
        ]:
            path = root / rel
            with path.open("rb") as fh:
                st = statements.create_statement(
                    db, case, user, title=title, person_id=people[person].id, text=None, file=fh,
                    filename=path.name, mime_type="text/plain", statement_date=when,
                    reference_date=date(2026, 3, 14), language="en", is_synthetic=True,
                )
            try:
                run_extraction(db, st, user)
            except Exception as exc:  # noqa: BLE001  LLM unavailable -> use the labelled fallback
                log.warning("LLM extraction failed (%s); using the demonstration fallback.", exc)
                run_extraction(db, st, user, force_fallback=True)
        log.info("Demo case %s created.", DEMO_CASE)
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    seed(reset="--reset" in sys.argv)
