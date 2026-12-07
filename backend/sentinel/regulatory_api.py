from datetime import date
from decimal import Decimal
from pathlib import PurePosixPath
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

import pymupdf
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .auth import Account
from .comparison import MISSING, UNITS, key
from .db import connect
from .evidence_api import Label, Offset, PageLimit, document_content_response, error, require_project
from .extract import normalized_box
from .regulatory_search import MAX_CANDIDATES, similarity
from .storage import InvalidPDF, store_pdf, verified_source

router = APIRouter(prefix="/api/v1")
CURATOR = ["regulatory_curator"]
Roles = Literal["schedule", "report", "drawing", "gad", "boq", "estimate", "survey", "investigation", "supporting"]
Amount = Annotated[Decimal, Field(max_digits=18, decimal_places=6, allow_inf_nan=False)]
Severity = Literal["Critical", "Major", "Minor", "Advisory"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Edition(Input):
    authority: Label
    edition: Label
    effective_from: date
    effective_to: date | None = None
    usage_rights: Label

    @model_validator(mode="after")
    def valid_dates(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("End date precedes the start date")
        return self


class Clause(Input):
    label: Label
    applicability: Label
    page_index: Annotated[int, Field(ge=0, lt=300)]
    quote: Annotated[str, Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")]
    region: tuple[float, float, float, float] | None = None


class Geometry(Input):
    kind: Literal["geometry"]
    document_role: Roles
    parameter: Label
    comparator: Literal["min", "max", "equal"]
    limit: Amount
    unit: Label
    tolerance: Annotated[Amount, Field(ge=0)]
    alignment: Label | None = None
    carriageway: Label | None = None
    structure: Label | None = None
    station_min_m: Annotated[Amount, Field(ge=0)] | None = None
    station_max_m: Annotated[Amount, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def supported_context(self):
        if self.unit not in UNITS:
            raise ValueError("Use a supported measurement unit")
        if self.document_role not in ("schedule", "report", "drawing", "gad"):
            raise ValueError("Use an engineering measurement document role")
        if self.station_min_m is not None and self.station_max_m is not None and self.station_min_m > self.station_max_m:
            raise ValueError("The start station must be at or before the end station")
        for value in (self.parameter, self.alignment, self.carriageway, self.structure):
            if value is not None and key(value) in MISSING:
                raise ValueError("Use explicit applicability values")
        return self


class Completeness(Input):
    kind: Literal["completeness"]
    document_role: Roles
    required_text: Label | None = None


class Boq(Input):
    kind: Literal["boq"]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    money_places: Annotated[int, Field(ge=0, le=4)]
    tolerance: Annotated[Amount, Field(ge=0)]
    pricing_basis: Label | None = None


class Rule(Input):
    code: Label
    version: Annotated[int, Field(ge=1, le=2147483647)]
    clause_ids: Annotated[list[UUID], Field(min_length=1, max_length=30)]
    severity: Severity
    corrective_action: Label
    specification: Annotated[Geometry | Completeness | Boq, Field(discriminator="kind")]


class Decision(Input):
    decision: Literal["approve", "reject", "retire"]
    reason: Annotated[str, Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")]
    expected_version: Literal[1, 2, 3]


def project_lock(conn, project):
    conn.execute("SELECT id FROM project WHERE id=%s FOR UPDATE", (project,)).fetchone()


def authorized_project(conn, project, account):
    require_project(conn, project, account, CURATOR)


@router.post("/projects/{project}/regulatory/editions", status_code=201)
async def register_edition(project: UUID, account: Account, request: Request):
    def authorize():
        with connect() as conn:
            authorized_project(conn, project, account)

    await run_in_threadpool(authorize)
    async with request.form(max_files=1, max_fields=5, max_part_size=4096) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            error(422, "invalid_upload", "Supply an original PDF and edition metadata", project)
        try:
            metadata = Edition.model_validate({k: v for k, v in form.items() if k != "file" and v != ""})
        except ValidationError:
            error(422, "invalid_edition", "Supply authority, edition, usage rights and valid effective dates", project)
        return await run_in_threadpool(save_edition, project, account, file, metadata)


def save_edition(project, account, file, metadata):
    filename = PurePosixPath((file.filename or "").replace(chr(92), "/")).name.strip()
    if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
        error(422, "invalid_filename", "Use a filename of 1 to 255 characters", project)
    with connect() as conn:
        authorized_project(conn, project, account)
        try:
            digest, size, pages = store_pdf(file.file)
        except InvalidPDF as exc:
            error(422, "invalid_pdf", str(exc), project)
        except OSError:
            error(503, "source_unavailable", "Local PDF storage failed verification", project)
        conn.execute("INSERT INTO source_file VALUES (%s,%s) ON CONFLICT DO NOTHING", (digest, size))
        data = metadata.model_dump()
        row = conn.execute(
            """INSERT INTO regulatory_edition(id,project_id,authority,edition,effective_from,effective_to,
               usage_rights,filename,source_sha256,pages,created_by)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (project_id,authority,edition) DO NOTHING RETURNING *""",
            (uuid4(), project, data["authority"], data["edition"], data["effective_from"], data["effective_to"],
             data["usage_rights"], filename, digest, len(pages), account["id"]),
        ).fetchone()
        if row is None:
            row = conn.execute("SELECT * FROM regulatory_edition WHERE project_id=%s AND authority=%s AND edition=%s",
                               (project, metadata.authority, metadata.edition)).fetchone()
            if row["source_sha256"] != digest or any(row[k] != v for k, v in data.items()):
                error(409, "edition_conflict", "This edition already identifies different content or metadata", project)
        return {**row, "status": "draft"}


def edition_access(conn, edition, account, roles=None):
    row = conn.execute(
        """SELECT e.*,f.byte_size FROM regulatory_edition e JOIN source_file f ON f.sha256=e.source_sha256
           WHERE e.id=%s AND EXISTS (SELECT 1 FROM project_member m WHERE m.project_id=e.project_id
               AND m.account_id=%s AND (%s::text[] IS NULL OR m.role=ANY(%s)))""",
        (edition, account["id"], roles, roles),
    ).fetchone()
    if row is None:
        error(404, "not_found", "Edition not found", edition)
    return row


@router.head("/regulatory/editions/{edition}/content", include_in_schema=False)
@router.get("/regulatory/editions/{edition}/content")
def edition_content(edition: UUID, account: Account):
    with connect() as conn:
        row = edition_access(conn, edition, account)
    return document_content_response(row, edition)


def clause_location(page, body):
    matrix, display = page.rotation_matrix, page.rect
    if body.region:
        left, top, right, bottom = body.region
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            return None
        rect = pymupdf.Rect(left * display.width, top * display.height, right * display.width,
                            bottom * display.height) * page.derotation_matrix
        candidates = [rect]
    else:
        candidates = page.search_for(body.quote)
    matches = []
    for rect in candidates:
        text = " ".join(page.get_textbox(rect).split())
        if text and text == " ".join(body.quote.split()):
            box = normalized_box(rect * matrix, display.width, display.height)
            if box:
                matches.append((text, box))
    return matches[0] if len(matches) == 1 else None


@router.post("/regulatory/editions/{edition}/clauses", status_code=201)
def register_clause(edition: UUID, body: Clause, account: Account):
    with connect() as conn:
        source = edition_access(conn, edition, account, CURATOR)
        if body.page_index >= source["pages"]:
            error(422, "invalid_page", "Page index falls outside the edition", edition)
        try:
            with pymupdf.open(verified_source(source["source_sha256"])) as pdf:
                page = pdf[body.page_index]
                location = clause_location(page, body)
                printed_label = (page.get_label() or str(body.page_index + 1)).replace("\x00", "\ufffd")
                rotation = page.rotation
        except (OSError, RuntimeError):
            error(503, "source_unavailable", "Original PDF failed verification", edition)
        if not location:
            error(422, "unverified_quote", "Provide an exact, uniquely located PDF quote or its displayed region", edition)
        text, region = location
        return conn.execute(
            """INSERT INTO regulatory_clause(id,project_id,edition_id,label,applicability,page_index,
               printed_label,rotation,raw_text,region,created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               RETURNING *""",
            (uuid4(), source["project_id"], edition, body.label, body.applicability, body.page_index,
             printed_label, rotation, text, list(region), account["id"]),
        ).fetchone()


def clause_evidence(conn, clause, account):
    row = conn.execute(
        """SELECT c.*,e.filename,e.source_sha256,e.authority,e.edition,e.effective_from,e.effective_to,e.usage_rights
           FROM regulatory_clause c JOIN regulatory_edition e ON c.edition_id=e.id
           WHERE c.id=%s AND EXISTS (SELECT 1 FROM project_member m
                                   WHERE m.project_id=c.project_id AND m.account_id=%s)""",
        (clause, account["id"]),
    ).fetchone()
    if row:
        return {**row, "document_id": row["edition_id"], "kind": "clause", "method": "pdf_text",
                "content_url": f"/api/v1/regulatory/editions/{row['edition_id']}/content", "facts": []}
    return None


@router.post("/projects/{project}/regulatory/rules", status_code=201)
def draft_rule(project: UUID, body: Rule, account: Account):
    with connect() as conn:
        authorized_project(conn, project, account)
        clauses = conn.execute(
            "SELECT id FROM regulatory_clause WHERE project_id=%s AND id=ANY(%s)", (project, body.clause_ids),
        ).fetchall()
        if len(clauses) != len(body.clause_ids):
            error(422, "invalid_clauses", "Supply distinct verified clauses in this project", project)
        specification = body.model_dump(mode="json", exclude={"clause_ids", "code", "version"})
        row = conn.execute(
            """INSERT INTO regulatory_rule(id,project_id,code,version,specification,created_by)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (project_id,code,version) DO NOTHING RETURNING *""",
            (uuid4(), project, key(body.code), body.version, Jsonb(specification), account["id"]),
        ).fetchone()
        if not row:
            error(409, "rule_version_exists", "Use a new version for a changed rule", project)
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO regulatory_rule_clause VALUES (%s,%s,%s)",
                            [(project, row["id"], clause) for clause in body.clause_ids])
        return {**row, "clause_ids": body.clause_ids, "status": "draft", "decision_version": 1}


def rule_clauses(conn, rule):
    return conn.execute(
        """SELECT c.id,c.label,c.page_index,c.printed_label,c.raw_text,c.region,c.applicability,
                  e.id AS edition_id,e.authority,e.edition,e.effective_from,e.effective_to,e.usage_rights,
                  e.filename,e.source_sha256
           FROM regulatory_rule_clause rc JOIN regulatory_clause c ON c.id=rc.clause_id
           JOIN regulatory_edition e ON e.id=c.edition_id WHERE rc.rule_id=%s ORDER BY c.id""",
        (rule,),
    ).fetchall()


@router.post("/regulatory/rules/{rule}/decisions", status_code=201)
def decide(rule: UUID, body: Decision, account: Account):
    with connect() as conn:
        record = conn.execute(
            """SELECT r.* FROM regulatory_rule r WHERE r.id=%s AND EXISTS (SELECT 1 FROM project_member m
               WHERE m.project_id=r.project_id AND m.account_id=%s AND m.role='regulatory_curator')""",
            (rule, account["id"]),
        ).fetchone()
        if not record:
            error(404, "not_found", "Rule not found", rule)
        project = record["project_id"]
        project_lock(conn, project)
        prior = conn.execute("SELECT * FROM regulatory_decision WHERE rule_id=%s ORDER BY version DESC LIMIT 1",
                             (rule,)).fetchone()
        version = prior["version"] if prior else 1
        if version != body.expected_version:
            error(409, "stale_version", "Reload the rule before deciding", rule)
        if (prior is None and body.decision == "retire") or (
            prior is not None and (prior["decision"] != "approve" or body.decision != "retire")
        ):
            error(409, "invalid_transition", "Decide a draft or retire an approved rule", rule)
        if body.decision == "approve":
            clauses = rule_clauses(conn, rule)
            editions = {}
            for clause in clauses:
                authority = key(clause["authority"])
                if editions.setdefault(authority, clause["edition_id"]) != clause["edition_id"]:
                    error(422, "conflicting_editions", "A rule must cite one edition per authority", rule)
            end = min((c["effective_to"] for c in clauses if c["effective_to"]), default=date.max)
            if max(c["effective_from"] for c in clauses) > end:
                error(422, "incompatible_editions", "The required editions have no common effective date", rule)
            try:
                for digest in {c["source_sha256"] for c in clauses}:
                    verified_source(digest)
            except OSError:
                error(503, "source_unavailable", "A requirement PDF failed verification", rule)
            spec = record["specification"]["specification"]
            if spec["kind"] == "geometry":
                limit = re.compile(r"(?<![\w.,])([+-]?\d+(?:\.\d+)?)\s*" + re.escape(spec["unit"]) + r"(?!\w)")
                if not any(Decimal(m[1]) == Decimal(spec["limit"])
                           for clause in clauses for m in limit.finditer(clause["raw_text"])):
                    error(422, "unsupported_limit", "The threshold and unit must appear together in a cited PDF passage", rule)
        return conn.execute(
            """INSERT INTO regulatory_decision(id,project_id,rule_id,version,decision,reason,reviewer_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (uuid4(), project, rule, version + 1, body.decision, body.reason, account["id"]),
        ).fetchone()


@router.get("/projects/{project}/regulatory/library")
def library(project: UUID, account: Account, status: Literal["draft", "approved", "rejected", "retired"] | None = None,
            authority: Label | None = None, edition: Label | None = None, applicability: Label | None = None,
            effective_on: date | None = None, q: Label | None = None,
            limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        require_project(conn, project, account)
        editions = conn.execute(
            """SELECT * FROM regulatory_edition WHERE project_id=%s AND (%s::text IS NULL OR lower(authority)=lower(%s))
               AND (%s::text IS NULL OR lower(edition)=lower(%s))
               AND (%s::date IS NULL OR (%s>=effective_from AND (effective_to IS NULL OR %s<=effective_to)))
               ORDER BY authority,edition,id LIMIT %s OFFSET %s""",
            (project, authority, authority, edition, edition, effective_on, effective_on, effective_on, limit, offset),
        ).fetchall()
        clauses, similarity_coverage = search_clauses(conn, project, authority, edition, applicability,
                                                       effective_on, q, limit, offset)
        rules = conn.execute(
            """WITH scoped AS (
               SELECT r.*, COALESCE(d.version,1) AS decision_version,
                   CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected'
                        WHEN 'retire' THEN 'retired' ELSE 'draft' END AS status
               FROM regulatory_rule r LEFT JOIN LATERAL (
                   SELECT version,decision FROM regulatory_decision WHERE rule_id=r.id ORDER BY version DESC LIMIT 1
               ) d ON true WHERE r.project_id=%s
               AND ((%s::text IS NULL AND %s::text IS NULL AND %s::text IS NULL) OR EXISTS (
                   SELECT 1 FROM regulatory_rule_clause rc JOIN regulatory_clause c ON c.id=rc.clause_id
                   JOIN regulatory_edition e ON e.id=c.edition_id WHERE rc.rule_id=r.id
                   AND (%s::text IS NULL OR lower(e.authority)=lower(%s))
                   AND (%s::text IS NULL OR lower(e.edition)=lower(%s))
                   AND (%s::text IS NULL OR lower(c.applicability)=lower(%s))))
               AND (%s::date IS NULL OR NOT EXISTS (
                   SELECT 1 FROM regulatory_rule_clause rc JOIN regulatory_clause c ON c.id=rc.clause_id
                   JOIN regulatory_edition e ON e.id=c.edition_id WHERE rc.rule_id=r.id AND
                       (%s<e.effective_from OR %s>e.effective_to)))
               ) SELECT * FROM scoped WHERE (%s::text IS NULL OR status=%s)
               ORDER BY code,version DESC,id LIMIT %s OFFSET %s""",
            (project, authority, edition, applicability, authority, authority, edition, edition, applicability,
             applicability, effective_on, effective_on, effective_on, status, status, limit, offset),
        ).fetchall()
        for rule in rules:
            rule["clauses"] = rule_clauses(conn, rule["id"])
            rule["decisions"] = conn.execute("SELECT * FROM regulatory_decision WHERE rule_id=%s ORDER BY version",
                                             (rule["id"],)).fetchall()
        can_curate = conn.execute(
            """SELECT 1 FROM project_member WHERE project_id=%s AND account_id=%s AND role='regulatory_curator'""",
            (project, account["id"]),
        ).fetchone() is not None
        return {"editions": editions, "clauses": clauses, "rules": rules, "similarity_coverage": similarity_coverage,
                "can_curate": can_curate}


def search_clauses(conn, project, authority, edition, applicability, effective_on, query, limit, offset):
    statement = """SELECT c.*,e.authority,e.edition,e.filename,e.source_sha256
        FROM regulatory_clause c JOIN regulatory_edition e ON e.id=c.edition_id
        WHERE c.project_id=%s AND (%s::text IS NULL OR lower(e.authority)=lower(%s))
        AND (%s::text IS NULL OR lower(e.edition)=lower(%s))
        AND (%s::text IS NULL OR lower(c.applicability)=lower(%s))
        AND (%s::date IS NULL OR (%s>=e.effective_from AND (e.effective_to IS NULL OR %s<=e.effective_to)))"""
    params = (project, authority, authority, edition, edition, applicability, applicability,
              effective_on, effective_on, effective_on)
    if not query:
        rows = conn.execute(statement + " ORDER BY e.authority,e.edition,c.page_index,c.id LIMIT %s OFFSET %s",
                            (*params, limit, offset)).fetchall()
        return rows, None
    match = """(lower(c.label)=lower(%s) OR
        to_tsvector('simple',c.label || ' ' || c.applicability || ' ' || c.raw_text) @@ plainto_tsquery('simple',%s))"""
    exact_params = (*params, query, query)
    exact = conn.execute(statement + " AND " + match +
                         """ ORDER BY (lower(c.label)=lower(%s)) DESC,e.authority,e.edition,c.page_index,c.id
                         LIMIT %s OFFSET %s""", (*exact_params, query, limit, offset)).fetchall()
    if len(exact) == limit:
        return exact, "lexical"
    pool = conn.execute(statement.replace("SELECT c.*", f"SELECT {match} AS exact,c.*") + " ORDER BY c.id LIMIT %s",
                        (query, query, *params, MAX_CANDIDATES + 1)).fetchall()
    count = conn.execute("SELECT count(*) AS n FROM (" + statement + " AND " + match + ") matches",
                         exact_params).fetchone()["n"]
    ranked, coverage = similarity(project, query, pool)
    candidates = {str(c["id"]): c for c in pool if not c.pop("exact")}
    supplement = [candidates[i] for i in ranked if i in candidates]
    begin = max(offset - count, 0)
    return exact + supplement[begin:begin + limit - len(exact)], coverage
