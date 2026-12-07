from hashlib import scrypt, sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from .auth import Account, hash_password, issue_browser_session, revoke_browser_session, verify_password
from .db import connect
from .evidence_api import error, require_project

router = APIRouter(prefix="/api/v1")
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=80,
                                            pattern=r"^[A-Za-z0-9_.@+-]+$")]
Password = Annotated[str, StringConstraints(min_length=12, max_length=1024)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000,
                                          pattern=r"^[^\x00]+$")]
Role = Literal["owner", "analyst", "reviewer", "regulatory_curator"]
MemberRole = Literal["analyst", "reviewer", "regulatory_curator"]
MAX_LOGIN_ATTEMPTS = 5

_DUMMY_SALT = bytes.fromhex("24" * 16)
_DUMMY_HASH = scrypt(b"DPR Sentinel invalid-user timing pad", salt=_DUMMY_SALT, n=1 << 14, r=8, p=1, dklen=32)


class Credentials(BaseModel):
    username: Username
    password: Password


class FirstRunSetup(Credentials):
    confirm_password: Password


class ProjectMemberGrant(BaseModel):
    username: Username
    password: Password | None = None
    role: Role
    reason: Reason


class MembershipRevoke(BaseModel):
    reason: Reason


def _project_list(conn, account_id):
    return conn.execute(
        """SELECT p.id,p.name,array_agg(m.role ORDER BY m.role) AS roles
           FROM project p JOIN project_member m ON m.project_id=p.id
           WHERE m.account_id=%s GROUP BY p.id,p.name ORDER BY lower(p.name),p.id""",
        (account_id,),
    ).fetchall()


def _record_login_failure(conn, identity_digest):
    inserted = conn.execute(
        """INSERT INTO auth_login_attempt(identity_digest,failed_attempts,window_started_at)
           VALUES (%s,1,now()) ON CONFLICT DO NOTHING RETURNING identity_digest""", (identity_digest,),
    ).fetchone()
    if inserted:
        return
    row = conn.execute(
        "SELECT failed_attempts,window_started_at FROM auth_login_attempt WHERE identity_digest=%s FOR UPDATE",
        (identity_digest,),
    ).fetchone()
    expired = conn.execute(
        "SELECT %s < now()-interval '15 minutes' AS expired", (row["window_started_at"],)
    ).fetchone()["expired"]
    count = 1 if expired else row["failed_attempts"] + 1
    conn.execute(
        """UPDATE auth_login_attempt SET failed_attempts=%s,
           window_started_at=CASE WHEN %s THEN now() ELSE window_started_at END,
           locked_until=CASE WHEN %s >= %s THEN now()+interval '15 minutes' ELSE NULL END
           WHERE identity_digest=%s""",
        (count, expired, count, MAX_LOGIN_ATTEMPTS, identity_digest),
    )


@router.get("/auth/setup-status")
def setup_status():
    with connect() as conn:
        configured = bool(conn.execute("SELECT 1 FROM account_password LIMIT 1").fetchone())
    return {"setup_required": not configured}


@router.post("/auth/setup", status_code=201)
def setup_first_account(body: FirstRunSetup, response: Response):
    if body.password != body.confirm_password:
        raise HTTPException(422, "Passwords do not match")
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(104072)")
        if conn.execute("SELECT 1 FROM account_password LIMIT 1").fetchone():
            raise HTTPException(409, "Initial setup is already complete")
        account = conn.execute(
            """INSERT INTO account(id,username) VALUES (%s,%s)
               ON CONFLICT (username) DO NOTHING RETURNING id,username""",
            (uuid4(), body.username),
        ).fetchone()
        if account is None:
            raise HTTPException(409, "Choose a new username for initial setup")
        salt, password_hash = hash_password(body.password)
        conn.execute("INSERT INTO account_password(account_id,salt,password_hash) VALUES (%s,%s,%s)",
                     (account["id"], salt, password_hash))
        adopted = conn.execute(
            """INSERT INTO project_member(project_id,account_id,role)
               SELECT id,%s,'owner' FROM project ON CONFLICT DO NOTHING RETURNING project_id""",
            (account["id"],),
        ).fetchall()
        for membership in adopted:
            conn.execute(
                """INSERT INTO project_membership_event(id,project_id,actor_id,target_account_id,action,role,reason)
                   VALUES (%s,%s,%s,%s,'grant','owner','First local setup account')""",
                (uuid4(), membership["project_id"], account["id"], account["id"]),
            )
        issue_browser_session(conn, account["id"], response)
        return {"id": account["id"], "username": account["username"], "adopted_projects": len(adopted)}


