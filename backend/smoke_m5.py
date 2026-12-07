"""Live M5 acceptance. All source PDFs and approvals are disposable synthetic fixtures."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pymupdf

from sentinel.admin import issue_token, revoke_tokens
from sentinel.comparison import CORPUS, PACK
from sentinel.linked_projection import transact
from sentinel.linked_views import diff_records, source_record
from smoke_m2 import call, upload, wait_coverage
from smoke_m3 import grant, post, wait
from smoke_m4 import BOQ, DATE, decision, draft, fixtures, pdf_lines, register_clause, start, upload_edition


def row(bridge, value, chainage="1+000", alignment="NH-1"):
    return (f"Alignment: {alignment} | Carriageway: LHS | Chainage: {chainage} | "
            f"Structure: {bridge} | Parameter: Deck width | Value: {value}")


def pages_pdf(pages):
    with pymupdf.open() as doc:
        for rows in pages:
            page = doc.new_page(width=900, height=390)
            for i, line in enumerate(rows):
                page.insert_text((28, 45 + 33 * i), line, fontsize=11)
        return doc.tobytes()


def queue(revision, token, engineering_date=None):
    pins = {"rule_pack_version": PACK, "corpus_version": CORPUS}
    if engineering_date:
        pins["engineering_date"] = engineering_date
    run = post(f"/revisions/{revision}/runs", token, pins, 202, headers={"Idempotency-Key": uuid4().hex})
    return wait(f"/runs/{run['id']}", token)


def seed(owner, curator, reviewer):
    project = post("/projects", owner, {"name": "Synthetic M5 linked engineering views"})["id"]
    grant(project, owner, curator, "regulatory_curator")
    grant(project, owner, reviewer, "reviewer")
    call(f"/projects/{project}/comparison-packs/{PACK}/approval", 200, curator, method="PUT",
         data={"reason": "Synthetic M5 exact comparison acceptance"})
    revisions = []
    for latest in (False, True):
        body = {"label": "Synthetic M5 target" if latest else "Synthetic M5 base"}
        if latest:
            body["parent_revision_id"] = revisions[0]
        revision = post(f"/projects/{project}/revisions", owner, body)["id"]
        revisions.append(revision)
        moved = [row("BR-MOVED", "800 cm" if latest else "8 m"), row("BR-NH2", "7 m", alignment="NH-2")]
        revised = [row("BR-CHANGED", "10 m" if latest else "8 m", "2+000"),
                   row("BR-RESOLVED", "9 m" if latest else "7 m", "3+000"),
                   row("BR-AMBIGUOUS", "8 m", "4+000")]
        if latest:
            revised.append(row("BR-ADDED", "6 m", "5+000"))
        drawing = [row("BR-MOVED", "9 m"), row("BR-NH2", "7 m", alignment="NH-2"),
                   row("BR-CHANGED", "9 m", "2 km"), row("BR-RESOLVED", "9 m", "3000 m"),
                   row("BR-AMBIGUOUS", "9 m", "4+000"), row("BR-AMBIGUOUS", "10 m", "4 km"),
                   "Alignment: NH-1 | Carriageway: RHS | Start chainage: 1+000 | End chainage: 1+250 | Structure: BR-INTERVAL",
                   "Alignment: NH-1 | Carriageway: RHS | Chainage: 1+250 | "
                   "Station equation: 1+250 back = 1+300 ahead | Structure: EQ-1"]
        if latest:
            drawing.append(row("BR-ADDED", "7 m", "5+000"))
        upload(revision, owner, "schedule", "synthetic-m5-schedule.pdf",
               pages_pdf([revised, moved] if latest else [moved, revised]))
        upload(revision, owner, "drawing", "synthetic-m5-drawing.pdf", pages_pdf([drawing]))
        post(f"/revisions/{revision}/seal", owner, None, 200)
        assert wait_coverage(revision, owner)["extracted"] == 3
    base, target = revisions
    return project, base, target, queue(base, owner), queue(target, owner)


def m5_test(owner, curator, reviewer, outsider):
    project, base, target, base_run, target_run = seed(owner, curator, reviewer)
    prefix = f"/revisions/{target}"
    diff_path = prefix + f"/diff?base={base}&base_run={base_run['id']}&target_run={target_run['id']}"
    graph = call(prefix + "/graph", 200, reviewer)[0]
    assert graph["stale"] is False and graph["run_id"] == target_run["id"], graph["coverage_note"]
    nodes = {n["id"]: n for n in graph["nodes"]}
    amb = next(n for n in nodes.values() if n["kind"] == "observation" and n["status"] == "ambiguous")
    assert len([e for e in graph["edges"] if e["source"] == amb["id"] and
                e["label"] == "comparator" and e["status"] == "ambiguous"]) == 2
    changed = next(n for n in nodes.values() if n["kind"] == "observation" and "BR-CHANGED" in n["label"])
    structure = next(n for n in graph["structures"] if n["label"] == "BR-CHANGED")
    neighborhood = call(prefix + f"/graph?node={structure['id']}", 200, reviewer)[0]
    assert any(n["id"] == changed["id"] for n in neighborhood["nodes"])
    for e in neighborhood["edges"]:
        assert e["match_basis"]
        anchor = call(f"/evidence/{e['evidence_id']}", 200, reviewer)[0]
        assert anchor["revision_id"] == target
    result = transact([("""MATCH (r:SentinelM5Revision {id:$id})-[:CONTAINS]->(n)
                           RETURN count(n)""", {"id": target})])
    assert result[0]["data"][0]["row"][0] == len(nodes)
    transact([("""MATCH (:SentinelM5Revision {id:$id})-[:CONTAINS]->(n)
                  DETACH DELETE n""", {"id": target})])
    with ThreadPoolExecutor(2) as pool:
        rebuilt = list(pool.map(lambda _: call(prefix + "/graph", 200, reviewer)[0], range(2)))
    assert all(not g["stale"] and g["edges"] == graph["edges"] for g in rebuilt)

    chainage = call(prefix + "/chainage", 200, reviewer)[0]
    assert chainage["alignments"] == ["nh-1", "nh-2"]
    markers = chainage["markers"]
    assert {m["alignment"] for m in markers if m["start_m"] == "1000"} == {"nh-1", "nh-2"}
    interval = call(prefix + "/chainage?alignment=NH-1&carriageway=RHS&start_m=1100&end_m=1150", 200, reviewer)[0]
    assert len(interval["markers"]) == 2
    assert any(m["end_m"] == "1250" and m["station_label"] == "1+000 – 1+250" for m in interval["markers"])
    assert any(m["unresolved_equation"] and m["start_m"] is None and
               "1+250 back = 1+300 ahead" in m["station_label"] for m in interval["markers"])
    entry = next(m for m in markers if m.get("observation_id") == changed["id"])
    assert entry["evidence_id"] == changed["evidence_id"] and entry["start_m"] == "2000"
    call(prefix + "/chainage?start_m=2&end_m=1", 422, owner)
    first = call(prefix + "/chainage?limit=1", 200, reviewer)[0]
    second = call(prefix + f"/chainage?limit=1&offset={first['next_offset']}", 200, reviewer)[0]
    assert first["markers"][0]["id"] != second["markers"][0]["id"]

    diff = call(diff_path, 200, reviewer)[0]
    assert diff["ruleset_changed"] is False
    rows = diff["items"]
    assert {"added", "changed", "persisted", "potentially_resolved", "page_moved"} <= {r["category"] for r in rows}, rows
    moves = [r for r in rows if r["category"] == "page_moved" and "br-moved" in r["entity_key"]]
    assert len(moves) == 1
    before = call(f"/evidence/{moves[0]['base_evidence_id']}", 200, reviewer)[0]
    after = call(f"/evidence/{moves[0]['target_evidence_id']}", 200, reviewer)[0]
    assert (before["revision_id"], after["revision_id"]) == (base, target)
    assert (before["page_index"], after["page_index"]) == (0, 1)
    moved = [r for r in rows if "br-moved" in r["entity_key"]]
    assert {r["category"] for r in moved} == {"persisted", "page_moved"}
    assert any(r.get("observation_id") == changed["id"] and r["target_evidence_id"] == entry["evidence_id"]
               for r in rows)

    partial = post(f"/projects/{project}/revisions", owner,
                   {"label": "Synthetic partial coverage", "parent_revision_id": target})["id"]
    for document in call(prefix + "/documents", 200, reviewer)[0]:
        pdf = call(f"/documents/{document['id']}/content", 200, reviewer)[0]
        upload(partial, owner, document["role"], document["filename"], pdf)
    upload(partial, owner, "report", "synthetic-outside-parser-coverage.pdf",
           pdf_lines(["Synthetic engineering information without a supported row."]))
    post(f"/revisions/{partial}/seal", owner, None, 200)
    assert wait_coverage(partial, owner)["extracted"] == 4
    partial_run = queue(partial, owner)
    diff = call(f"/revisions/{partial}/diff?base={base}&target_run={partial_run['id']}", 200, reviewer)[0]
    assert not diff["ruleset_changed"] and diff["coverage_warning"]
    assert any(r["category"] == "unresolved" and "br-resolved" in r["entity_key"] for r in diff["items"])
    assert not any(r["category"] == "potentially_resolved" for r in diff["items"])

    newer = queue(target, owner, DATE)
    diff = call(prefix + f"/diff?base={base}&target_run={newer['id']}", 200, reviewer)[0]
    assert diff["ruleset_changed"] and diff["coverage_warning"]
    assert not any(r["category"] == "potentially_resolved" for r in diff["items"])

    outside = post("/projects", outsider, {"name": "Synthetic isolated M5 project"})["id"]
    cross = post(f"/projects/{outside}/revisions", outsider, {"label": "Synthetic other revision"})["id"]
    grant(outside, outsider, owner, "reviewer")
    call(prefix + f"/diff?base={cross}", 404, owner)
    call(prefix + f"/diff?base={target}", 422, owner)
    call(prefix + f"/graph?run={base_run['id']}", 404, reviewer)
    call(f"/revisions/{base}/graph?node={structure['id']}", 404, reviewer)
    draft_revision = post(f"/projects/{project}/revisions", owner, {"label": "Synthetic draft"})["id"]
    call(prefix + f"/diff?base={draft_revision}", 409, reviewer)
    for path in (prefix + "/graph", prefix + "/chainage", diff_path, f"/evidence/{entry['evidence_id']}"):
        call(path, 404, outsider)


def verify_commercial_identity():
    def snapshot(group, status):
        anchor = {"id": group, "role": "boq", "raw_text": "8"}
        row = source_record({"kind": "item", "group": group, "item": "A", "quantity": "8"}, anchor, [anchor])
        finding = {"check_kind": "impact", "issue_key": "historical key for item A", "rule_code": "policy",
                   "evidence_links": [{"role": "observed", "evidence_id": group}],
                   "evidence_ids": [group], "title": "Quantity reconciliation · a"}
        return {"rows": [row], "observations": [{"id": group, "status": status, "finding": finding}], "partial": False}

    base, target = snapshot("Group 1", "pending"), snapshot("Group 2", "agreed")
    changes = [item for item in diff_records(base, target, False) if item["field"] == "observation"]
    assert len(changes) == 1 and changes[0]["category"] == "unresolved", changes
    assert changes[0]["target_evidence_id"] is None, changes


def verify_cost(owner, curator):
    project = post("/projects", owner, {"name": "Synthetic M5 cost overlay"})["id"]
    grant(project, owner, curator, "regulatory_curator")
    call(f"/projects/{project}/comparison-packs/{PACK}/approval", 200, curator, method="PUT",
         data={"reason": "Synthetic exact comparison acceptance"})
    edition = upload_edition(project, curator, "Synthetic M5 pricing fixture", pdf_lines([BOQ]))
    clause = register_clause(edition["id"], curator, "BOQ-1", BOQ)
    rule = draft(project, curator, clause["id"], "synthetic-m5-boq", {
        "kind": "boq", "currency": "USD", "money_places": 2, "tolerance": "0.00",
        "pricing_basis": "Synthetic BOQ line unit rate",
    })
    decision(rule, curator)
    revision = post(f"/projects/{project}/revisions", owner, {"label": "Synthetic pricing overlay"})["id"]
    for role, pdf in fixtures().items():
        upload(revision, owner, role, f"synthetic-m5-{role}.pdf", pdf)
    post(f"/revisions/{revision}/seal", owner, None, 200)
    assert wait_coverage(revision, owner)["extracted"] == 3
    run = start(revision, owner, DATE)
    run = wait(f"/runs/{run['id']}", owner)
    graph = call(f"/revisions/{revision}/graph?run={run['id']}", 200, owner)[0]
    assert graph["stale"] is False
    nodes = {n["id"]: n for n in graph["nodes"]}
    impacts = {n["id"]: n["impact"] for n in nodes.values() if n.get("impact")}
    assert run["impact_summary"]["totals"] == {"USD": "2.75"}
    assert any(i["pricing_status"] == "unpriced" for i in impacts.values())
    assert any(i["overlap_group"] and i["signed_exposure"] is None for i in impacts.values())
    for id_, impact in impacts.items():
        original = call(f"/observations/{id_}", 200, owner)[0]
        assert original["impact"] == impact
        assert any(e["source"] == id_ and e["target"] == clause["id"] for e in graph["edges"])
    assert any(nodes[e["target"]]["kind"] == "boq_item" and e["source"] in impacts for e in graph["edges"])
    return project, revision, run["id"]


if __name__ == "__main__":
    users = ["smoke-m5-" + uuid4().hex for _ in range(4)]
    try:
        tokens = [issue_token(user) for user in users]
        verify_commercial_identity()
        m5_test(*tokens)
        verify_cost(*tokens[:2])
        print("M5 API, Neo4j rebuild, chainage, revision and financial overlay acceptance passed")
    finally:
        for user in users:
            revoke_tokens(user)
