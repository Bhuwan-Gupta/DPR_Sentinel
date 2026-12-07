"""End-to-end M4 checks using clearly labeled synthetic local PDFs."""

from hashlib import sha256
from pathlib import Path
import sys
from uuid import uuid4

import pymupdf

from sentinel.admin import issue_token, revoke_tokens
from sentinel.comparison import CORPUS, PACK
from smoke_m2 import call, upload, wait_coverage
from smoke_m3 import grant, post, wait

WIDTH = "Synthetic fixture: Minimum deck width is 3.5 m."
CHECKLIST = "Synthetic fixture: Submit an investigation, a signed schedule and a readable report."
BOQ = "Synthetic fixture: Reconcile quantities, rates, line amounts, subtotals and totals."
DATE = "2026-06-01"


def pdf_lines(lines, rotation=0):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=900, height=500)
        for index, text in enumerate(lines):
            page.insert_text((35, 65 + 28 * index), text, fontsize=11)
        page.set_rotation(rotation)
        return pdf.tobytes()


def commercial_pdf(role, records):
    # A real ruled table goes through normal PDF extraction. Blank fields stay blank.
    headings = ("Kind", "Item", "Group", "Quantity", "Unit", "Rate", "Amount", "Currency")
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=900, height=500)
        page.insert_text((30, 29), "Synthetic " + role, fontsize=14)
        rows = [headings, *records]
        for x in range(30, 831, 100):
            page.draw_line((x, 45), (x, 45 + len(rows) * 26))
        for i in range(len(rows) + 1):
            page.draw_line((30, 45 + i * 26), (830, 45 + i * 26))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                if text:
                    page.insert_text((38 + j * 100, 62 + i * 26), text, fontsize=11)
        return pdf.tobytes()


def fixtures():
    schedule = ["Synthetic signed schedule"]
    for index, width in enumerate(["3.49 m", "350 cm", "3.51 m", "3.6 m"], 1):
        carriageway = "LHS" if index != 4 else "unknown"
        schedule.append(f"Alignment: NH-1 | Carriageway: {carriageway} | Chainage: {index}+000 | "
                        f"Structure: BR-{index} | Parameter: Deck width | Value: {width}")
    boq = [
        ("item", "A", "I", "10", "m", "2", "20", "USD"),
        ("item", "B", "II", "8", "m", "", "", "USD"),
        ("item", "C", "II", "3", "m", "1", "3", "USD"),
        ("item", "C", "II", "3", "m", "1", "3", "USD"),
        ("item", "D", "I", "5", "m", "1.25", "6.25", "USD"),
        ("subtotal", "", "I", "", "", "", "26.24", "USD"),
        ("subtotal", "", "II", "", "", "", "6", "USD"),
        ("total", "", "", "", "", "", "32.25", "USD"),
    ]
    estimate = [
        ("item", "A", "I", "12", "m", "2.50", "30", "USD"),
        ("item", "B", "II", "9", "m", "1", "9", "USD"),
        ("item", "C", "II", "5", "m", "1", "5", "USD"),
        ("item", "D", "I", "400", "cm", "0.0125", "5", "USD"),
        ("subtotal", "", "I", "", "", "", "35", "USD"),
        ("subtotal", "", "II", "", "", "", "14", "USD"),
        ("total", "", "", "", "", "", "49", "USD"),
    ]
    return {"schedule": pdf_lines(schedule), "boq": commercial_pdf("BOQ", boq),
            "estimate": commercial_pdf("estimate", estimate)}


def upload_edition(project, token, name, pdf, *, status=201, effective_from="2026-01-01"):
    boundary = "m4-synthetic-" + uuid4().hex
    metadata = {"authority": "Synthetic M4 Test Authority", "edition": name, "effective_from": effective_from,
                "effective_to": "2026-12-31", "usage_rights": "Synthetic acceptance fixture"}
    fields = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                      for k, v in metadata.items())
    body = fields + (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic-rules.pdf"\r\n'
                     'Content-Type: application/pdf\r\n\r\n').encode() + pdf + f"\r\n--{boundary}--\r\n".encode()
    return call(f"/projects/{project}/regulatory/editions", status, token, method="POST", data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0]


