import argparse
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

from .db import connect


def migrate():
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(104071)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migration (version text PRIMARY KEY)")
        applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migration")}
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        for path in sorted(migrations.glob("*.sql")):
            if path.name not in applied:
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migration VALUES (%s)", (path.name,))


def issue_token(username):
    token = token_urlsafe(32)
    with connect() as conn:
        account = conn.execute(
            """INSERT INTO account VALUES (%s, %s)
               ON CONFLICT (username) DO UPDATE SET username = EXCLUDED.username
               RETURNING id""",
            (uuid4(), username),
        ).fetchone()
        conn.execute(
            """INSERT INTO access_token (digest, account_id, expires_at)
               VALUES (%s, %s, now() + interval '24 hours')""",
            (sha256(token.encode()).digest(), account["id"]),
        )
    return token


def revoke_tokens(username):
    with connect() as conn:
        conn.execute(
            """UPDATE access_token SET revoked_at = now()
               WHERE account_id = (SELECT id FROM account WHERE username = %s)
                 AND revoked_at IS NULL""",
            (username,),
        )


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate")
    for name in ("issue-token", "revoke-tokens"):
        sub.add_parser(name).add_argument("username")
    args = parser.parse_args()
    if args.command == "migrate":
        migrate()
    elif args.command == "issue-token":
        print(issue_token(args.username))
    else:
        revoke_tokens(args.username)


if __name__ == "__main__":
    main()
