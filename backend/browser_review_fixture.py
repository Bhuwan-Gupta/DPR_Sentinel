"""Synthetic records for the real-browser officer review check. Run via the browser driver."""
import hashlib
import json
import secrets
import sys
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from sentinel.auth import hash_password
from sentinel.db import connect


def seed(conn):
    reviewer, project, revision, run = (uuid4() for _ in range(4))
    username = f"browser-review-{reviewer.hex}"
    name = f"Synthetic browser acceptance {project.hex[:10]}"
    password = secrets.token_urlsafe(32)
    salt, digest = hash_password(password)
    conn.execute("INSERT INTO account(id,username) VALUES (%s,%s)", (reviewer, username))
    conn.execute("INSERT INTO account_password(account_id,salt,password_hash) VALUES (%s,%s,%s)",
                 (reviewer, salt, digest))
    conn.execute("INSERT INTO project(id,name) VALUES (%s,%s)", (project, name))
    conn.execute("INSERT INTO project_member(project_id,account_id,role) VALUES (%s,%s,'reviewer')",
                 (project, reviewer))
    manifest = hashlib.sha256(b"[]").hexdigest()
    conn.execute("""INSERT INTO revision(id,project_id,label,sealed_at,manifest_sha256,parser_version)
                    VALUES (%s,%s,'Synthetic officer review',now(),%s,'browser-fixture')""",
                 (revision, project, manifest))
    conn.execute("""INSERT INTO comparison_approval(project_id,rule_pack_version,reviewer_id,reason)
                    VALUES (%s,'browser-fixture',%s,'Synthetic UI fixture only')""", (project, reviewer))
    conn.execute("""INSERT INTO analysis_run(id,project_id,revision_id,request_key,rule_pack_version,
                    corpus_version,manifest_sha256,parser_version,coverage,status,completed_at)
                    VALUES (%s,%s,%s,'browser-fixture','browser-fixture','browser-fixture',%s,
                            'browser-fixture','{}','completed',now())""", (run, project, revision, manifest))
    for index in range(1, 4):
        key = f"browser-fixture-{index}"
        finding = {"issue_key": key, "title": f"Synthetic review item {index}", "severity": "Advisory",
                   "deficiency": "UI acceptance fixture only", "compared_facts": [], "evidence_ids": []}
        conn.execute("""INSERT INTO observation(id,revision_id,run_id,issue_key,finding)
                        VALUES (%s,%s,%s,%s,%s)""", (uuid4(), revision, run, key, Jsonb(finding)))
    return {"id": str(reviewer), "username": username, "password": password, "project": name}


if __name__ == "__main__":
    with connect() as conn:
        if sys.argv[1] == "seed":
            fixture = seed(conn)
        elif sys.argv[1] == "retire":
            reviewer = UUID(sys.argv[2])
            row = conn.execute("SELECT username FROM account WHERE id=%s", (reviewer,)).fetchone()
            if not row or row["username"] != f"browser-review-{reviewer.hex}":
                raise ValueError("Expected the synthetic reviewer created by this check")
            conn.execute("UPDATE browser_session SET revoked_at=now() WHERE account_id=%s AND revoked_at IS NULL",
                         (reviewer,))
            conn.execute("DELETE FROM account_password WHERE account_id=%s", (reviewer,))
            fixture = {"retired": True}
        else:
            raise ValueError("Expected seed or retire")
    print(json.dumps(fixture))
