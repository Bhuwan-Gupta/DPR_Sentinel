from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Query, Response
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .analysis_jobs import pin_facts
from .auth import Account
from .comparison import CORPUS, PACK
from .db import connect
from .engineering import active_approvals, corpus_version
from .evidence_api import Label, Offset, PageLimit, REVIEW, SUBMIT, error, require_project, require_revision, revision_status
from .regulatory_api import project_lock

router = APIRouter(prefix="/api/v1")
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000, pattern=r"^[^\x00]+$")]
RunKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=160, pattern=r"^[!-~]+$")]
ObservationFilter = Annotated[str, Query(max_length=160, pattern=r"^[^\x00]*$")]


class RunInput(BaseModel):
    rule_pack_version: Label
    corpus_version: Label
    engineering_date: date | None = None


class Approval(BaseModel):
    reason: Reason


class Amendment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Reason
    comparator_fact_id: UUID | None = None


class ReviewInput(BaseModel):
    decision: Literal["confirm", "dismiss", "amend"]
    reason: Reason
    expected_version: Annotated[int, Field(ge=1)]
    amendments: Amendment | None = None


class ExportInput(BaseModel):
    scope: Literal["reviewed", "draft"]


@router.put("/projects/{project}/comparison-packs/{version}/approval")
def approve_pack(project: UUID, version: str, body: Approval, account: Account):
    with connect() as conn:
        require_project(conn, project, account, ["regulatory_curator"])
        if version != PACK:
            error(422, "unknown_pack", "Unknown comparison pack", version)
        conn.execute("""INSERT INTO comparison_approval(project_id,rule_pack_version,reviewer_id,reason)
                        VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (project, version, account["id"], body.reason))
        return conn.execute("SELECT * FROM comparison_approval WHERE project_id=%s AND rule_pack_version=%s",
                            (project, version)).fetchone()


def public_run(row):
    return {k: v for k, v in row.items() if k != "request_key"}


def run_access(conn, run, account):
    row = conn.execute("SELECT * FROM analysis_run WHERE id=%s", (run,)).fetchone()
    if not row:
        error(404, "not_found", "Run not found", run)
    require_project(conn, row["project_id"], account)
    return public_run(row)


@router.post("/revisions/{revision}/runs", status_code=202)
def start_run(revision: UUID, body: RunInput, account: Account, request_key: RunKey):
    with connect() as conn:
        rev = require_revision(conn, revision, account, roles=SUBMIT, lock=True)
        existing = conn.execute("SELECT * FROM analysis_run WHERE revision_id=%s AND request_key=%s",
                                (revision, request_key)).fetchone()
        pins = body.model_dump()
        if existing:
            if any(existing[k] != v for k, v in pins.items()):
                error(409, "key_conflict", "Idempotency key already used with different pins", revision)
            return public_run(existing)
        if body.rule_pack_version != PACK or body.corpus_version != CORPUS:
            error(422, "unsupported_version", "Unknown comparison pack or source corpus", revision)
        coverage = revision_status(conn, rev)["coverage"]
        if not rev["sealed_at"] or coverage["pending"]:
            error(409, "revision_unready", "Seal the revision and wait for extraction to finish", revision)
        if not conn.execute("SELECT 1 FROM comparison_approval WHERE project_id=%s AND rule_pack_version=%s",
                            (rev["project_id"], PACK)).fetchone():
            error(409, "approval_required", "The project regulatory curator must approve this comparison pack", revision)
        approvals, version = [], None
        if body.engineering_date:
            project_lock(conn, rev["project_id"])
            approvals = active_approvals(conn, rev["project_id"])
            version = corpus_version(body.engineering_date, approvals)
        row = conn.execute(
            """INSERT INTO analysis_run(id,project_id,revision_id,request_key,rule_pack_version,corpus_version,
               manifest_sha256,parser_version,coverage,engineering_date,regulatory_version)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (uuid4(), rev["project_id"], revision, request_key, PACK, CORPUS, rev["manifest_sha256"],
             rev["parser_version"], Jsonb(coverage), body.engineering_date, version),
        ).fetchone()
        if approvals:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO run_regulatory_rule VALUES (%s,%s,%s,%s)",
                                [(rev["project_id"], row["id"], a["id"], a["approval_id"]) for a in approvals])
        pin_facts(conn, revision, row["id"])
        conn.execute("INSERT INTO job(id,kind,run_id) VALUES (%s,'compare',%s)", (uuid4(), row["id"]))
        return public_run(row)


