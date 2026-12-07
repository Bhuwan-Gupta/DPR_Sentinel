"""End-to-end acceptance through real PDF extraction, worker, API and ReportLab."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic, sleep
from uuid import uuid4

import pymupdf

from sentinel.admin import issue_token, revoke_tokens
from sentinel.comparison import CORPUS, PACK
from sentinel.storage import source_path
from smoke_m2 import call, upload, wait_coverage


def fixture(role):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=720, height=370)
        page.insert_text((28, 35), "Synthetic " + role.title() + " - bridge dimensions", fontsize=18)
        rows = [("BR-1", "1+000", "8.0 m"), ("BR-2", "2+000", "120 cm"), ("BR-3", "3+000", "15 m")]
        if role == "schedule":
            headings = ("Alignment", "Carriageway", "Chainage", "Structure ID", "Parameter", "Value")
            cols = [24, 126, 236, 344, 456, 565, 670]
            records = [headings, *(("NH-1", "LHS", ch, bridge, "Deck width", width) for bridge, ch, width in rows)]
            for x in cols:
                page.draw_line((x, 55), (x, 55 + len(records)*36))
            for i in range(len(records)+1):
                page.draw_line((cols[0], 55+i*36), (cols[-1], 55+i*36))
            for i, values in enumerate(records):
                for x, value in zip(cols[:-1], values, strict=True):
                    page.insert_text((x+6, 79+i*36), value, fontsize=11)
        else:
            for i, (bridge, ch, width) in enumerate([
                ("BR-1", "1000 m", "9 m"), ("BR-2", "2 km", "1.20 m"),
                ("BR-3", "3+000", "17 m"), ("BR-3", "3 km", "16 m"),
            ]):
                text = f"Structure: {bridge} | Alignment: NH-1 | Carriageway: LHS | Chainage: {ch} | Parameter: Deck width | Value: {width}"
                page.insert_text((28, 75+i*45), text, fontsize=10)
        return pdf.tobytes()


def wait(path, token):
    deadline = monotonic() + 90
    while monotonic() < deadline:
        row = call(path, 200, token)[0]
        if row["status"] == "completed":
            return row
        assert row["status"] != "failed", row.get("errors")
        sleep(0.3)
    raise AssertionError(f"Timed out waiting for {path}")


def post(path, token, data, expected=201, **kwargs):
    return call(path, expected, token, method="POST", data=data, **kwargs)[0]


def grant(project, owner, token, role):
    user = call("/auth/me", 200, token)[0]["id"]
    call(f"/projects/{project}/members/{user}", 204, owner, method="PUT", data={"role": role})


def seed(owner):
    project = post("/projects", owner, {"name": "Synthetic M3 acceptance"})["id"]
    revision = post(f"/projects/{project}/revisions", owner, {"label": "Synthetic schedule and reference"})["id"]
    for role in ("schedule", "drawing"):
        upload(revision, owner, role, f"synthetic-{role}.pdf", fixture(role))
    post(f"/revisions/{revision}/seal", owner, None, 200)
    assert wait_coverage(revision, owner)["extracted"] == 2
    return project, revision


def test_m3(sample_path=None):
    users = ["smoke-m3-" + uuid4().hex for _ in range(4)]
    try:
        owner, reviewer, curator, outsider = [issue_token(user) for user in users]
        project, revision = seed(owner)
        grant(project, owner, reviewer, "reviewer")
        grant(project, owner, curator, "regulatory_curator")
        approval = f"/projects/{project}/comparison-packs/{PACK}/approval"
        pins = {"rule_pack_version": PACK, "corpus_version": CORPUS}
        runs = f"/revisions/{revision}/runs"
        def launch(key, expected=202, token=owner, body=pins):
            return post(runs, token, body, expected, headers={"Idempotency-Key": key})
        launch("missing-approval", 409)
        for token, code in ((owner, 404), (curator, 200)):
            call(approval, code, token, method="PUT", data={"reason":"Synthetic exact unit comparison approved"})
        launch("wrong-role", 404, reviewer)
        launch("other-project", 404, outsider)
        launch("bad-pins", 422, body={**pins, "rule_pack_version":"unknown"})
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(launch, ["first", "first"])
        assert a["id"] == b["id"]
        launch("first", 409, body={**pins, "corpus_version":"other"})
        path = "/runs/" + a["id"]
        state = wait(path, reviewer)
        assert any(r["id"] == a["id"] for r in call(runs, 200, reviewer)[0])
        call(runs, 404, outsider)
        assert state["counts"] == {"equivalent":1, "ambiguous":1, "mismatch":1}, state
        assert not state["errors"]
        listed = call(path+"/observations", 200, reviewer)[0]
        for field in ("alignment", "rule"):
            call(path+f"/observations?{field}=%00", 422, reviewer)
        assert len(listed) == 2 and all(row["status"] == "pending" for row in listed)
        page = call(path+"/observations?limit=1", 200, reviewer)[0]
        assert call(path+"/observations?limit=1&cursor="+page[0]["id"], 200, reviewer)[0] == listed[1:]
        mismatch = next(row for row in listed if row["outcome"] == "mismatch")
        ambiguous = next(row for row in listed if row["outcome"] == "ambiguous")
        agreed, = call(path+"/observations?status=agreed", 200, reviewer)[0]
        assert agreed["observed_value"] == "120 cm" and agreed["comparator_value"] == "1.20 m"
        assert (mismatch["observed_value"], mismatch["comparator_value"]) == ("8.0 m", "9 m")
        assert ambiguous["comparator_value"] is None and len(ambiguous["compared_facts"]) == 3
        for row in [mismatch, ambiguous, agreed]:
            for link in row["evidence_links"]:
                anchor = call("/evidence/"+link["evidence_id"], 200, reviewer)[0]
                assert anchor["region"] and anchor["source_sha256"] == link["source_sha256"]
                assert anchor["revision_id"] == revision and anchor["raw_text"] == link["raw_value"]
        obs = "/observations/" + mismatch["id"]
        other = "/observations/" + ambiguous["id"]
        decision = {"expected_version":1, "decision":"confirm", "reason":"Officer checked both source widths"}
        for token in (owner, outsider):
            post(obs+"/reviews", token, decision, 404)
        post(obs+"/reviews", reviewer, {**decision, "reason":" "}, 422)
        post(obs+"/reviews", reviewer, decision)
        post(obs+"/reviews", reviewer, decision, 409)
        amend = {**decision, "decision":"amend", "reason":"Inspected drawing alternatives",
                 "amendments":{"note":"Use the officer-selected comparator", "comparator_fact_id":str(uuid4())}}
        post(other+"/reviews", reviewer, amend, 422)
        amend["amendments"]["comparator_fact_id"] = ambiguous["compared_facts"][1]["fact_id"]
        post(other+"/reviews", reviewer, amend)
        fact = next(f for f in mismatch["compared_facts"] if f["role"]=="observed")
        post("/facts/"+fact["fact_id"]+"/corrections", reviewer, {
            "expected_version":1, "reason":"Synthetic snapshot isolation test", "normalized_value":"9",
            "raw_value":"9 m", "unit":"m", "evidence_ids":fact["evidence_ids"]})
        next_run = launch("after-correction")
        assert wait("/runs/"+next_run["id"], reviewer)["counts"] == {"equivalent":2,"ambiguous":1}
        assert call(obs, 200, reviewer)[0]["observed_value"] == "8.0 m"
        export = post(path+"/exports", reviewer, {"scope":"reviewed"}, 202)
        post(obs+"/reviews", reviewer, {**decision, "expected_version":2, "decision":"dismiss",
                                       "reason":"Later decision outside the export snapshot"})
        target = "/exports/"+export["id"]
        url = wait(target, reviewer)["content_url"].removeprefix("/api/v1")
        for resource in [path, path+"/observations", obs, target, url]:
            call(resource, 404, outsider)
            call(resource, 401)
        pdf = call(url, 200, reviewer)[0]
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            text = "\n".join(p.get_text() for p in document)
            for term in ["Synthetic M3 acceptance", "Measurement mismatch", "Officer checked both source widths",
                         "Officer-selected comparator fact", "8.0 m", "9 m", fact["evidence_ids"][0]]:
                assert term in text, term
            assert "Later decision" not in text and "Equivalent measurements" not in text
            assert all(p.get_pixmap(matrix=pymupdf.Matrix(0.5,0.5)).samples for p in document)
        assert call(url, 200, reviewer)[0] == pdf
        if sample_path:
            Path(sample_path).write_bytes(pdf)
        draft = post("/runs/"+next_run["id"]+"/exports", reviewer, {"scope":"draft"}, 202)
        draft_url = wait("/exports/"+draft["id"], reviewer)["content_url"].removeprefix("/api/v1")
        with pymupdf.open(stream=call(draft_url, 200, reviewer)[0], filetype="pdf") as doc:
            text = "\n".join(p.get_text() for p in doc)
            assert "PENDING" in text and "Equivalent measurements" in text
        partial = post(f"/projects/{project}/revisions", owner, {"label":"Synthetic coverage and failure control"})["id"]
        runs = f"/revisions/{partial}/runs"
        launch("draft", 409)
        # A unique synthetic file isolates the integrity check from every other fixture.
        with pymupdf.open(stream=fixture("schedule"), filetype="pdf") as doc:
            doc.new_page()
            original = doc.tobytes() + b"\n% " + uuid4().hex.encode()
        source = upload(partial, owner, "schedule", "synthetic-partial.pdf", original)
        post(f"/revisions/{partial}/seal", owner, None, 200)
        assert wait_coverage(partial, owner)["needs_review"] == 1
        partial_run = launch("partial")["id"]
        partial_state = wait("/runs/"+partial_run, reviewer)
        assert partial_state["counts"] == {"insufficient_evidence":3}
        assert {e["code"] for e in partial_state["errors"]} == {"no_reference_rows","partial_coverage"}
        unpaired = call("/runs/"+partial_run+"/observations", 200, reviewer)[0]
        assert all(link["role"] == "observed" for item in unpaired for link in item["evidence_links"])
        stored = source_path(source["source_sha256"])
        assert stored.read_bytes() == original
        stored.chmod(0o600)
        try:
            stored.write_bytes(b"!" + original[1:])
            broken = "/runs/"+launch("integrity-control")["id"]
            deadline = monotonic()+40
            while monotonic() < deadline:
                if call(broken, 200, reviewer)[0]["status"] == "failed":
                    break
                sleep(0.3)
            assert call(broken, 200, reviewer)[0]["status"] == "failed"
            assert call(broken+"/observations", 200, reviewer)[0] == []
            post(broken+"/exports", reviewer, {"scope":"draft"}, 409)
        finally:
            stored.write_bytes(original)
            stored.chmod(0o400)
        print("M3 acceptance passed: PDF ingestion, scoped approval, comparison, evidence, unit agreement, "
              "ambiguity, concurrent replay, review, isolation, corrected rerun and immutable PDF scopes")
    finally:
        for name in users:
            revoke_tokens(name)


if __name__ == "__main__":
    test_m3(sys.argv[1] if len(sys.argv)>1 else None)
