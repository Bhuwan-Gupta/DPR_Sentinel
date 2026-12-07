from decimal import Decimal
from hashlib import sha256
import json
import re
from pathlib import PurePosixPath
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .auth import Account
from .db import connect
from .extract import PARSER_VERSION, SCOPED_PARSER_VERSION, UNITS, insert_anchor, insert_fact_version
from .storage import MAX_REVISION_PDF_BYTES, InvalidPDF, manifest_entries, store_pdf, verified_source

router = APIRouter(prefix="/api/v1")
SUBMIT = ["owner", "analyst"]
REVIEW = ["reviewer"]
DocumentRole = Literal[
    "schedule", "report", "drawing", "gad", "boq", "estimate", "survey", "investigation", "supporting"
]
document_role = TypeAdapter(DocumentRole)
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$")]
PageLimit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


class RevisionInput(BaseModel):
    label: Label
    parent_revision_id: UUID | None = None


class Correction(BaseModel):
    expected_version: Annotated[int, Field(ge=1)]
    raw_value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500,
                                               pattern=r"^[^\x00]+$")]
    normalized_value: Annotated[Decimal, Field(max_digits=27, decimal_places=9, allow_inf_nan=False)]
    unit: str
    evidence_ids: Annotated[list[UUID], Field(min_length=1, max_length=30)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000,
                                            pattern=r"^[^\x00]+$")]


def error(status, code, detail, resource):
    raise HTTPException(status, {"code": code, "detail": detail, "resource": str(resource)})


def require_project(conn, project, account, roles=None):
    if not conn.execute(
        """SELECT 1 FROM project_member WHERE project_id = %s AND account_id = %s
           AND (%s::text[] IS NULL OR role = ANY(%s))""", (project, account["id"], roles, roles),
    ).fetchone():
        error(404, "not_found", "Resource not found", project)


def require_revision(conn, revision, account, *, roles=None, lock=False):
    suffix = " FOR UPDATE OF r" if lock else ""
    row = conn.execute(
        """SELECT r.* FROM revision r WHERE r.id = %s AND EXISTS
           (SELECT 1 FROM project_member m WHERE m.project_id = r.project_id AND m.account_id = %s
            AND (%s::text[] IS NULL OR m.role = ANY(%s)))""" + suffix,
        (revision, account["id"], roles, roles),
    ).fetchone()
    if row is None:
        error(404, "not_found", "Revision not found", revision)
    return row


def require_document(conn, document, account):
    row = conn.execute(
        """SELECT d.*, s.byte_size FROM revision_document d JOIN source_file s ON s.sha256 = d.source_sha256
           JOIN revision r ON r.id = d.revision_id
           WHERE d.id = %s AND EXISTS (SELECT 1 FROM project_member m
               WHERE m.project_id = r.project_id AND m.account_id = %s)""",
        (document, account["id"]),
    ).fetchone()
    if row is None:
        error(404, "not_found", "Document not found", document)
    return row


def revision_status(conn, revision):
    coverage = conn.execute(
        """SELECT count(DISTINCT d.id) AS documents, count(p.page_index) AS pages,
           count(*) FILTER (WHERE p.status = 'pending') AS pending,
           count(*) FILTER (WHERE p.status = 'extracted') AS extracted,
           count(*) FILTER (WHERE p.status = 'needs_review') AS needs_review,
           count(*) FILTER (WHERE p.status = 'failed') AS failed
           FROM revision_document d LEFT JOIN page p ON p.document_id = d.id WHERE d.revision_id = %s""",
        (revision["id"],),
    ).fetchone()
    return {**revision, "coverage": coverage}


@router.post("/projects/{project}/revisions", status_code=201)
def create_revision(project: UUID, body: RevisionInput, account: Account):
    with connect() as conn:
        require_project(conn, project, account, SUBMIT)
        if body.parent_revision_id:
            parent = require_revision(conn, body.parent_revision_id, account)
            if parent["project_id"] != project:
                error(404, "not_found", "Parent revision not found", body.parent_revision_id)
            if not parent["sealed_at"]:
                error(409, "parent_unsealed", "Seal the parent revision first", body.parent_revision_id)
        return conn.execute(
            "INSERT INTO revision (id, project_id, parent_revision_id, label) VALUES (%s, %s, %s, %s) RETURNING *",
            (uuid4(), project, body.parent_revision_id, body.label),
        ).fetchone()