def draft(project, curator, clause, code, specification, *, version=1, status=201):
    return post(f"/projects/{project}/regulatory/rules", curator,
                {"code": code, "version": version, "clause_ids": [clause], "severity": "Major",
                 "corrective_action": "Reconcile the cited synthetic evidence.", "specification": specification}, status)


def decision(rule, curator, action="approve", version=1, status=201):
    return post(f"/regulatory/rules/{rule['id']}/decisions", curator,
                {"decision": action, "expected_version": version, "reason": "Synthetic source reviewed for this test."}, status)


def start(revision, owner, date, request_key=None, status=202):
    return post(f"/revisions/{revision}/runs", owner,
                {"rule_pack_version": PACK, "corpus_version": CORPUS, "engineering_date": date}, status,
                headers={"Idempotency-Key": request_key or uuid4().hex})


def seed(owner, curator, reviewer, include_unreadable=False):
    project = post("/projects", owner, {"name": "Synthetic M4 engineering acceptance"})["id"]
    grant(project, owner, curator, "regulatory_curator")
    grant(project, owner, reviewer, "reviewer")
    revision = post(f"/projects/{project}/revisions", owner, {"label": "Synthetic engineering revision"})["id"]
    for role, document in fixtures().items():
        upload(revision, owner, role, f"synthetic-{role}.pdf", document)
    if include_unreadable:
        with pymupdf.open() as unreadable, pymupdf.open() as obscured:
            original = obscured.new_page(width=250, height=120)
            original.insert_text((20, 32), "Synthetic obscured inspection results", fontsize=14)
            original.draw_rect(original.rect, color=None, fill=(0, 0, 0))
            report = unreadable.new_page(width=400, height=300)
            report.insert_text((40, 35), "Synthetic report with obscured findings", fontsize=12)
            report.insert_image(pymupdf.Rect(70, 90, 320, 210), pixmap=original.get_pixmap())
            upload(revision, owner, "report", "synthetic-obscured.pdf", unreadable.tobytes())
    post(f"/revisions/{revision}/seal", owner, None, 200)
    coverage = wait_coverage(revision, owner)
    assert coverage["extracted"] == 3 and coverage["needs_review"] == int(include_unreadable)
    call(f"/projects/{project}/comparison-packs/{PACK}/approval", 200, curator, method="PUT",
         data={"reason": "Synthetic comparison approval"})
    return project, revision


def register_clause(edition, curator, label, quote, status=201):
    return post(f"/regulatory/editions/{edition}/clauses", curator,
                {"label": label, "page_index": 0, "applicability": "Synthetic acceptance scope", "quote": quote}, status)


def observations(run, token):
    prefix = f"/runs/{run['id']}/observations"
    return [*call(prefix + "?limit=100", 200, token)[0], *call(prefix + "?limit=100&status=agreed", 200, token)[0]]


