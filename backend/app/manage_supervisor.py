"""Administrator-only console for verified postings."""
import argparse
from sqlalchemy import select
from app.db.session import get_sessionmaker
from app.models import User
from app.services.departments import set_supervisor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["grant", "revoke"])
    parser.add_argument("badge")
    args = parser.parse_args()
    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.badge_id == args.badge.upper()))
        if not user or not user.posting:
            raise SystemExit("No matching posting.")
        print(user.full_name, user.badge_id, user.email, user.posting)
        posting = user.posting
        if input("Check the official roster. Type the investigator ID to confirm: ") != user.badge_id:
            raise SystemExit("Cancelled.")
        db.refresh(user, with_for_update=True)
        if user.posting != posting:
            raise SystemExit("Posting changed. Check again.")
        set_supervisor(db, user, args.action == "grant")


if __name__ == "__main__":
    main()