@router.get("/projects/{project}/revisions")
def list_revisions(project: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_project(conn, project, account)
        return conn.execute(
            """SELECT * FROM revision WHERE project_id = %s ORDER BY created_at DESC, id LIMIT %s OFFSET %s""",
            (project, limit, offset),
        ).fetchall()


@router.get("/revisions/{revision}")
def read_revision(revision: UUID, account: Account):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return revision_status(conn, require_revision(conn, revision, account))


@router.get("/revisions/{revision}/documents")
def list_documents(revision: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_revision(conn, revision, account)
        return conn.execute(
            """SELECT d.*, s.byte_size FROM revision_document d JOIN source_file s ON s.sha256 = d.source_sha256
               WHERE revision_id = %s ORDER BY role, filename, id LIMIT %s OFFSET %s""",
            (revision, limit, offset),
        ).fetchall()


def require_draft(conn, revision, account, *, lock=False):
    row = require_revision(conn, revision, account, roles=SUBMIT, lock=lock)
    if row["sealed_at"]:
        error(409, "revision_sealed", "The manifest is immutable", revision)


def authorize_upload(revision, account):
    with connect() as conn:
        require_draft(conn, revision, account)


@router.post("/revisions/{revision}/documents", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["role", "file"], "properties": {
            "role": document_role.json_schema(), "file": {"type": "string", "format": "binary"},
            "source_pages": {"type": "string", "description": "Optional comma-separated physical page numbers, starting at 1"},
        },
    }}}},
})
async def upload_document(revision: UUID, account: Account, request: Request):
    await run_in_threadpool(authorize_upload, revision, account)
    async with request.form(max_files=1, max_fields=2, max_part_size=4096) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            error(422, "invalid_upload", "Supply one PDF file and its document role", revision)
        try:
            role = document_role.validate_python(form.get("role"))
        except ValidationError:
            error(422, "invalid_role", "Supply a supported document role", revision)
        selection = form.get("source_pages", "")
        numbers = None
        if selection:
            if not isinstance(selection, str) or not re.fullmatch(r"\s*[1-9][0-9]{0,2}(?:\s*,\s*[1-9][0-9]{0,2})*\s*", selection):
                error(422, "invalid_pages", "Enter physical PDF page numbers separated by commas", revision)
            numbers = sorted({int(value) for value in selection.split(",")})
        return await run_in_threadpool(save_document, revision, account, role, file, numbers)


def save_document(revision, account, role, file, source_pages=None):
    with connect() as conn:
        require_draft(conn, revision, account, lock=True)
        filename = PurePosixPath((file.filename or "").replace(chr(92), "/")).name.strip()
        if not filename or len(filename) > 255 or any(ord(char) < 32 for char in filename):
            error(422, "invalid_filename", "Use a filename of 1 to 255 characters", revision)
        try:
            checksum, size, pages = store_pdf(file.file, MAX_REVISION_PDF_BYTES, source_pages)
        except InvalidPDF as exc:
            error(422, "invalid_pdf", str(exc), revision)
        except OSError:
            error(503, "source_unavailable", "Local source storage is unavailable or failed verification", revision)
        conn.execute("INSERT INTO source_file VALUES (%s, %s) ON CONFLICT DO NOTHING", (checksum, size))
        existing = conn.execute(
            """SELECT * FROM revision_document WHERE revision_id = %s AND role = %s AND source_sha256 = %s""",
            (revision, role, checksum),
        ).fetchone()
        if existing:
            if existing["source_pages"] != source_pages:
                error(409, "page_scope_conflict", "This file already has a different page selection in this revision", revision)
            return {**existing, "byte_size": size, "pages": len(pages)}
        document = conn.execute(
            """INSERT INTO revision_document (id, revision_id, source_sha256, filename, role, source_pages)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""", (uuid4(), revision, checksum, filename, role, source_pages),
        ).fetchone()
        indices = [n - 1 for n in source_pages] if source_pages else range(len(pages))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO page (document_id, page_index, printed_label, rotation) VALUES (%s, %s, %s, %s)",
                [(document["id"], index, label, rotation) for index, (label, rotation) in zip(indices, pages, strict=True)],
            )
        for index in indices:
            insert_anchor(conn, document, index)
        return {**document, "byte_size": size, "pages": len(pages)}


