from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from .auth import Account, SESSION_COOKIE
from .analysis_api import router as analysis_router
from .auth_api import router as auth_router
from .db import api_connection_pool, connect
from .evidence_api import router as evidence_router
from .regulatory_api import router as regulatory_router
from .linked_api import router as linked_router
from .upload_limit import LimitUploadBody

@asynccontextmanager
async def lifespan(_app):
    with api_connection_pool():
        yield


app = FastAPI(title="DPR Sentinel", docs_url=None, redoc_url=None, lifespan=lifespan)
prefix = "/api/v1"
app.include_router(auth_router)
app.include_router(evidence_router)
app.include_router(analysis_router)
app.include_router(regulatory_router)
app.include_router(linked_router)
app.add_middleware(LimitUploadBody)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "api"])


@app.middleware("http")
async def private_api(request: Request, call_next):
    response = await call_next(request)
    if request.scope["path"].startswith(prefix + "/"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


@app.middleware("http")
async def browser_session_csrf(request: Request, call_next):
    safe = request.method in {"GET", "HEAD", "OPTIONS"}
    if not safe and request.cookies.get(SESSION_COOKIE):
        origin = urlsplit(request.headers.get("origin", ""))
        host = request.headers.get("x-forwarded-host", request.headers.get("host", "")).casefold()
        scheme = request.headers.get("x-forwarded-proto", request.url.scheme).casefold()
        if not origin.netloc or origin.netloc.casefold() != host or origin.scheme.casefold() != scheme:
            return JSONResponse({"detail": "Cross-origin session request rejected"}, status_code=403)
    return await call_next(request)


@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(_request: Request, _exc: psycopg.OperationalError):
    return JSONResponse(
        {"detail": "Project database temporarily unavailable"},
        status_code=503,
        headers={"Retry-After": "2"},
    )


class ProjectInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$")]


class Membership(BaseModel):
    role: Literal["analyst", "reviewer", "regulatory_curator"]


@app.get(prefix + "/health")
def health():
    return {"status": "ok"}


@app.get(prefix + "/ready")
def ready():
    try:
        with connect(attempts=1, timeout=2) as conn:
            if conn.execute("SELECT 1 FROM schema_migration WHERE version = '008_browser_auth.sql'").fetchone():
                return {"status": "ready"}
    except psycopg.Error:
        pass
    raise HTTPException(503, "Database or required migrations unavailable")


@app.get(prefix + "/auth/me")
def me(account: Account):
    return account


@app.post(prefix + "/projects", status_code=201)
def create_project(body: ProjectInput, account: Account):
    project_id = uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO project VALUES (%s, %s)", (project_id, body.name))
        conn.execute("INSERT INTO project_member VALUES (%s, %s, 'owner')", (project_id, account["id"]))
    return {"id": project_id, "name": body.name}


@app.get(prefix + "/projects/{project_id}")
def read_project(project_id: UUID, account: Account):
    with connect() as conn:
        project = conn.execute(
            """SELECT id, name FROM project WHERE id = %s AND EXISTS
               (SELECT 1 FROM project_member WHERE project_id = project.id AND account_id = %s)""",
            (project_id, account["id"]),
        ).fetchone()
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


@app.put(prefix + "/projects/{project_id}/members/{account_id}", status_code=204)
def grant_membership(project_id: UUID, account_id: UUID, body: Membership, account: Account):
    with connect() as conn:
        result = conn.execute(
            """INSERT INTO project_member
               SELECT %s, id, %s FROM account WHERE id = %s AND EXISTS
               (SELECT 1 FROM project_member WHERE project_id = %s AND account_id = %s AND role = 'owner')
               ON CONFLICT DO NOTHING""",
            (project_id, body.role, account_id, project_id, account["id"]),
        )
        if result.rowcount == 0 and not conn.execute(
            """SELECT 1 FROM project_member WHERE project_id = %s AND account_id = %s AND role = 'owner'
               AND EXISTS (SELECT 1 FROM account WHERE id = %s)""",
            (project_id, account["id"], account_id),
        ).fetchone():
            raise HTTPException(404, "Project or account not found")
        if result.rowcount:
            conn.execute(
                """INSERT INTO project_membership_event(id,project_id,actor_id,target_account_id,action,role,reason)
                   VALUES (%s,%s,%s,%s,'grant',%s,'Legacy UUID-based owner grant')""",
                (uuid4(), project_id, account["id"], account_id, body.role),
            )
