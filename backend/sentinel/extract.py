import csv
from dataclasses import dataclass
from decimal import Decimal
from io import StringIO
import logging
import math
import re
import subprocess
from uuid import uuid4

import pymupdf

from . import docling_layout, drawing
from .storage import verified_source

PARSER_VERSION = f"local-3+pymupdf-{pymupdf.VersionBind}+tesseract-5-eng{docling_layout.VERSION}"
SCOPED_PARSER_VERSION = PARSER_VERSION + "+page-scope-1"
log = logging.getLogger(__name__)
UNITS = ("mm", "cm", "m", "km", "m²", "m³", "m2", "m3", "kg", "t", "%", "°", "MPa", "kN")
MEASUREMENT = re.compile(r"([+-]?[0-9]{1,18}(?:\.[0-9]{1,9})?)\s*(" + "|".join(UNITS) + r")")
DRAWINGS = {"drawing", "gad"}


@dataclass
class Region:
    kind: str
    method: str
    text: str
    box: list[float]
    category: str | None = None


def normalized_box(box, width, height):
    rect = pymupdf.Rect(box) & pymupdf.Rect(0, 0, width, height)
    if rect.is_empty:
        return None
    return [rect.x0 / width, rect.y0 / height, rect.x1 / width, rect.y1 / height]


def ocr_regions(page, kind, clip=None, category=None, max_zoom=None):
    # Render the displayed crop, including /Rotate, just as the PDF viewer does.
    bounds = clip if clip is not None else page.rect
    area = bounds.get_area()
    if not math.isfinite(area) or area <= 0:
        raise ValueError("Invalid OCR page area")
    zoom = min(4 if clip is not None else 2.5, (6_000_000 / area) ** 0.5, 4096 / max(bounds.width, bounds.height))
    if max_zoom is not None:
        zoom = min(zoom, max_zoom)
    raster = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, annots=False, clip=clip)
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6" if category in ("schedule", "legend") else "11", "tsv"],
        input=raster.tobytes("png"), capture_output=True, timeout=20, check=True,
    )
    lines = {}
    low_confidence = False
    for row in csv.DictReader(StringIO(result.stdout.decode("utf-8")), delimiter="\t"):
        if row.get("text") is None:
            raise ValueError("Incomplete OCR result")
        word = row["text"].strip()
        if not word or row["level"] != "5":
            continue
        if float(row["conf"]) < 65:
            low_confidence = True
            continue
        key = tuple(row[field] for field in ("block_num", "par_num", "line_num"))
        x, y, width, height = (int(row[field]) for field in ("left", "top", "width", "height"))
        text, box = lines.get(key, ([], pymupdf.Rect()))
        lines[key] = (text + [word], box | pymupdf.Rect(x, y, x + width, y + height))
    regions = []
    for words, box in lines.values():
        source = pymupdf.Rect(*[(v + (raster.x if i % 2 == 0 else raster.y)) / zoom for i, v in enumerate(box)])
        if region := normalized_box(source, page.rect.width, page.rect.height):
            text = " ".join(words)
            label = category if category in ("schedule", "legend") else drawing.category(text) if kind in ("table_cell", "drawing_callout") and clip is not None else None
            regions.append(Region(kind, "ocr", text, region, label))
    return regions, low_confidence


def text_key(text):
    return " ".join(text.split()).casefold()


def same_region(left, right):
    return (pymupdf.Rect(left) & pymupdf.Rect(right)).get_area() > 0


def add_document_layout(page, regions, proposed, displayed):
    # Docling boxes are checked against the original crop's native text before use.
    for kind, text, box, width, height in proposed:
        if abs(width - page.rect.width) > 2 or abs(height - page.rect.height) > 2:
            continue
        rect = pymupdf.Rect(box)
        anchor = displayed(rect)
        if not anchor or text_key(page.get_textbox(rect + (-2, -2, 2, 2))) != text_key(text):
            continue
        duplicate = next((item for item in regions if text_key(item.text) == text_key(text)
                          and same_region(item.box, anchor)), None)
        if duplicate is None:
            regions.append(Region(kind, "docling", text, anchor))
        elif duplicate.kind == "passage":
            duplicate.kind = kind
            duplicate.method = "docling"


