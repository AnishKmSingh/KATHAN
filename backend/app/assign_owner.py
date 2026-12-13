"""Server administration: give a case to a registered investigator (recorded in the audit log).

    docker compose exec backend python -m app.assign_owner CASE-2026-22 DIU-2027

Use it when a case's owner can no longer sign in. The last argument is an Investigator ID or email.
"""

import sys

from sqlalchemy import func, select

from app.core.errors import DomainError
from app.db.session import get_sessionmaker
from app.models import Case
from app.services import access


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    number, investigator = sys.argv[1:]
    with get_sessionmaker()() as db:
        case = db.scalar(select(Case).where(func.upper(Case.case_number) == number.strip().upper()))
        if case is None:
            raise SystemExit(f"No case has the ID {number}.")
        try:
            user = access.assign_owner(db, case, investigator)
        except DomainError as exc:
            raise SystemExit(exc.message) from exc
        print(f"{user.full_name} ({user.badge_id}) is now the owner of {case.case_number} — {case.title}.")


if __name__ == "__main__":
    main()