def acceptance(owner, curator, reviewer, outsider, output):
    project, revision = seed(owner, curator, reviewer, include_unreadable=True)
    source = pdf_lines([WIDTH, CHECKLIST, BOQ], rotation=90)
    upload_edition(project, owner, "Fixture 2026", source, status=404)
    edition = upload_edition(project, curator, "Fixture 2026", source)
    assert edition["source_sha256"] == sha256(source).hexdigest()
    assert upload_edition(project, curator, "Fixture 2026", source)["id"] == edition["id"]
    upload_edition(project, curator, "Fixture 2026", pdf_lines([WIDTH]), status=409)
    eid = edition["id"]
    register_clause(eid, curator, "F-1", "Fabricated threshold is 4 m.", 422)
    width, checklist, boq = [register_clause(eid, curator, f"F-{i}", quote)
                            for i, quote in enumerate((WIDTH, CHECKLIST, BOQ), 1)]
    entry = call(f"/evidence/{width['id']}", 200, reviewer)[0]
    assert entry["raw_text"] == WIDTH and entry["region"] and entry["rotation"] == 90
    call(f"/evidence/{width['id']}", 404, outsider)
    content = entry["content_url"].removeprefix("/api/v1")
    call(content, 404, outsider)
    assert call(content, 206, reviewer, headers={"Range": "bytes=0-4"})[0] == b"%PDF-"

    search = f"/projects/{project}/regulatory/library"
    call(search, 404, outsider)
    exact = call(search + "?q=F-1&effective_on=" + DATE, 200, reviewer)[0]
    assert exact["clauses"][0]["id"] == width["id"] and exact["similarity_coverage"] == "complete", exact
    partial = call(search + "?q=deck+unsupportedterm", 200, reviewer)[0]
    assert partial["clauses"][0]["id"] == width["id"] and partial["similarity_coverage"] == "complete", partial
    assert call(search + "?q=F-1&edition=Fixture+2026&applicability=Synthetic+acceptance+scope",
                200, reviewer)[0]["clauses"][0]["id"] == width["id"]
    assert call(search + "?q=F-1&effective_on=2027-01-01", 200, reviewer)[0]["clauses"] == []

    geometry = {"kind": "geometry", "document_role": "schedule", "parameter": "Deck width",
                "comparator": "min", "limit": "3.5", "unit": "m", "tolerance": "0", "alignment": "NH-1",
                "station_min_m": "1000", "station_max_m": "4000"}
    draft(project, curator, str(uuid4()), "invalid-reference", geometry, status=422)
    unsupported = draft(project, curator, width["id"], "unsupported-limit", {**geometry, "limit": "9.5"})
    decision(unsupported, curator, status=422)
    decision(unsupported, curator, "reject")
    good = draft(project, curator, width["id"], "deck-width", geometry)
    draft(project, curator, width["id"], "deck-width", geometry, status=409)
    approved = decision(good, curator)
    decision(good, curator, status=409)
    decision(draft(project, curator, checklist["id"], "investigation-required",
                   {"kind": "completeness", "document_role": "investigation"}), curator)
    decision(draft(project, curator, checklist["id"], "signed-schedule",
                   {"kind": "completeness", "document_role": "schedule", "required_text": "Synthetic signed schedule"}), curator)
    decision(draft(project, curator, checklist["id"], "readable-report",
                   {"kind": "completeness", "document_role": "report"}), curator)
    decision(draft(project, curator, boq["id"], "commercial-policy",
                   {"kind": "boq", "currency": "USD", "money_places": 2, "tolerance": "0",
                    "pricing_basis": "Synthetic rates in the sealed BOQ apply to matching estimate items."}), curator)
    assert len(call(search + "?status=approved&effective_on=" + DATE, 200, reviewer)[0]["rules"]) == 5

    first = start(revision, owner, DATE, "pinned")
    assert start(revision, owner, DATE, "pinned")["id"] == first["id"]
    start(revision, owner, "2027-01-01", "pinned", 409)
    first = wait(f"/runs/{first['id']}", reviewer)
    results = observations(first, reviewer)
    by_title = {r["title"]: r for r in results if r.get("check_kind") not in (None, "geometry")}
    geo = {r["structure_key"]: r for r in results if r.get("check_kind") == "geometry"}
    assert {k: r["outcome"] for k, r in geo.items()} == {
        "BR-1": "noncompliant", "BR-2": "compliant", "BR-3": "compliant", "BR-4": "insufficient_evidence"}, geo
    violation = geo["BR-1"]
    assert violation["rule_approvals"][0]["approval_id"] == approved["id"]
    citation = next(link for link in violation["evidence_links"] if link["role"] == "requirement")
    assert citation["evidence_id"] == width["id"] and citation["source_sha256"] == edition["source_sha256"]
    assert by_title["Checklist · investigation-required"]["outcome"] == "incomplete"
    assert by_title["Checklist · signed-schedule"]["outcome"] == "complete"
    obscured = by_title["Checklist · readable-report"]
    assert obscured["outcome"] == "insufficient_evidence"
    review_anchor = next(link for link in obscured["evidence_links"] if link["role"] == "observed")
    assert call("/evidence/" + review_anchor["evidence_id"], 200, reviewer)[0]["region"] is None
    assert any(r["title"] == "Subtotal · i" and r["outcome"] == "arithmetic_mismatch" for r in results)
    assert by_title["Estimate total"]["outcome"] == "arithmetically_consistent"
    total_evidence = {link["raw_value"] for link in by_title["Estimate total"]["evidence_links"]
                      if link["role"] == "observed"}
    assert {"400", "0.0125"} <= total_evidence, total_evidence
    assert by_title["BOQ total"]["outcome"] == "insufficient_evidence"
    assert by_title["Rate reconciliation · a"]["outcome"] == "rate_mismatch"
    assert by_title["Rate reconciliation · d"]["outcome"] == "rates_agree"
    assert by_title["Quantity reconciliation · a"]["impact"]["signed_exposure"] == "4.00"
    assert by_title["Quantity reconciliation · d"]["impact"]["signed_exposure"] == "-1.25"
    assert by_title["Quantity reconciliation · b"]["impact"]["pricing_status"] == "unpriced"
    duplicate = by_title["Potential duplicate · c"]
    assert duplicate["status"] == "pending" and len(duplicate["evidence_links"]) > 3
    assert first["impact_summary"] == {"totals": {"USD": "2.75"}, "priced": 2, "unpriced": 2, "overlap": 1}

    obs = "/observations/" + violation["id"]
    review = {"decision": "confirm", "expected_version": 1,
              "reason": "Officer checked the cited synthetic requirement and recorded a ₹ reference."}
    post(obs + "/reviews", owner, review, 404)
    post(obs + "/reviews", reviewer, review)
    post(obs + "/reviews", reviewer, review, 409)
    export = post(f"/runs/{first['id']}/exports", reviewer, {"scope": "reviewed"}, 202)
    post(obs + "/reviews", reviewer, {**review, "decision": "dismiss", "expected_version": 2,
                                      "reason": "Later decision excluded from the frozen report."})
    url = wait("/exports/" + export["id"], reviewer)["content_url"].removeprefix("/api/v1")
    call(url, 404, outsider)
    pdf = call(url, 200, reviewer)[0]
    with pymupdf.open(stream=pdf, filetype="pdf") as report:
        text = " ".join(" ".join(p.get_text().split()) for p in report)
    for value in ["Engineering checks report", WIDTH, approved["id"], first["regulatory_version"], review["reason"]]:
        assert value in text, value
    assert "Later decision excluded" not in text
    draft_export = post(f"/runs/{first['id']}/exports", reviewer, {"scope": "draft"}, 202)
    draft_url = wait("/exports/" + draft_export["id"], reviewer)["content_url"].removeprefix("/api/v1")
    with pymupdf.open(stream=call(draft_url, 200, reviewer)[0], filetype="pdf") as report:
        draft_text = " ".join(" ".join(p.get_text().split()) for p in report)
    assert "USD 2.75" in draft_text and "Potential duplicate" in draft_text
    if output:
        Path(output).write_bytes(pdf)

    second_source = pdf_lines([WIDTH, "Synthetic fixture: Alternate edition for precedence test."])
    newer = upload_edition(project, curator, "Fixture alternative", second_source)
    second_clause = register_clause(newer["id"], curator, "F-1", WIDTH)
    alternate = draft(project, curator, second_clause["id"], "deck-width", geometry, version=2)
    decision(alternate, curator)
    conflicted = start(revision, owner, DATE)
    decision(alternate, curator, "retire", 2)
    after = start(revision, owner, DATE)
    expired = start(revision, owner, "2027-01-01")
    for run in [conflicted, after, expired]:
        wait(f"/runs/{run['id']}", reviewer)
    conflicted_rows = observations(conflicted, reviewer)
    reviewable = next(r for r in conflicted_rows if r.get("check_kind") == "geometry" and r["structure_key"] == "BR-1")
    assert reviewable["outcome"] == "ambiguous" and reviewable["status"] == "pending"
    assert len({l["edition_id"] for l in reviewable["evidence_links"] if l["role"] == "requirement"}) == 2
    assert after["regulatory_version"] == first["regulatory_version"] != conflicted["regulatory_version"]
    assert all(r["outcome"] == "insufficient_evidence" for r in observations(expired, reviewer) if r.get("check_kind"))
    assert call(obs, 200, reviewer)[0]["rule_approvals"][0]["approval_id"] == approved["id"]
    print("M4 API passed: verified rotated PDF quotes, local search, approval, boundary checks, checklist, BOQ, "
          "pricing, overlap, immutable runs, access, officer review, and cited export")


if __name__ == "__main__":
    users = ["smoke-m4-" + uuid4().hex for _ in range(4)]
    try:
        acceptance(*[issue_token(user) for user in users], sys.argv[1] if len(sys.argv) > 1 else None)
    finally:
        for user in users:
            revoke_tokens(user)