def extract_drawing(page):
    if page.rotation:
        # Bake /Rotate into an ephemeral single-page copy. Its physical rectangle
        # is now the original displayed crop used by PDF.js and evidence anchors.
        with pymupdf.open() as working:
            upright = working.new_page(width=page.rect.width, height=page.rect.height)
            rotation = page.rotation
            page.set_rotation(0)
            try:
                upright.show_pdf_page(upright.rect, page.parent, page.number, rotate=-rotation)
            finally:
                page.set_rotation(rotation)
            return extract_drawing(upright)
    rotation, matrix, display = page.rotation, page.rotation_matrix, page.rect
    regions = []
    issue = None

    def displayed(rect):
        return normalized_box(pymupdf.Rect(rect) * matrix, display.width, display.height)

    page.set_rotation(0)
    try:
        flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        lines = []
        for block in page.get_text("dict", flags=flags)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span["text"] for span in line["spans"]).strip()
                rect = pymupdf.Rect(line["bbox"])
                if text and (box := displayed(rect)):
                    lines.append((text, rect))
                    regions.append(Region("drawing_callout", "pdf_text", text, box, drawing.category(text)))
        images = page.get_image_info()
        paths = page.get_drawings()
        legend = drawing.legend_labels(page, lines)
        for item, (_, rect) in zip(regions, lines, strict=True):
            if tuple(rect) in legend:
                item.category = "legend"
        tables, crops, partial = drawing.propose(page, lines, images, paths, legend)
        if partial:
            issue = "drawing_region_coverage_incomplete"
        cells = set()
        cell_ocr_budget = 24
        for clip in tables:
            try:
                found_tables = page.find_tables(clip=clip, use_layout=False).tables
                if not found_tables:
                    # A raster grid can contain native text even when its ruling
                    # has no PDF paths. Only closed cells may supply table text.
                    for index, rect in enumerate(drawing.closed_cells(page, clip)):
                        if index >= 32:
                            issue = "drawing_region_coverage_incomplete"
                            break
                        text = page.get_textbox(rect).strip()
                        box = displayed(rect)
                        if text and box and (tuple(box), text) not in cells:
                            cells.add((tuple(box), text))
                            regions.append(Region("table_cell", "pdf_text", text, box, "schedule"))
                        elif not text and images and rect.width >= 15 and rect.height >= 6:
                            # A closed raster cell supplies geometry but its OCR is
                            # provisional. Never materialize a fact from this page.
                            issue = "drawing_table_requires_review"
                            if cell_ocr_budget == 0:
                                break
                            cell_ocr_budget -= 1
                            try:
                                values, _ = ocr_regions(page, "table_cell", rect, "schedule")
                            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                                continue
                            for value in values:
                                if any(ch.isalnum() for ch in value.text):
                                    regions.append(value)
                    if not any(item.kind == "table_cell" and
                               pymupdf.Rect(item.box).intersects(pymupdf.Rect(displayed(clip))) for item in regions):
                        issue = "drawing_table_unresolved"
                for table in found_tables:
                    label = "legend" if any(
                        re.search(r"\b(?:legend|symbol|symbology)\b", t, re.I)
                        for t, b in lines if b.intersects(pymupdf.Rect(table.bbox))
                    ) else "schedule"
                    for row, values in zip(table.rows, table.extract(), strict=True):
                        for cell, text in zip(row.cells, values, strict=True):
                            if cell and text and (box := displayed(cell)) and (tuple(box),text) not in cells:
                                cells.add((tuple(box),text))
                                regions.append(Region("table_cell", "pdf_table", text, box, label))
            except (RuntimeError, ValueError):
                issue = "table_extraction_failed"
        table_text = {}
        for item in regions:
            if item.kind == "table_cell":
                table_text.setdefault(text_key(item.text), []).append(item.box)
        regions = [item for item in regions if item.kind == "table_cell" or not any(
            same_region(item.box, box) for box in table_text.get(text_key(item.text), ()))]
        for crop in crops:
            try:
                found, uncertain = ocr_regions(page, "drawing_callout", crop.box, crop.category)
                if uncertain or not found:
                    issue = "unreadable_or_uncertain_ocr"
                for item in found:
                    if not any(char.isalnum() for char in item.text):
                        issue = "unreadable_or_uncertain_ocr"
                        continue
                    if item.box and not any(text_key(item.text)==text_key(other.text) and
                                             same_region(item.box, other.box) for other in regions):
                        regions.append(item)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                issue = "ocr_unavailable"
    finally:
        page.set_rotation(rotation)
    for item in regions:
        item.text = item.text.replace(chr(0), chr(0xfffd))
        if chr(0xfffd) in item.text:
            issue = "unreadable_pdf_text"
    return regions, issue or (None if regions else "no_readable_content")


