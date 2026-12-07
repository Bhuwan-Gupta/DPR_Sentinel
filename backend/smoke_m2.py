"""HTTP and worker acceptance for M2. All fixture bytes are generated locally."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pymupdf

from sentinel.admin import issue_token, revoke_tokens
from sentinel.docling_layout import MODELS, document_layout
from sentinel.extract import extract_page
from sentinel.storage import source_path

BASE = os.environ.get("SMOKE_API", "http://api:8000/api/v1")


def call(path, expected, token=None, *, method="GET", data=None, headers=None):
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = "Bearer " + token
    if isinstance(data, dict):
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    request = Request(BASE + path, data, headers, method=method)
    try:
        stream = urlopen(request, timeout=15)
    except HTTPError as exc:
        stream = exc
    with stream:
        payload = stream.read()
        assert stream.status == expected, (path, expected, stream.status, payload[:200])
        if payload and stream.headers.get_content_type() == "application/json":
            payload = json.loads(payload)
        return payload, stream.headers


def upload(revision, token, role, filename, pdf, status=201):
    boundary = "sentinel-smoke-" + uuid4().hex
    content = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="role"\r\n\r\n{role}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        'Content-Type: application/pdf\r\n\r\n'
    ).encode() + pdf + f"\r\n--{boundary}--\r\n".encode()
    return call(f"/revisions/{revision}/documents", status, token, method="POST", data=content,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0]


def fixtures():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=300)
        for x in (40, 170, 300):
            page.draw_line((x, 50), (x, 130))
        for y in (50, 90, 130):
            page.draw_line((40, y), (300, y))
        for xy, value in [((50, 75), "Parameter"), ((180, 75), "Value"),
                          ((50, 115), "Clear width"), ((180, 115), "12.50 m")]:
            page.insert_text(xy, value, fontsize=13)
        page.insert_text((40, 25), "SYNTHETIC SCHEDULE")
        schedule = pdf.tobytes()

    with pymupdf.open() as pdf:
        page = pdf.new_page(width=500, height=400)
        page.insert_text((120, 110), "WIDTH 12.50 m", fontsize=20)
        page.set_cropbox(pymupdf.Rect(50, 30, 450, 370))
        page.set_rotation(90)
        with pymupdf.open() as scan:
            raster = scan.new_page(width=400, height=300)
            raster.insert_text((52, 150), "SCAN WIDTH 12.50 m", fontsize=26)
            page = pdf.new_page(width=400, height=300)
            page.insert_image(page.rect, pixmap=raster.get_pixmap(matrix=pymupdf.Matrix(2, 2)))
        page = pdf.new_page(width=400, height=300)
        page.insert_text((40, 35), "SYNTHETIC DETAIL - DIMENSION OBSCURED", fontsize=12)
        with pymupdf.open() as obscured:
            detail = obscured.new_page(width=200, height=50)
            detail.insert_text((20, 32), "88.8 m", fontsize=20)
            detail.draw_rect(detail.rect, color=None, fill=(0, 0, 0))
            page.insert_image(pymupdf.Rect(70, 90, 270, 140), pixmap=detail.get_pixmap())
        pdf.set_page_labels([{"startpage": 0, "prefix": "D-", "style": "D", "firstpagenum": 1}])
        drawing = pdf.tobytes()
    return schedule, drawing


def wait_coverage(revision, token):
    deadline = monotonic() + 45
    while monotonic() < deadline:
        state = call(f"/revisions/{revision}", 200, token)[0]["coverage"]
        if not state["pending"]:
            return state
        sleep(0.5)
    raise AssertionError(state)


def layout_fixture():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=612, height=792)
        page.insert_text((45, 55), "Technical Schedule", fontsize=24, fontname="hebo")
        page.insert_text((45, 95), "Bridge design inputs", fontsize=19, fontname="hebo")
        for y in range(130, 455, 32):
            page.draw_line((45, y), (565, y))
        for x in (45, 210, 350, 565):
            page.draw_line((x, 130), (x, 450))
        for row in range(10):
            values = ("Parameter", "Design value", "Notes") if row == 0 else (
                f"Clear width {row}", "12.50 m", f"Deck area {row}",
            )
            for x, value in zip((53, 220, 360), values, strict=True):
                page.insert_text((x, 151 + 32 * row), value, fontsize=13)
        return pdf.tobytes()


def verify_offline_layout():
    assert MODELS
    with TemporaryDirectory() as directory:
        path = Path(directory) / "synthetic-layout.pdf"
        path.write_bytes(layout_fixture())
        layout = document_layout(path)[0]
        assert any(kind == "table_cell" and text == "12.50 m" for kind, text, *_ in layout)
        with pymupdf.open(path) as pdf:
            anchors, issue = extract_page(pdf[0], "schedule", layout)
            assert issue is None
            assert any(anchor.kind == "section" and anchor.method == "docling"
                       and anchor.text == "Bridge design inputs" for anchor in anchors)
    print("Offline Docling table and verified section anchors passed")


def check_source_integrity(revisions, owner, fixture):
    revision = call(revisions, 201, owner, method="POST", data={"label": "Synthetic integrity control"})[0]["id"]
    # A unique synthetic PDF keeps this corruption test isolated from shared fixtures.
    original = fixture + b"\n% " + uuid4().hex.encode() + b"\n"
    uploaded = upload(revision, owner, "schedule", "synthetic-integrity.pdf", original)
    path = source_path(uploaded["source_sha256"])
    content = f"/documents/{uploaded['id']}/content"
    assert path.read_bytes() == original
    path.chmod(0o600)
    try:
        path.write_bytes(b"!" + original[1:])
        result, _ = call(content, 503, owner, headers={"Range": "bytes=0-15"})
        assert result["detail"]["code"] == "source_unavailable"
    finally:
        path.write_bytes(original)
        path.chmod(0o400)
    assert call(content, 200, owner)[0] == original


def test_m2():
    users = ["smoke-m2-" + uuid4().hex for _ in range(4)]
    owner, analyst, reviewer, outsider = [issue_token(user) for user in users]
    schedule, drawing = fixtures()

    def post(path, token, data=None, status=201):
        return call(path, status, token, method="POST", data=data)[0]

    try:
        project = post("/projects", owner, {"name": "Synthetic M2 acceptance"})
        project_route = f"/projects/{project['id']}"
        other = post("/projects", outsider, {"name": "Synthetic unrelated project"})
        other_revision = post(f"/projects/{other['id']}/revisions", outsider, {"label": "Other"})["id"]
        for token, role in ((analyst, "analyst"), (reviewer, "reviewer")):
            account = call("/auth/me", 200, token)[0]["id"]
            call(f"{project_route}/members/{account}", 204, owner, method="PUT", data={"role": role})
        revisions = project_route + "/revisions"
        post(revisions, outsider, {"label": "No access"}, 404)
        post(revisions, reviewer, {"label": "Wrong role"}, 404)
        post(revisions, analyst, {"label": "Other parent", "parent_revision_id": other_revision}, 404)
        revision = post(revisions, analyst, {"label": "Synthetic schedule and drawing"})["id"]
        base = f"/revisions/{revision}"
        post(base + "/seal", analyst, status=422)
        malformed = {"Content-Type": "multipart/form-data"}
        call(base + "/documents", 401, method="POST", data=b"incomplete", headers=malformed)
        call(base + "/documents", 404, reviewer, method="POST", data=b"incomplete", headers=malformed)
        call(base + "/documents", 400, analyst, method="POST", data=b"incomplete", headers=malformed)
        upload(revision, analyst, "schedule", "bad.pdf", b"invalid PDF", 422)
        upload(revision, reviewer, "schedule", "forbidden.pdf", schedule, 404)

        uploaded = upload(revision, analyst, "schedule", "synthetic-schedule.pdf", schedule)
        duplicate = upload(revision, analyst, "schedule", "same-original.pdf", schedule)
        support = upload(revision, analyst, "drawing", "synthetic-drawing.pdf", drawing)
        assert uploaded["id"] == duplicate["id"]
        assert support["source_sha256"] == sha256(drawing).hexdigest()
        assert uploaded["source_sha256"] == sha256(schedule).hexdigest()
        post(base + "/seal", reviewer, status=404)
        sealed = post(base + "/seal", analyst, status=200)
        assert post(base + "/seal", analyst, status=200)["manifest_sha256"] == sealed["manifest_sha256"]
        upload(revision, analyst, "schedule", "sealed.pdf", schedule, 409)
        coverage = wait_coverage(revision, reviewer)
        assert coverage == {"documents": 2, "pages": 4, "pending": 0, "extracted": 3,
                            "needs_review": 1, "failed": 0}, coverage

        schedule_base = f"/documents/{uploaded['id']}"
        drawing_base = f"/documents/{support['id']}"
        content = drawing_base + "/content"
        assert call(content, 200, reviewer)[0] == drawing
        payload, headers = call(content, 206, reviewer, headers={"Range": "bytes=0-15"})
        assert payload == drawing[:16] and headers["Content-Range"] == f"bytes 0-15/{len(drawing)}"
        assert call(content, 200, reviewer, method="HEAD")[1]["Accept-Ranges"] == "bytes"
        assert call(content, 200, reviewer, method="HEAD")[1]["ETag"] == f'"{support["source_sha256"]}"'
        call(content, 416, reviewer, headers={"Range": "bytes=99999999-"})
        call(content, 401)
        call(content, 404, outsider, headers={"Range": "bytes=0-15"})
        call(drawing_base + "/pages", 404, outsider)

        page_list = call(drawing_base + "/pages", 200, reviewer)[0]
        assert [(page["printed_label"], page["rotation"], page["status"]) for page in page_list] == [
            ("D-1", 90, "extracted"), ("D-2", 0, "extracted"), ("D-3", 0, "needs_review"),
        ]
        page_anchor = call("/evidence/" + page_list[2]["evidence_id"], 200, reviewer)[0]
        assert page_anchor["kind"] == "page" and page_anchor["region"] is None
        assert page_anchor["issue"] == "unreadable_or_uncertain_ocr"
        queue = call(base + "/review-pages", 200, reviewer)[0]
        assert [item["evidence_id"] for item in queue] == [page_anchor["id"]]
        call(base + "/review-pages", 404, outsider)

        def evidence(document_url, index, kind, value):
            anchors = call(f"{document_url}/pages/{index}/evidence", 200, reviewer)[0]
            return next(item for item in anchors if item["kind"] == kind and value in item["raw_text"])

        cell = evidence(schedule_base, 0, "table_cell", "12.50 m")
        assert all(abs(a - b) < 1e-4 for a, b in zip(cell["region"], [170/400, 90/300, 300/400, 130/300]))
        rotated = evidence(drawing_base, 0, "drawing_callout", "WIDTH 12.50 m")
        left, top, right, bottom = rotated["region"]
        assert 0.73 < left < 0.77 and 0.17 < top < 0.18 and 0.81 < right < 0.84 and 0.49 < bottom < 0.56, rotated
        scan = evidence(drawing_base, 1, "drawing_callout", "SCAN WIDTH")
        assert scan["method"] == "ocr"
        left, top, _, _ = scan["region"]
        assert 0.12 < left < 0.15 and 0.4 < top < 0.5, scan

        cell_path = "/evidence/" + cell["id"]
        call(cell_path, 404, outsider)
        fact_id = call(cell_path, 200, reviewer)[0]["facts"][0]["id"]
        fact_path = f"/facts/{fact_id}"
        call(fact_path + "/history", 404, outsider)
        correction = {"expected_version": 1, "raw_value": "12.50 m", "normalized_value": "12.50",
                      "unit": "m", "reason": "Synthetic reviewer re-read the schedule", "evidence_ids": [cell["id"]]}
        post(fact_path + "/corrections", analyst, correction, 404)
        post(fact_path + "/corrections", reviewer, {**correction, "unit": ""}, 422)
        child = post(revisions, analyst, {"label": "Synthetic re-ingestion", "parent_revision_id": revision})["id"]
        reingested = upload(child, analyst, "schedule", "synthetic-schedule.pdf", schedule)
        assert reingested["source_sha256"] == uploaded["source_sha256"] and reingested["id"] != uploaded["id"]
        child_pages = call(f"/documents/{reingested['id']}/pages", 200, reviewer)[0]
        post(fact_path + "/corrections", reviewer,
             {**correction, "evidence_ids": [child_pages[0]["evidence_id"]]}, 422)
        corrected = post(fact_path + "/corrections", reviewer, correction)
        assert corrected["fact"]["version"] == 2 and corrected["event"]["prior_version"] == 1
        post(fact_path + "/corrections", reviewer, correction, 409)
        history = call(fact_path + "/history", 200, reviewer)[0]
        assert history["current_version"] == 2 and len(history["events"]) == 1
        assert [(v["version"], v["normalized_value"], v["evidence_ids"]) for v in history["versions"]] == [
            (1, "12.50", [cell["id"]]), (2, "12.50", [cell["id"]]),
        ]
        upload(child, analyst, "drawing", "synthetic-drawing.pdf", drawing)
        second = post(f"/revisions/{child}/seal", analyst, status=200)
        assert second["manifest_sha256"] == sealed["manifest_sha256"]
        assert wait_coverage(child, reviewer) == coverage
        check_source_integrity(revisions, owner, schedule)
        if MODELS:
            assert "+docling-" in sealed["parser_version"]
            layout_revision = post(revisions, analyst, {"label": "Synthetic Docling layout"})["id"]
            layout_document = upload(layout_revision, analyst, "schedule", "synthetic-layout.pdf", layout_fixture())
            post(f"/revisions/{layout_revision}/seal", analyst, status=200)
            assert wait_coverage(layout_revision, reviewer)["extracted"] == 1
            location = f"/documents/{layout_document['id']}"
            heading = evidence(location, 0, "section", "Bridge design inputs")
            assert heading["method"] == "docling" and heading["region"]
            evidence(location, 0, "table_cell", "12.50 m")
            print("Offline Docling layout and locally validated section evidence passed")
        print("M2 smoke passed: inventory, hashes, seal, local OCR, anchors, PDF ranges, isolation and correction history")
    finally:
        for user in users:
            revoke_tokens(user)


if __name__ == "__main__":
    if sys.argv[1:] == ["layout"]:
        verify_offline_layout()
    else:
        test_m2()