@router.post("/auth/login")
def login(body: Credentials, response: Response):
    identity_digest = sha256(body.username.casefold().encode("utf-8")).digest()
    account = None
    throttled = False
    with connect() as conn:
        throttled = bool(conn.execute(
            "SELECT 1 FROM auth_login_attempt WHERE identity_digest=%s AND locked_until>now()",
            (identity_digest,),
        ).fetchone())
        if not throttled:
            row = conn.execute(
                """SELECT a.id,a.username,c.salt,c.password_hash FROM account a
                   LEFT JOIN account_password c ON c.account_id=a.id WHERE a.username=%s""",
                (body.username,),
            ).fetchone()
            if row and row["password_hash"] is not None:
                valid = verify_password(body.password, row["salt"], row["password_hash"])
            else:
                valid = verify_password(body.password, _DUMMY_SALT, _DUMMY_HASH)
            if row and row["password_hash"] is not None and valid:
                account = {"id": row["id"], "username": row["username"]}
                conn.execute("DELETE FROM auth_login_attempt WHERE identity_digest=%s", (identity_digest,))
                issue_browser_session(conn, account["id"], response)
            else:
                _record_login_failure(conn, identity_digest)
    if throttled:
        raise HTTPException(429, "Too many failed sign-in attempts. Wait 15 minutes and try again.")
    if account is None:
        raise HTTPException(401, "Username or password is incorrect")
    return account


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    with connect() as conn:
        revoke_browser_session(conn, request)
    response.delete_cookie("dpr_session", path="/api/v1", httponly=True, samesite="strict")
    response.status_code = 204
    return response


@router.get("/projects")
def list_projects(account: Account):
    with connect() as conn:
        return _project_list(conn, account["id"])


@router.get("/projects/{project}/members")
def list_project_members(project: UUID, account: Account):
    with connect() as conn:
        require_project(conn, project, account, ["owner"])
        return conn.execute(
            """SELECT a.id,a.username,array_agg(m.role ORDER BY m.role) AS roles
               FROM project_member m JOIN account a ON a.id=m.account_id
               WHERE m.project_id=%s GROUP BY a.id,a.username ORDER BY lower(a.username),a.id""",
            (project,),
        ).fetchall()


@router.post("/projects/{project}/members", status_code=201)
def grant_project_member(project: UUID, body: ProjectMemberGrant, account: Account):
    with connect() as conn:
        conn.execute("SELECT id FROM project WHERE id=%s FOR UPDATE", (project,))
        require_project(conn, project, account, ["owner"])
        if body.password is not None:
            member = conn.execute(
                """INSERT INTO account(id,username) VALUES (%s,%s)
                   ON CONFLICT (username) DO NOTHING RETURNING id,username""",
                (uuid4(), body.username),
            ).fetchone()
            if member is None:
                raise HTTPException(409, "Existing accounts can receive roles only. Leave the password blank.")
            salt, password_hash = hash_password(body.password)
            conn.execute("INSERT INTO account_password(account_id,salt,password_hash) VALUES (%s,%s,%s)",
                         (member["id"], salt, password_hash))
        else:
            member = conn.execute("SELECT id,username FROM account WHERE username=%s", (body.username,)).fetchone()
            if member is None:
                raise HTTPException(422, "A first password is required for a new account")
        inserted = conn.execute(
            """INSERT INTO project_member(project_id,account_id,role) VALUES (%s,%s,%s)
               ON CONFLICT DO NOTHING RETURNING role""", (project, member["id"], body.role),
        ).fetchone()
        if inserted:
            conn.execute(
                """INSERT INTO project_membership_event(id,project_id,actor_id,target_account_id,action,role,reason)
                   VALUES (%s,%s,%s,%s,'grant',%s,%s)""",
                (uuid4(), project, account["id"], member["id"], body.role, body.reason),
            )
        roles = conn.execute(
            "SELECT array_agg(role ORDER BY role) AS roles FROM project_member WHERE project_id=%s AND account_id=%s",
            (project, member["id"]),
        ).fetchone()["roles"]
        return {"id": member["id"], "username": member["username"], "roles": roles, "created": inserted is not None}


@router.delete("/projects/{project}/members/{account_id}/roles/{role}", status_code=204)
def revoke_project_role(project: UUID, account_id: UUID, role: Role, body: MembershipRevoke, account: Account):
    with connect() as conn:
        conn.execute("SELECT id FROM project WHERE id=%s FOR UPDATE", (project,))
        require_project(conn, project, account, ["owner"])
        target = conn.execute(
            "SELECT 1 FROM project_member WHERE project_id=%s AND account_id=%s AND role=%s",
            (project, account_id, role),
        ).fetchone()
        if not target:
            error(404, "not_found", "Project role not found", account_id)
        if role == "owner":
            count = conn.execute("SELECT count(*) AS n FROM project_member WHERE project_id=%s AND role='owner'",
                                 (project,)).fetchone()["n"]
            if count <= 1:
                error(409, "last_owner", "The last project owner cannot be removed", project)
        conn.execute("DELETE FROM project_member WHERE project_id=%s AND account_id=%s AND role=%s",
                     (project, account_id, role))
        conn.execute(
            """INSERT INTO project_membership_event(id,project_id,actor_id,target_account_id,action,role,reason)
               VALUES (%s,%s,%s,%s,'revoke',%s,%s)""",
            (uuid4(), project, account["id"], account_id, role, body.reason),
        )
    return Response(status_code=204)