def extract_page(page, role, layout=(), *, selected_page=False):
    if role in DRAWINGS:
        return extract_drawing(page)
    kind = "passage"
    rotation = page.rotation
    matrix, display = page.rotation_matrix, page.rect

    def displayed(rect):
        return normalized_box(pymupdf.Rect(rect) * matrix, display.width, display.height)

    # PyMuPDF's text and table coordinates are crop-relative, in the unrotated page.
    page.set_rotation(0)
    regions = []
    table_boxes = []
    issue = None
    try:
        try:
            for table in page.find_tables(use_layout=False).tables:
                table_boxes.append(pymupdf.Rect(table.bbox))
                for row, values in zip(table.rows, table.extract(), strict=True):
                    for cell, text in zip(row.cells, values, strict=True):
                        if cell and text and text.strip() and (box := displayed(cell)):
                            regions.append(Region("table_cell", "pdf_table", text.strip(), box))
        except (RuntimeError, ValueError):
            issue = "table_extraction_failed"
            table_boxes.clear()
        flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        for block in page.get_text("dict", flags=flags)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span["text"] for span in line["spans"]).strip()
                rect = pymupdf.Rect(line["bbox"])
                if text and not any(rect in table for table in table_boxes) and (box := displayed(rect)):
                    regions.append(Region(kind, "pdf_text", text, box))
        add_document_layout(page, regions, layout, displayed)
        # A text header outside a raster area cannot stand in for reading that area.
        threshold = 0.01 if role in DRAWINGS else 0.1
        images = []
        image_crops = []
        for image in page.get_image_info():
            box = displayed(image["bbox"])
            if box and pymupdf.Rect(box).get_area() >= threshold:
                images.append(box)
                if selected_page:
                    clip = (pymupdf.Rect(image["bbox"]) * matrix) & display
                    zoom = (image["width"] * image["height"] / clip.get_area()) ** 0.5
                    image_crops.append((clip, zoom))
    finally:
        page.set_rotation(rotation)

    if images or not regions:
        try:
            if image_crops:
                ocr = []
                low_confidence = len(image_crops) > 8
                for clip, zoom in image_crops[:8]:
                    lines, uncertain = ocr_regions(page, kind, clip, max_zoom=zoom)
                    low_confidence |= uncertain or not lines
                    ocr.extend(lines)
            else:
                ocr, low_confidence = ocr_regions(page, kind)
            native_regions = {}
            for region in regions:
                native_regions.setdefault(text_key(region.text), []).append(region.box)
            regions.extend(item for item in ocr if not any(
                same_region(item.box, box) for box in native_regions.get(text_key(item.text), ())
            ))
            read_boxes = [pymupdf.Rect(item.box) for item in regions]
            if (not ocr or low_confidence or any(
                not any((pymupdf.Rect(image) & box).get_area() >= box.get_area() / 2 for box in read_boxes)
                for image in images
            )):
                issue = "unreadable_or_uncertain_ocr"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            issue = "ocr_unavailable"
    for region in regions:
        region.text = region.text.replace("\x00", "\ufffd")
    if any("\ufffd" in region.text for region in regions):
        issue = "unreadable_pdf_text"
    if not regions and issue is None:
        issue = "no_readable_content"
    return regions, issue


def insert_anchor(conn, document, index, *, region=None):
    anchor_id = uuid4()
    conn.execute(
        """INSERT INTO evidence_anchor (id, revision_id, document_id, page_index, kind, method, raw_text, region, drawing_category)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (anchor_id, document["revision_id"], document["id"], index,
         region.kind if region else "page", region.method if region else "inventory",
         region.text if region else None, region.box if region else None, region.category if region else None),
    )
    return anchor_id


def insert_fact_version(conn, revision_id, fact_id, version, raw, value, unit, evidence_ids):
    fact = conn.execute(
        """INSERT INTO fact_version (revision_id, fact_id, version, raw_value, normalized_value, unit)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING *""",
        (revision_id, fact_id, version, raw, value, unit),
    ).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO fact_evidence VALUES (%s, %s, %s, %s)",
            [(revision_id, fact_id, version, evidence_id) for evidence_id in evidence_ids],
        )
    return {**fact, "normalized_value": str(fact["normalized_value"]), "evidence_ids": evidence_ids}


def extract_document(conn, document_id):
    document = conn.execute(
        """SELECT d.*, r.parser_version FROM revision_document d JOIN revision r ON r.id = d.revision_id
           WHERE d.id = %s""", (document_id,),
    ).fetchone()
    selected = document["source_pages"]
    if (document["parser_version"] not in (PARSER_VERSION, SCOPED_PARSER_VERSION)
            or (selected and document["parser_version"] != SCOPED_PARSER_VERSION)):
        raise ValueError("Parser configuration changed after sealing")
    path = verified_source(document["source_sha256"])
    layout = {}
    layout_unavailable = False
    if not selected and docling_layout.MODELS and document["role"] not in DRAWINGS:
        try:
            layout = docling_layout.bounded_layout(path)
        except Exception as exc:
            log.warning("Docling layout unavailable for document %s (%s)", document_id, type(exc).__name__)
            layout_unavailable = True
    with pymupdf.open(path) as pdf:
        pages = (pdf[number - 1] for number in selected) if selected else pdf
        for page in pages:
            index = page.number
            try:
                regions, issue = extract_page(page, document["role"], layout.get(index, ()), selected_page=bool(selected))
            except Exception as exc:
                log.warning("Page %s of %s failed (%s)", index, document_id, type(exc).__name__)
                regions, issue = [], "page_parse_failed"
            if layout_unavailable and issue is None:
                issue = "layout_unavailable"
            for region in regions:
                anchor = insert_anchor(conn, document, index, region=region)
                # An OCR or text fragment on a page requiring review remains visible as evidence.
                match = MEASUREMENT.fullmatch(region.text)
                if not issue and match:
                    raw_value, unit = match.groups()
                    fact_id = uuid4()
                    conn.execute("INSERT INTO extraction_fact VALUES (%s, %s, 1)",
                                 (fact_id, document["revision_id"]))
                    insert_fact_version(conn, document["revision_id"], fact_id, 1, region.text,
                                        Decimal(raw_value), unit, [anchor])
            conn.execute("UPDATE page SET status = %s, issue = %s WHERE document_id = %s AND page_index = %s",
                         ("needs_review" if issue else "extracted", issue, document_id, index))
