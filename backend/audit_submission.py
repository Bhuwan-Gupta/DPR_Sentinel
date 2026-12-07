"""Read-only integrity checks for a local submission handover."""
from hashlib import sha256
import json
from pathlib import Path

from sentinel.db import connect
from sentinel.storage import manifest_entries, verified_source


def audit():
    counts = {}
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        versions = {r["version"] for r in conn.execute("SELECT version FROM schema_migration")}
        assert versions == {p.name for p in Path(__file__).with_name("migrations").glob("*.sql")}
        counts["migrations"] = len(versions)
        for source in conn.execute("SELECT sha256, byte_size FROM source_file"):
            assert verified_source(source["sha256"]).stat().st_size == source["byte_size"]
            counts["verified_sources"] = counts.get("verified_sources", 0) + 1
        for revision in conn.execute("SELECT id, manifest_sha256 FROM revision WHERE sealed_at IS NOT NULL"):
            manifest = conn.execute(
                """SELECT source_sha256, filename, role, source_pages FROM revision_document WHERE revision_id=%s
                   ORDER BY role, source_sha256""", (revision["id"],),
            ).fetchall()
            digest = sha256(json.dumps(manifest_entries(manifest), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            assert digest == revision["manifest_sha256"]
            counts["sealed_manifests"] = counts.get("sealed_manifests", 0) + 1
        checks = {
            "unvalidated_constraints": """SELECT 1 FROM pg_constraint WHERE connamespace='public'::regnamespace
                                          AND contype IN ('f','c') AND NOT convalidated""",
            "terminal_pending_pages": """SELECT 1 FROM job JOIN page USING(document_id)
                                         WHERE job.status IN ('failed','succeeded') AND page.status='pending'""",
            "run_pin_mismatch": """SELECT 1 FROM analysis_run a JOIN revision r ON r.id=a.revision_id
                                   WHERE a.manifest_sha256<>r.manifest_sha256 OR a.parser_version<>r.parser_version""",
            "invalid_approvals": """SELECT 1 FROM run_regulatory_rule r JOIN regulatory_decision d ON d.id=r.approval_id
                                    WHERE d.decision<>'approve'""",
            "decision_version_mismatch": """SELECT 1 FROM observation o WHERE current_version<>1+
                                            (SELECT count(*) FROM review_event e WHERE e.observation_id=o.id)""",
            "unsupported_conclusions": """SELECT 1 FROM observation o
                WHERE o.finding->>'outcome' <> 'insufficient_evidence'
                AND NOT EXISTS (SELECT FROM observation_evidence e WHERE e.observation_id=o.id)
                AND NOT EXISTS (SELECT FROM observation_requirement c WHERE c.observation_id=o.id)""",
            "citation_set_mismatch": """SELECT 1 FROM observation o WHERE EXISTS (
                SELECT link->>'evidence_id', link->>'role' FROM jsonb_array_elements(o.finding->'evidence_links') link
                EXCEPT (SELECT e.evidence_id::text,e.role FROM observation_evidence e WHERE e.observation_id=o.id
                        UNION SELECT c.clause_id::text,'requirement' FROM observation_requirement c
                              WHERE c.observation_id=o.id))""",
            "export_snapshot_mismatch": """SELECT 1 FROM report_export WHERE status='completed' AND
                (snapshot->'run'->>'id' IS DISTINCT FROM run_id::text OR snapshot->>'scope' IS DISTINCT FROM scope
                 OR substring(content FROM 1 FOR 5)<>convert_to('%PDF-','UTF8'))""",
        }
        for label, query in checks.items():
            if conn.execute(query + " LIMIT 1").fetchone():
                raise ValueError(label)
        counts["integrity_checks_passed"] = len(checks)
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    audit()
