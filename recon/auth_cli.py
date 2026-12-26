"""Manage local accounts from a trusted terminal. Passwords are never command arguments."""
import argparse
import getpass
from sqlalchemy import delete, insert, select, update
from .auth import User, Session, Attempt, ROLES, password_hash, username_value, token_hash
from .db import engine, init_db, audit

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-user")
    create.add_argument("username")
    create.add_argument("--role", required=True, choices=ROLES)
    for name in ("reset-password", "disable-user", "enable-user", "revoke-sessions"):
        sub.add_parser(name).add_argument("username")
    role = sub.add_parser("set-role")
    role.add_argument("username")
    role.add_argument("--role", required=True, choices=ROLES)
    sub.add_parser("list-users")
    args = parser.parse_args()
    init_db()
    if args.command == "list-users":
        with engine.connect() as c:
            for row in c.execute(select(User.username, User.role, User.active).order_by(User.username)):
                print(*row)
        return
    try:
        username = username_value(args.username)
    except ValueError as exc:
        parser.error(str(exc))
    encoded = None
    if args.command in ("create-user", "reset-password"):
        password = getpass.getpass("Password (12–128 characters): ")
        if password != getpass.getpass("Confirm password: "):
            parser.error("Passwords do not match.")
        try: encoded = password_hash(password)
        except ValueError as exc: parser.error(str(exc))
    with engine.begin() as c:
        exists = c.scalar(select(User.username).where(User.username == username))
        if args.command == "create-user":
            if exists: parser.error("Account already exists.")
            c.execute(insert(User).values(username=username, password_hash=encoded, role=args.role, active=True))
        else:
            if not exists: parser.error("Account not found.")
            if args.command == "reset-password":
                c.execute(update(User).where(User.username == username).values(password_hash=encoded))
            if args.command == "disable-user":
                c.execute(update(User).where(User.username == username).values(active=False))
            if args.command == "enable-user":
                c.execute(update(User).where(User.username == username).values(active=True))
            if args.command == "set-role":
                c.execute(update(User).where(User.username == username).values(role=args.role))
            c.execute(delete(Session).where(Session.username == username))
        c.execute(delete(Attempt).where(Attempt.key == token_hash("user:"+username)))
        audit(c, "auth_"+args.command.replace("-", "_"), username, "local administrator", {})
    print("Account operation completed.")

if __name__ == "__main__":
    main()
