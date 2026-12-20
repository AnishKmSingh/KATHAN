"""Server administration: mark an investigator as verified, or remove it (recorded in the audit log).

    docker compose exec backend python -m app.verify_investigator DIU-2027
    docker compose exec backend python -m app.verify_investigator DIU-2027 --remove

Verified investigators can read every case whose owner shared it with all verified investigators, so check
who the person is first. The argument is an Investigator ID or email.
"""

import sys

from app.core.errors import DomainError
from app.db.session import get_sessionmaker
from app.services import access


def main() -> None:
    args = sys.argv[1:]
    remove = "--remove" in args
    names = [a for a in args if a != "--remove"]
    if len(names) != 1 or names[0].startswith("-"):
        raise SystemExit(__doc__)
    with get_sessionmaker()() as db:
        try:
            user = access.set_verified(db, names[0], not remove)
        except DomainError as exc:
            raise SystemExit(exc.message) from exc
        print(f"{user.full_name} ({user.badge_id}) is {'no longer' if remove else 'now'} a verified investigator.")


if __name__ == "__main__":
    main()