@router.get("/runs/{run}")
def get_run(run: UUID, account: Account):
    with connect() as conn:
        return run_access(conn, run, account)


@router.get("/revisions/{revision}/runs")
def list_runs(revision: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_revision(conn, revision, account)
        return [public_run(row) for row in conn.execute(
            """SELECT * FROM analysis_run WHERE revision_id=%s ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""",
            (revision, limit, offset),
        )]


def observation(row):
    return {**row["finding"], **{k: row[k] for k in ("id", "run_id", "current_version", "status")}}


@router.get("/projects/{project}/review-queue")
def project_review_queue(project: UUID, account: Account, limit: PageLimit = 25, offset: Offset = 0):
    """Project-wide pending officer queue; decisions remain reviewer-role protected."""
    with connect() as conn:
        require_project(conn, project, account)
        total = conn.execute(
            """SELECT count(*) AS total FROM observation o
               JOIN analysis_run a ON a.id=o.run_id WHERE a.project_id=%s AND a.status='completed' AND o.status='pending'""",
            (project,),
        ).fetchone()["total"]
        rows = conn.execute(
            """SELECT o.*,a.revision_id,v.label AS revision_label,a.created_at AS run_created_at
               FROM observation o JOIN analysis_run a ON a.id=o.run_id
               JOIN revision v ON v.id=a.revision_id
               WHERE a.project_id=%s AND a.status='completed' AND o.status='pending'
               ORDER BY a.created_at DESC,o.id LIMIT %s OFFSET %s""",
            (project, limit, offset),
        ).fetchall()
        items = [{**observation(row), "revision_id": row["revision_id"],
                  "revision_label": row["revision_label"], "run_created_at": row["run_created_at"]}
                 for row in rows]
        next_offset = offset + len(items) if offset + len(items) < total else None
        return {"items": items, "total": total, "offset": offset, "next_offset": next_offset}


@router.get("/runs/{run}/observations")
def list_observations(run: UUID, account: Account, cursor: UUID | None = None, limit: PageLimit = 50,
                      status: Literal["pending","confirmed","amended","dismissed","agreed"] | None = None,
                      severity: Literal["Critical","Major","Minor","Advisory"] | None = None,
                      alignment: ObservationFilter = "", rule: ObservationFilter = ""):
    with connect() as conn:
        run_access(conn, run, account)
        rows = conn.execute(
            """SELECT * FROM observation WHERE run_id=%s AND (%s::uuid IS NULL OR id>%s)
               AND CASE WHEN %s::text IS NULL THEN status<>'agreed' ELSE status=%s END
               AND (%s::text IS NULL OR finding->>'severity'=%s)
               AND (%s='' OR lower(finding->>'alignment')=lower(%s))
               AND (%s='' OR lower(finding->>'rule_code')=lower(%s)) ORDER BY id LIMIT %s""",
            (run, cursor, cursor, status, status, severity, severity, alignment, alignment, rule, rule, limit),
        )
        return [observation(row) for row in rows]


def obs_access(conn, obs, account, *, review=False):
    row = conn.execute(
        """SELECT o.*,r.project_id FROM observation o JOIN analysis_run r ON o.run_id=r.id WHERE o.id=%s
           AND EXISTS(SELECT 1 FROM project_member m WHERE m.project_id=r.project_id AND m.account_id=%s
           AND (%s::text[] IS NULL OR m.role=ANY(%s)))""" + (" FOR UPDATE OF o" if review else ""),
        (obs, account["id"], REVIEW if review else None, REVIEW if review else None),
    ).fetchone()
    if not row:
        error(404, "not_found", "Observation not found", obs)
    return observation(row)


def reviews(conn, obs):
    return conn.execute(
        """SELECT e.*,a.username AS reviewer_username FROM review_event e
           JOIN account a ON a.id=e.reviewer_id WHERE e.observation_id=%s ORDER BY e.new_version""",
        (obs,),
    ).fetchall()


@router.get("/observations/{obs}")
def get_observation(obs: UUID, account: Account):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        item = obs_access(conn, obs, account)
        return {**item, "reviews": reviews(conn, obs)}


@router.post("/observations/{obs}/reviews", status_code=201)
def review_observation(obs: UUID, body: ReviewInput, account: Account):
    with connect() as conn:
        item = obs_access(conn, obs, account, review=True)
        if item["status"] == "agreed":
            error(409, "no_finding", "Equivalent measurements have no finding to adjudicate", obs)
        if body.expected_version != item["current_version"]:
            error(409, "stale_version", "Observation changed. Reload before recording a decision", obs)
        if (body.decision == "amend") != bool(body.amendments):
            error(422, "invalid_amendment", "An amendment note is required for an amend decision only", obs)
        amendments = body.amendments.model_dump(mode="json", exclude_none=True) if body.amendments else None
        if amendments and (selected := amendments.get("comparator_fact_id")):
            if selected not in {f["fact_id"] for f in item["compared_facts"] if f["role"] == "comparator"}:
                error(422, "invalid_comparator", "Choose a cited comparator fact", obs)
        prior = item["current_version"]
        status = {"confirm": "confirmed", "dismiss": "dismissed", "amend": "amended"}[body.decision]
        conn.execute("UPDATE observation SET status=%s,current_version=%s WHERE id=%s", (status, prior+1, obs))
        return conn.execute(
            """INSERT INTO review_event(id,observation_id,reviewer_id,prior_version,new_version,decision,
               amendments,reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (uuid4(), obs, account["id"], prior, prior+1, body.decision,
             Jsonb(amendments) if amendments else None, body.reason),
        ).fetchone()


@router.post("/runs/{run}/exports", status_code=202)
def create_export(run: UUID, body: ExportInput, account: Account):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        state = run_access(conn, run, account)
        if state["status"] != "completed":
            error(409, "run_unready", "Wait for a completed analysis run", run)
        items = []
        pending = 0
        for row in conn.execute("SELECT * FROM observation WHERE run_id=%s ORDER BY issue_key", (run,)):
            pending += row["status"] == "pending"
            if body.scope == "draft" or row["status"] not in ("pending", "agreed"):
                items.append({**observation(row), "reviews": reviews(conn, row["id"])})
        labels = conn.execute("""SELECT p.name AS project,r.label AS revision FROM revision r JOIN project p
                                 ON p.id=r.project_id WHERE r.id=%s""", (state["revision_id"],)).fetchone()
        approval = conn.execute("SELECT * FROM comparison_approval WHERE project_id=%s AND rule_pack_version=%s",
                                (state["project_id"], state["rule_pack_version"])).fetchone()
        snapshot = {**labels, "scope": body.scope, "run": state, "approval": approval,
                    "items": items, "pending": pending}
        row = conn.execute("""INSERT INTO report_export(id,run_id,scope,snapshot) VALUES (%s,%s,%s,%s)
                              RETURNING id,run_id,scope,status,created_at""",
                           (uuid4(), run, body.scope, Jsonb(jsonable_encoder(snapshot)))).fetchone()
        conn.execute("INSERT INTO job(id,kind,export_id) VALUES (%s,'export',%s)", (uuid4(), row["id"]))
        return row


def export_access(conn, export, account):
    row = conn.execute("""SELECT id,run_id,scope,status,created_at FROM report_export WHERE id=%s""",
                       (export,)).fetchone()
    if not row:
        error(404, "not_found", "Export not found", export)
    run_access(conn, row["run_id"], account)
    return row


@router.get("/exports/{export}")
def get_export(export: UUID, account: Account):
    with connect() as conn:
        row = export_access(conn, export, account)
        return {**row, "content_url": f"/api/v1/exports/{export}/content" if row["status"] == "completed" else None}


@router.get("/exports/{export}/content")
def download_export(export: UUID, account: Account):
    with connect() as conn:
        row = export_access(conn, export, account)
        if row["status"] != "completed":
            error(409, "export_unavailable", f'Export is {row["status"]}', export)
        content = conn.execute("SELECT content FROM report_export WHERE id=%s", (export,)).fetchone()["content"]
        engineering = conn.execute("SELECT engineering_date FROM analysis_run WHERE id=%s",
                                   (row["run_id"],)).fetchone()["engineering_date"]
        name = "engineering-checks" if engineering else "schedule-comparison"
        return Response(content, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{name}-{export}.pdf"'})
