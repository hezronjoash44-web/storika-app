"""Create the production database, an admin account and optional demo content.

Run this once from the project folder with the production DATABASE_URL set in
the environment (the same value you add to Vercel):

    $env:DATABASE_URL = "postgresql://...neon.tech/storika?sslmode=require"
    python tools/bootstrap_db.py --username admin --seed

It is safe to run again: tables are created only when missing, and an existing
admin account is left untouched unless --reset-password is passed.
"""
import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import app  # noqa: E402
from extensions import db  # noqa: E402
from models import Admin, Payment, Story  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="admin", help="Admin username")
    parser.add_argument("--password", help="Admin password (prompted when omitted)")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Change the password if the admin already exists",
    )
    parser.add_argument(
        "--seed",
        action="store_true",
        help="Load the demo stories (only when the database has no stories)",
    )
    args = parser.parse_args()

    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if uri.startswith("sqlite"):
        print("WARNING: this is a local SQLite database, not production Postgres.")
    else:
        host = uri.split("@")[-1].split("/")[0] if "@" in uri else "database"
        print(f"Target database: {host}")

    password = args.password
    if not password:
        password = getpass.getpass("Admin password: ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.")
            return 2
    if len(password) < 10:
        print("Refusing: use a password of at least 10 characters for production.")
        return 2

    with app.app_context():
        db.create_all()
        print("Tables are ready.")

        admin = Admin.query.filter_by(username=args.username).first()
        if admin is None:
            admin = Admin(username=args.username)
            admin.set_password(password)
            db.session.add(admin)
            db.session.commit()
            print(f"Admin '{args.username}' created.")
        elif args.reset_password:
            admin.set_password(password)
            db.session.commit()
            print(f"Password for '{args.username}' updated.")
        else:
            print(f"Admin '{args.username}' already exists (password unchanged).")

        if args.seed:
            if Story.query.count():
                print("Stories already exist - demo content was not loaded.")
            else:
                import seed

                seed.seed()
                print("Demo stories loaded.")

        print(
            f"Done. {Story.query.count()} stories, "
            f"{Payment.query.count()} payments, "
            f"{Admin.query.count()} admin account(s)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
