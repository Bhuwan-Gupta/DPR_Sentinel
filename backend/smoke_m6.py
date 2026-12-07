"""Measure the labeled two-PDF demonstration. All labels refer to generated sources."""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
from time import monotonic
from uuid import uuid4

import pymupdf

from sentinel.admin import issue_token, revoke_tokens
from sentinel.comparison import CORPUS, PACK
from sentinel.db import connect
from smoke_m2 import call
from smoke_m3 import grant, post, seed, wait


def measure():
    expected = {"BR-1": "mismatch", "BR-2": "equivalent", "BR-3": "ambiguous"}
    user = "smoke-m6-" + uuid4().hex
    token = issue_token(user)
    started = monotonic()
    try:
        project, revision = seed(token)
        grant(project, token, token, "regulatory_curator")
        call(f"/projects/{project}/comparison-packs/{PACK}/approval", 200, token, method="PUT",
             data={"reason": "Synthetic two-page benchmark only."})
        run = post(f"/revisions/{revision}/runs", token,
                   {"rule_pack_version": PACK, "corpus_version": CORPUS}, 202,
                   headers={"Idempotency-Key": "golden"})
        path = "/runs/" + run["id"]
        state = wait(path, token)
        seconds = monotonic() - started
        expected_measurements = Counter(
            [("schedule", v) for v in ("8.0 m", "120 cm", "15 m")]
            + [("drawing", v) for v in ("9 m", "1.20 m", "17 m", "16 m")]
        )
        with connect() as conn:
            measurements = conn.execute(
                """SELECT d.role,v.raw_value FROM run_fact rf JOIN fact_version v USING(fact_id,version)
                   JOIN fact_evidence fe USING(fact_id,version) JOIN evidence_anchor a ON a.id=fe.evidence_id
                   JOIN revision_document d ON d.id=a.document_id WHERE rf.run_id=%s""", (run["id"],),
            )
            extracted = Counter((r["role"], r["raw_value"]) for r in measurements)
        rows = call(path + "/observations", 200, token)[0] + call(path + "/observations?status=agreed", 200, token)[0]
        predicted = Counter((r["structure_key"], r["outcome"]) for r in rows)
        positives = [r["structure_key"] for r in rows if r["outcome"] == "mismatch"]
        tp = min(1, positives.count("BR-1"))
        links = {link["evidence_id"]: link for row in rows for link in row["evidence_links"]}
        supported = 0
        documents = {}
        with ExitStack() as stack:
            for anchor_id, link in links.items():
                anchor = call("/evidence/" + anchor_id, 200, token)[0]
                digest = anchor["source_sha256"]
                if digest not in documents:
                    source = call(anchor["content_url"].removeprefix("/api/v1"), 200, token)[0]
                    assert sha256(source).hexdigest() == digest
                    documents[digest] = stack.enter_context(pymupdf.open(stream=source, filetype="pdf"))
                page = documents[digest][anchor["page_index"]]
                # The fixture has unrotated pages. Compare original word centers to the cited box.
                box = pymupdf.Rect(anchor["region"])
                box = pymupdf.Rect(box.x0 * page.rect.width, box.y0 * page.rect.height,
                                   box.x1 * page.rect.width, box.y1 * page.rect.height)
                words = [w[4] for w in page.get_text("words")
                         if pymupdf.Point((w[0]+w[2])/2, (w[1]+w[3])/2) in box]
                expected_source = "synthetic-schedule.pdf" if link["role"] == "observed" else "synthetic-drawing.pdf"
                supported += (anchor["filename"] == expected_source and anchor["page_index"] == 0
                              and " ".join(words) == " ".join(link["raw_value"].split()))
        result = {
            "labeled_schedule_items": len(expected), "predicted_mismatches": len(positives),
            "expected_mismatches": 1, "correct_mismatches": tp,
            "extracted_measurements": extracted.total(), "labeled_measurements": expected_measurements.total(),
            "correct_measurements": (expected_measurements & extracted).total(),
            "correct_unique_citations": supported, "unique_citations": len(links),
            "abstentions": sum(r["outcome"] in ("ambiguous", "insufficient_evidence") for r in rows),
            "pages": state["coverage"], "seconds_to_completed_comparison": round(seconds, 2),
        }
        print(json.dumps(result, sort_keys=True))
        assert predicted == Counter(expected.items())
        assert extracted == expected_measurements
        assert links and supported == len(links)
    finally:
        revoke_tokens(user)


if __name__ == "__main__":
    measure()
