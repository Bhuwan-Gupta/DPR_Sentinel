from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

fonts = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Sentinel", str(fonts / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("SentinelBold", str(fonts / "DejaVuSans-Bold.ttf")))


def render_report(snapshot):
    stream = BytesIO()
    run = snapshot["run"]
    title = "Engineering checks report" if run.get("engineering_date") else "Schedule comparison report"
    doc = SimpleDocTemplate(stream, pagesize=A4, topMargin=42, bottomMargin=48,
                            leftMargin=42, rightMargin=42, title=f"DPR Sentinel | {title}")
    styles = {
        "title": ParagraphStyle("title", fontName="SentinelBold", fontSize=20, leading=25, spaceAfter=10),
        "heading": ParagraphStyle("heading", fontName="SentinelBold", fontSize=12, leading=16,
                                  textColor=colors.HexColor("#144d63"), spaceBefore=12, spaceAfter=5, keepWithNext=True),
        "body": ParagraphStyle("body", fontName="Sentinel", fontSize=9, leading=13, spaceAfter=3),
        "source": ParagraphStyle("source", fontName="Sentinel", fontSize=8, leading=11, spaceAfter=4),
    }
    story = []

    def line(text, style="body"):
        story.append(Paragraph(escape(str(text)), styles[style]))

    line(title, "title")
    line(f'{snapshot["scope"].title()} scope · {snapshot["project"]} · {snapshot["revision"]}')
    line(f'Run {run["id"]} · Revision {run["revision_id"]}', "source")
    line(f'Manifest SHA-256 {run["manifest_sha256"]}', "source")
    line(f'Parser {run["parser_version"]} · Corpus {run["corpus_version"]}', "source")
    line(f'Comparison rule {run["rule_pack_version"]} · Exact equality after unit conversion')
    approval = snapshot["approval"]
    line(f'Approved by {approval["reviewer_id"]} on {approval["approved_at"]}. {approval["reason"]}', "source")
    if run.get("engineering_date"):
        line(f'Regulatory applicability date {run["engineering_date"]} · Snapshot {run["regulatory_version"]}', "source")
        if snapshot["scope"] == "draft" and (summary := run.get("impact_summary")):
            amounts = ", ".join(f'{currency} {net}' for currency, net in summary["totals"].items())
            line(f'Net estimated exposure {amounts or "unpriced"} · {summary.get("unpriced", 0)} unpriced'
                 f' · {summary.get("overlap", 0)} excluded overlaps.')
    line("Inspection coverage", "heading")
    line(", ".join(f"{count} {name.replace('_', ' ')}" for name, count in run["coverage"].items()))
    for error in run["errors"]:
        line(error["detail"])
    line(f'{snapshot["pending"]} pending officer review across this run. '
         f'{len(snapshot["items"])} results included.')
    for item in snapshot["items"]:
        line(item["title"], "heading")
        line(f'{item["status"].upper()} · {item["severity"]} · {item["deficiency"]}')
        line(f'Alignment {item.get("alignment") or "unknown"} · Carriageway {item.get("carriageway") or "unknown"}'
             f' · Station {item.get("station_label") or "unknown"}')
        line(item["suggested_action"])
        for rule in item.get("rule_approvals", []):
            line(f'Rule {rule["rule_code"]} v{rule["version"]} · Approval {rule["approval_id"]}'
                 f' · {rule["reviewer_id"]} on {rule["approved_at"]} · {rule["reason"]}', "source")
        if impact := item.get("impact"):
            if impact.get("candidate_quantity") is not None:
                line(f'({impact["candidate_quantity"]} - {impact["boq_quantity"]}) {impact["unit"]} × '
                     f'{impact["unit_rate"] if impact["unit_rate"] is not None else "unpriced"}')
            if impact["signed_exposure"] is not None:
                line(f'Estimated exposure {impact["currency"]} {impact["signed_exposure"]}'
                     f' · Rate source {impact["rate_source"]}')
            for assumption in impact["assumptions"]:
                line(assumption, "source")
        for f in item["compared_facts"]:
            line(f'{f["role"].title()} · {f["raw_value"]} · {f["normalized_value"]} {f["unit"]}'
                 f' · Fact {f["fact_id"]} v{f["version"]}', "source")
        for link in item["evidence_links"]:
            line(f'{link["role"].title()} · {link["label"]} · {link["raw_value"] or "Page evidence"}'
                 f' · Anchor {link["evidence_id"]}', "source")
            if link["role"] == "requirement":
                line(f'Effective {link["effective_from"]} to {link["effective_to"] or "open"}'
                     f' · SHA-256 {link["source_sha256"]} · {link["applicability"]}', "source")
        for event in item["reviews"]:
            line(f'Officer {event["reviewer_id"]} · {event["created_at"]} · v{event["new_version"]}'
                 f' · {event["decision"].upper()} · {event["reason"]}')
            if event["amendments"]:
                line(f'Amendment: {event["amendments"]["note"]}')
                if selected := event["amendments"].get("comparator_fact_id"):
                    line(f'Officer-selected comparator fact {selected}', "source")

    def footer(canvas, document):
        canvas.setFont("Sentinel", 8)
        canvas.drawString(42, 25, "DPR Sentinel  /  Officer review")
        canvas.drawRightString(A4[0] - 42, 25, str(document.page))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


def execute_export(conn, export):
    snapshot = conn.execute("SELECT snapshot FROM report_export WHERE id=%s", (export,)).fetchone()["snapshot"]
    conn.execute("UPDATE report_export SET content=%s,status='completed' WHERE id=%s",
                 (render_report(snapshot), export))