@router.post("/revisions/{revision}/seal")
def seal_revision(revision: UUID, account: Account):
    with connect() as conn:
        row = require_revision(conn, revision, account, roles=SUBMIT, lock=True)
        if row["sealed_at"]:
            return revision_status(conn, row)
        documents = conn.execute(
            """SELECT id, source_sha256, filename, role, source_pages FROM revision_document WHERE revision_id = %s
               ORDER BY role, source_sha256""", (revision,),
        ).fetchall()
        if not documents:
            error(422, "empty_manifest", "Upload at least one PDF before sealing", revision)
        manifest = manifest_entries(documents)
        parser = SCOPED_PARSER_VERSION if any(doc["source_pages"] for doc in documents) else PARSER_VERSION
        checksum = sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        row = conn.execute(
            """UPDATE revision SET sealed_at = now(), manifest_sha256 = %s, parser_version = %s
               WHERE id = %s RETURNING *""", (checksum, parser, revision),
        ).fetchone()
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO job (id, kind, document_id) VALUES (%s, 'extract_document', %s)",
                [(uuid4(), document["id"]) for document in documents],
            )
        return revision_status(conn, row)


@router.get("/documents/{document}/pages")
def list_pages(document: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_document(conn, document, account)
        return conn.execute(
            """SELECT p.*, a.id AS evidence_id FROM page p JOIN evidence_anchor a
               ON a.document_id = p.document_id AND a.page_index = p.page_index AND a.kind = 'page'
               WHERE p.document_id = %s ORDER BY p.page_index LIMIT %s OFFSET %s""",
            (document, limit, offset),
        ).fetchall()


@router.get("/revisions/{revision}/review-pages")
def review_pages(revision: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_revision(conn, revision, account)
        return conn.execute(
            """SELECT p.*, d.filename, d.role, a.id AS evidence_id
               FROM revision_document d JOIN page p ON p.document_id = d.id
               JOIN evidence_anchor a ON a.document_id = p.document_id
                   AND a.page_index = p.page_index AND a.kind = 'page'
               WHERE d.revision_id = %s AND p.status IN ('needs_review', 'failed')
               ORDER BY d.role, d.filename, d.id, p.page_index LIMIT %s OFFSET %s""",
            (revision, limit, offset),
        ).fetchall()


@router.get("/documents/{document}/pages/{index}/evidence")
def list_evidence(document: UUID, index: Annotated[int, Path(ge=0)], account: Account,
                  limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        require_document(conn, document, account)
        if not conn.execute("SELECT 1 FROM page WHERE document_id = %s AND page_index = %s",
                            (document, index)).fetchone():
            error(404, "not_found", "Page not found", document)
        return conn.execute(
            """SELECT * FROM evidence_anchor WHERE document_id = %s AND page_index = %s AND kind <> 'page'
               ORDER BY CASE WHEN kind = 'table_cell' THEN 0 ELSE 1 END, region[2], region[1], id
               LIMIT %s OFFSET %s""", (document, index, limit, offset),
        ).fetchall()


@router.get("/evidence/{anchor}")
def read_evidence(anchor: UUID, account: Account):
    with connect() as conn:
        row = conn.execute(
            """SELECT a.*, p.printed_label, p.rotation, p.status, p.issue, d.filename, d.source_sha256
               FROM evidence_anchor a JOIN page p USING (document_id, page_index)
               JOIN revision_document d ON d.id = a.document_id JOIN revision r ON r.id = a.revision_id
               WHERE a.id = %s AND EXISTS
               (SELECT 1 FROM project_member WHERE project_id = r.project_id AND account_id = %s)""",
            (anchor, account["id"]),
        ).fetchone()
        if row is None:
            from .regulatory_api import clause_evidence

            if clause := clause_evidence(conn, anchor, account):
                return clause
            error(404, "not_found", "Evidence not found", anchor)
        facts = conn.execute(
            """SELECT f.id, f.current_version FROM fact_evidence e JOIN extraction_fact f ON f.id = e.fact_id
               WHERE e.evidence_id = %s AND e.version = f.current_version ORDER BY f.id""", (anchor,),
        ).fetchall()
        return {**row, "content_url": f"/api/v1/documents/{row['document_id']}/content", "facts": facts}


@router.head("/documents/{document}/content", include_in_schema=False)
@router.get("/documents/{document}/content")
def document_content(document: UUID, account: Account):
    with connect() as conn:
        row = require_document(conn, document, account)
    return document_content_response(row, document)


def document_content_response(row, document):
    try:
        path = verified_source(row["source_sha256"])
        stat = path.stat()
        if stat.st_size != row["byte_size"]:
            raise OSError("Source size mismatch")
    except OSError:
        error(503, "source_unavailable", "Original PDF is unavailable or failed verification", document)
    return FileResponse(
        path, stat_result=stat, filename=row["filename"], content_disposition_type="inline",
        media_type="application/pdf", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "ETag": f'"{row["source_sha256"]}"',
        },
    )


def require_fact(conn, fact, account, *, correction=False):
    roles = REVIEW if correction else None
    lock = " FOR UPDATE OF f" if correction else ""
    row = conn.execute(
        """SELECT f.* FROM extraction_fact f JOIN revision r ON r.id = f.revision_id
           WHERE f.id = %s AND EXISTS
           (SELECT 1 FROM project_member m WHERE m.project_id = r.project_id AND m.account_id = %s
            AND (%s::text[] IS NULL OR m.role = ANY(%s)))""" + lock,
        (fact, account["id"], roles, roles),
    ).fetchone()
    if row is None:
        error(404, "not_found", "Fact not found", fact)
    return row


@router.post("/facts/{fact}/corrections", status_code=201)
def correct_fact(fact: UUID, body: Correction, account: Account):
    with connect() as conn:
        row = require_fact(conn, fact, account, correction=True)
        prior = row["current_version"]
        if prior != body.expected_version:
            error(409, "stale_version", "Reload the current fact before correcting it", fact)
        if body.unit not in UNITS:
            error(422, "invalid_unit", "An explicit supported measurement unit is required", fact)
        if len(set(body.evidence_ids)) != len(body.evidence_ids):
            error(422, "duplicate_evidence", "Provide distinct evidence IDs", fact)
        revision = row["revision_id"]
        found = conn.execute(
            "SELECT count(*) AS count FROM evidence_anchor WHERE revision_id = %s AND id = ANY(%s)",
            (revision, body.evidence_ids),
        ).fetchone()["count"]
        if found != len(body.evidence_ids):
            error(422, "invalid_evidence", "All cited evidence must belong to the fact revision", fact)
        successor = insert_fact_version(
            conn, revision, fact, prior + 1, body.raw_value, body.normalized_value, body.unit, body.evidence_ids,
        )
        event = conn.execute(
            """INSERT INTO correction_event (id, fact_id, prior_version, new_version, reviewer_id, reason)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
            (uuid4(), fact, prior, prior + 1, account["id"], body.reason),
        ).fetchone()
        conn.execute("UPDATE extraction_fact SET current_version = %s WHERE id = %s", (prior + 1, fact))
        return {"fact": successor, "event": event}


@router.get("/facts/{fact}/history")
def fact_history(fact: UUID, account: Account, limit: PageLimit = 50, offset: Offset = 0):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        row = require_fact(conn, fact, account)
        versions = conn.execute(
            """SELECT v.*, v.normalized_value::text AS normalized_value,
               ARRAY(SELECT evidence_id FROM fact_evidence e WHERE e.fact_id = v.fact_id AND e.version = v.version
                     ORDER BY evidence_id) AS evidence_ids
               FROM fact_version v WHERE v.fact_id = %s ORDER BY v.version LIMIT %s OFFSET %s""",
            (fact, limit, offset),
        ).fetchall()
        events = conn.execute(
            """SELECT * FROM correction_event WHERE fact_id = %s AND new_version = ANY(%s) ORDER BY new_version""",
            (fact, [version["version"] for version in versions]),
        ).fetchall()
    return {**row, "versions": versions, "events": events}
