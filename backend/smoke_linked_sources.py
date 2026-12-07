"""Read-only linked-view tests for localized source-only evidence."""

from sentinel.linked_views import (
    chainage_records,
    evidence_graph,
    page_rows,
    source_station_markers,
)


def anchor(id_, text, *, status="extracted", category=None, role="drawing", filename="sample.pdf", page_index=0):
    return {
        "id": id_, "document_id": f"doc-{filename}", "role": role, "source_sha256": "a" * 64,
        "filename": filename, "page_index": page_index, "method": "ocr" if status == "needs_review" else "pdf_text",
        "raw_text": text, "region": [0.1, 0.1, 0.2, 0.2], "drawing_category": category,
        "rotation": 0, "printed_label": str(page_index + 1), "page_status": status,
        "page_issue": "OCR uncertainty" if status == "needs_review" else None,
    }


def main():
    callout = anchor(
        "review-callout",
        "Alignment: TEST-ROAD | Carriageway: LHS | Chainage: 3+500 | Structure: BR-1 | Parameter: width | Value: 8 m",
        status="needs_review", category="callout",
    )
    assert list(page_rows([callout])) == [], "Review-page text must not become a structured engineering row"
    extracted = anchor("verified-callout", callout["raw_text"])
    assert len(list(page_rows([extracted]))) == 1, "Supported extracted callouts should retain prior behavior"

    report = anchor(
        "report-range", "Design Chainage km 2+250 to km 6+750", role="report",
        filename="report.pdf", page_index=1,
    )
    # This explicit range is a source label, not an inferred alignment or carriageway.
    drawing_station = anchor("drawing-station", "3+500", status="needs_review", category="station")
    snapshot = {"revision": {"id": "revision-1"}, "rows": [], "anchors": [report, drawing_station], "observations": []}
    markers = list(source_station_markers(snapshot))
    assert len(markers) == 2
    interval = next(m for m in markers if m["kind"] == "source_interval")
    assert interval["station_label"] == "2+250 – 6+750"
    assert str(interval["start_m"]) == "2250" and str(interval["end_m"]) == "6750"
    assert interval["evidence_id"] == "report-range" and interval["review_status"] == "extracted"
    station = next(m for m in markers if m["kind"] == "source_station")
    assert station["start_m"] == 3500 and station["evidence_id"] == "drawing-station"
    assert station["review_status"] == "needs_review" and station["unresolved_location"]
    assert station["alignment"] == "unassigned" and station["carriageway"] == "unspecified"
    assert len(list(chainage_records(snapshot))) == 2

    nodes, edges = evidence_graph(snapshot)
    assert len(nodes) == 4 and len(edges) == 2
    assert nodes["drawing-station"]["status"] == "needs_review"
    assert edges and all(edge["evidence_id"] in {"report-range", "drawing-station"} for edge in edges.values())
    print("linked source projection tests passed: cited report interval, review-flagged drawing station, provenance graph")


if __name__ == "__main__":
    main()
