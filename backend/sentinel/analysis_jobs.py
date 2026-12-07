from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from itertools import chain
from uuid import uuid4

from psycopg.types.json import Jsonb

from .comparison import MEASURE, compare, labeled_fields, page_records
from .extract import insert_fact_version
from .engineering import engineering_findings
from .storage import verified_source


def pin_facts(conn, revision, run):
    # M2 only created facts for stand-alone measurements. Materialize a first
    # version for self-contained callouts, including on previously sealed revisions.
    lines = conn.execute(
        """SELECT a.id, a.raw_text FROM evidence_anchor a JOIN page p USING(document_id,page_index)
           WHERE a.revision_id=%s AND p.status='extracted' AND a.region IS NOT NULL
           AND (a.raw_text LIKE '%%|%%' OR a.raw_text LIKE '%%;%%')
           AND NOT EXISTS (SELECT 1 FROM fact_evidence fe WHERE fe.evidence_id=a.id AND fe.version=1)""",
        (revision,),
    )
    for line in lines:
        raw = labeled_fields(line["raw_text"]).get("value", "")
        if match := MEASURE.fullmatch(raw):
            fact_id = uuid4()
            conn.execute("INSERT INTO extraction_fact VALUES (%s,%s,1)", (fact_id, revision))
            insert_fact_version(conn, revision, fact_id, 1, raw, Decimal(match[1]), match[2], [line["id"]])
    conn.execute(
        """INSERT INTO run_fact SELECT revision_id,%s,id,current_version FROM extraction_fact
           WHERE revision_id=%s""", (run, revision),
    )


def execute_run(conn, run):
    state = conn.execute("SELECT * FROM analysis_run WHERE id=%s", (run,)).fetchone()
    revision = state["revision_id"]
    for document in conn.execute("SELECT DISTINCT source_sha256 FROM revision_document WHERE revision_id=%s", (revision,)):
        verified_source(document["source_sha256"])
    pages = defaultdict(list)
    anchors = {}
    for a in conn.execute(
        """SELECT a.id::text, a.document_id, a.page_index, a.method, a.raw_text, a.region, a.drawing_category,
                  d.filename, d.role, d.source_sha256, p.rotation,p.status,p.printed_label
           FROM evidence_anchor a JOIN revision_document d ON a.document_id=d.id
           JOIN page p ON (a.document_id,a.page_index)=(p.document_id,p.page_index)
           WHERE a.revision_id=%s ORDER BY d.role,d.source_sha256,a.page_index,a.region,a.id""", (revision,),
    ):
        anchors[a["id"]] = a
        if a["region"] and a["status"] == "extracted":
            pages[a["document_id"], a["page_index"]].append(a)
    facts = {}
    for f in conn.execute(
        """SELECT v.fact_id::text, v.version,v.raw_value,v.normalized_value::text,v.unit,
                  orig.evidence_id::text AS origin,
                  ARRAY(SELECT fe.evidence_id::text FROM fact_evidence fe WHERE fe.fact_id=v.fact_id
                        AND fe.version=v.version ORDER BY fe.evidence_id) AS evidence_ids
           FROM run_fact rf JOIN fact_version v USING(fact_id,version)
           JOIN fact_evidence orig ON orig.fact_id=v.fact_id AND orig.version=1 WHERE rf.run_id=%s""", (run,),
    ):
        origin = f.pop("origin")
        f["citations"] = [anchors[i] for i in f["evidence_ids"]]
        original = anchors[origin]
        f["localized_support"] = any(
            a["region"] and a["document_id"] == original["document_id"]
            and a["page_index"] == original["page_index"]
            and max(a["region"][0], original["region"][0]) < min(a["region"][2], original["region"][2])
            and max(a["region"][1], original["region"][1]) < min(a["region"][3], original["region"][3])
            for a in f["citations"]
        )
        facts[origin] = f
    rows = []
    represented = set()
    for location, page in pages.items():
        records = list(page_records(page, facts))
        if records:
            represented.add(location)
            rows.extend(records)
    findings = compare(rows)
    if state["engineering_date"]:
        findings = chain(findings, engineering_findings(conn, state, rows, pages, anchors))
    counts, totals = Counter(), defaultdict(Decimal)
    impact_counts = Counter()
    agreements = {"equivalent", "compliant", "complete", "arithmetically_consistent", "quantities_agree", "rates_agree"}
    for item in findings:
        obs = uuid4()
        outcome = item["outcome"]
        counts[outcome] += 1
        if impact := item.get("impact"):
            impact_counts[impact["pricing_status"]] += 1
            impact_counts["overlap"] += bool(impact["overlap_group"])
            if impact["signed_exposure"] is not None:
                with localcontext() as ctx:
                    ctx.prec = 64
                    totals[impact["currency"]] += Decimal(impact["signed_exposure"])
        conn.execute(
            """INSERT INTO observation(id,revision_id,run_id,issue_key,finding,status)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (obs, revision, run, item["issue_key"], Jsonb(item), "agreed" if outcome in agreements else "pending"),
        )
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO observation_evidence VALUES (%s,%s,%s,%s)",
                            [(revision, obs, link["evidence_id"], link["role"]) for link in item["evidence_links"]
                             if link["role"] != "requirement"])
            cur.executemany("INSERT INTO observation_requirement VALUES (%s,%s,%s,%s)",
                            [(state["project_id"], revision, obs, link["evidence_id"]) for link in item["evidence_links"]
                             if link["role"] == "requirement"])
    errors = []
    for role, label in [(True, "schedule"), (False, "reference")]:
        if not any((r["anchor"]["role"] == "schedule") == role for r in rows):
            errors.append({"code": f"no_{label}_rows", "detail": f"No inspectable {label} measurements or labeled rows."})
    coverage = state["coverage"]
    uncovered = coverage["extracted"] - len(represented)
    if uncovered:
        errors.append({"code": "unparsed_pages", "detail": f"{uncovered} extracted pages had no supported comparison rows."})
    if coverage["needs_review"] or coverage["failed"]:
        errors.append({"code": "partial_coverage", "detail": "Unreadable or failed pages were excluded. Inspect the revision page queue."})
    summary = {"totals": {currency: format(value, "f") for currency, value in totals.items()}, **impact_counts}
    conn.execute("""UPDATE analysis_run SET status='completed',counts=%s,errors=%s,
                    completed_at=clock_timestamp(),impact_summary=%s WHERE id=%s""",
                 (Jsonb(counts), Jsonb(errors), Jsonb(summary) if state["engineering_date"] else None, run))
