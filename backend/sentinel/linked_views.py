"""Read models over sealed source anchors and completed, pinned findings."""

from collections import defaultdict
from decimal import Decimal
import re
from uuid import NAMESPACE_URL, uuid5

from .comparison import COLUMNS, MEASURE, MISSING, UNITS, key, labeled_fields, station, table_records
from .engineering import BOQ_COLUMNS

MAX_ANCHORS = 8000
MAX_OBSERVATIONS = 800
LOCATION_COLUMNS = COLUMNS | BOQ_COLUMNS | {
    "start chainage": "chainage", "start station": "chainage",
    "end chainage": "end_chainage", "end station": "end_chainage",
    "station equation": "equation",
}


def stable(*parts):
    return str(uuid5(NAMESPACE_URL, repr(("dpr-sentinel-m5", *parts))))


def present(value):
    return key(value or "") not in MISSING


def located(fields):
    return all(present(fields.get(f)) for f in ("alignment", "carriageway"))


def source_record(fields, anchor, citations):
    start_label = fields.get("chainage")
    equation = fields.get("equation")
    start = station(start_label or "")
    end_label = fields.get("end_chainage")
    end = station(end_label or "")
    unresolved = "equation" in fields or bool(start_label and start is None)
    if end_label is not None and (start is None or end is None or end < start):
        unresolved = True
    if unresolved:
        start = end = None
    identity = None
    if located(fields) and present(fields.get("structure")) and start is not None and not fields.get("unmapped_column"):
        identity = (key(fields["alignment"]), key(fields["carriageway"]), format(start.normalize(), "f"),
                    format(end.normalize(), "f") if end is not None else "", key(fields["structure"]))
    label = " – ".join(filter(None, (start_label, end_label)))
    label = " · ".join(dict.fromkeys(filter(None, (label, equation))))
    return {"fields": fields, "anchor": anchor, "citations": citations, "identity": identity,
            "start": start, "end": end, "station_label": label or None, "unresolved": unresolved}


def page_rows(anchors):
    # OCR-uncertain pages remain evidence, but never become engineering rows here.
    anchors = [a for a in anchors if a.get("page_status", "extracted") == "extracted"]
    used = set()
    for required, primary in (
        (("parameter", "value"), "value"),
        (("kind", "item", "amount"), "amount"),
        (("structure", "chainage"), "chainage"),
        (("structure", "equation"), "equation"),
    ):
        for fields, anchor, context in table_records(anchors, LOCATION_COLUMNS, required, primary):
            if anchor["id"] in used:
                continue
            used.update(a["id"] for a in context)
            yield source_record(fields, anchor, context)
    for anchor in anchors:
        if anchor["id"] in used or anchor["method"] == "pdf_table":
            continue
        fields = labeled_fields(anchor["raw_text"], LOCATION_COLUMNS, ("structure",))
        if not fields and anchor["role"] in ("boq", "estimate"):
            fields = labeled_fields(anchor["raw_text"], LOCATION_COLUMNS, ("kind", "item"))
        if not fields:
            fields = labeled_fields(anchor["raw_text"], LOCATION_COLUMNS, ("equation",))
        if fields:
            yield source_record(fields, anchor, [anchor])


def read_snapshot(conn, revision, run_id):
    anchors = conn.execute(
        """SELECT a.id::text,d.id AS document_id,d.role,d.source_sha256,d.filename,a.page_index,a.method,a.raw_text,
                  a.region,a.drawing_category,p.rotation,p.printed_label,p.status AS page_status,p.issue AS page_issue
           FROM revision_document d JOIN evidence_anchor a ON a.document_id=d.id
           JOIN page p ON p.document_id=d.id AND p.page_index=a.page_index
           WHERE a.revision_id=%s AND a.region IS NOT NULL AND p.status IN ('extracted','needs_review')
           ORDER BY d.role,d.source_sha256,a.page_index,a.region,a.id LIMIT %s""",
        (revision["id"], MAX_ANCHORS + 1),
    ).fetchall()
    pages = defaultdict(list)
    truncated = len(anchors) > MAX_ANCHORS
    if truncated:
        last = anchors[MAX_ANCHORS]
        anchors = [a for a in anchors[:MAX_ANCHORS] if (a["document_id"], a["page_index"]) !=
                   (last["document_id"], last["page_index"])]
    for a in anchors:
        pages[a["document_id"], a["page_index"]].append(a)
    rows = [row for page in pages.values() for row in page_rows(page)]
    review_page_count = sum(any(a["page_status"] == "needs_review" for a in values)
                            for values in pages.values())
    rows = list(rows)
    run = conn.execute(
        """SELECT id,rule_pack_version,corpus_version,parser_version,regulatory_version,
                  engineering_date,errors FROM analysis_run
           WHERE revision_id=%s AND status='completed' AND (%s::uuid IS NULL OR id=%s)
           ORDER BY created_at DESC,id DESC LIMIT 1""",
        (revision["id"], run_id, run_id),
    ).fetchone()
    observations = []
    if run:
        observations = conn.execute(
            """SELECT o.id::text,o.status,o.finding,
                      ARRAY(SELECT r.clause_id::text FROM observation_requirement r
                            WHERE r.observation_id=o.id) AS clauses
               FROM observation o WHERE revision_id=%s AND run_id=%s ORDER BY o.id LIMIT %s""",
            (revision["id"], run["id"], MAX_OBSERVATIONS + 1),
        ).fetchall()
    notes = []
    coverage = revision["coverage"]
    if coverage["pending"] or coverage["needs_review"] or coverage["failed"]:
        notes.append("Some pages are pending, unreadable or failed. See Evidence & Facts for coverage.")
    if review_page_count:
        notes.append("Localized source labels from review pages remain flagged as needs review; they are not promoted to engineering facts.")
    parsed = {(r["anchor"]["document_id"], r["anchor"]["page_index"]) for r in rows}
    if len(parsed) < coverage["extracted"]:
        notes.append("Some extracted pages had no supported labeled engineering rows.")
    if truncated or len(observations) > MAX_OBSERVATIONS:
        notes.append("The source or finding limit was reached. Coverage is partial.")
    if not run:
        notes.append("Run checks to include pinned observations and financial impact.")
    elif run["errors"]:
        notes.append("The selected run reported gaps. See Observations & Impact for run coverage.")
    return {"revision": revision, "rows": rows, "anchors": anchors, "run": run,
            "observations": observations[:MAX_OBSERVATIONS], "notes": notes, "partial": bool(notes)}


def row_label(row):
    f = row["fields"]
    if f.get("kind") == "item" and present(f.get("item")):
        return " · ".join(filter(None, (f.get("group"), f["item"])))
    return " · ".join(filter(None, (f.get("structure"), f.get("parameter"), row["station_label"]))) or "Source row"


def observation_anchor(observation):
    finding = observation["finding"]
    for role in ("observed", "comparator", "requirement"):
        evidence = [link["evidence_id"] for link in finding["evidence_links"] if link["role"] == role]
        if evidence:
            preferred = next((i for fact in finding.get("compared_facts", []) if fact["role"] == role
                              for i in fact["evidence_ids"] if i in evidence), None)
            return preferred or evidence[0]
    return None


def evidence_graph(snapshot):
    """Conservative graph for localized evidence without a supported engineering row."""
    nodes, edges = {}, {}
    revision = str(snapshot["revision"]["id"])
    for anchor in snapshot.get("anchors", []):
        evidence_id = anchor["id"]
        status = "needs_review" if anchor.get("page_status") == "needs_review" else "source"
        page_id = stable(revision, "source-page", anchor["document_id"], anchor["page_index"])
        page = nodes.setdefault(page_id, {
            "id": page_id, "label": f'{anchor["filename"]} · p. {anchor["printed_label"]}',
            "kind": "source_page", "status": status, "evidence_id": evidence_id,
            "evidence_ids": [],
            "metadata": {"page_status": anchor.get("page_status"), "issue": anchor.get("page_issue"),
                         "role": anchor["role"], "source_sha256": anchor["source_sha256"]},
        })
        if evidence_id not in page["evidence_ids"]:
            page["evidence_ids"].append(evidence_id)
        text = (anchor.get("raw_text") or "").strip()
        nodes[evidence_id] = {
            "id": evidence_id, "label": (text[:157] + "…") if len(text) > 160 else text or "Unlabeled source evidence",
            "kind": "source_evidence", "status": status, "evidence_id": evidence_id,
            "evidence_ids": [evidence_id],
            "metadata": {"filename": anchor["filename"], "printed_page": anchor["printed_label"],
                         "page_status": anchor.get("page_status"), "issue": anchor.get("page_issue"),
                         "method": anchor["method"], "drawing_category": anchor.get("drawing_category"),
                         "source_sha256": anchor["source_sha256"]},
        }
        edge_id = stable(page_id, evidence_id, "contains localized evidence")
        edges[edge_id] = {
            "id": edge_id, "source": page_id, "target": evidence_id,
            "label": "contains localized evidence", "evidence_id": evidence_id,
            "evidence_ids": [evidence_id],
            "match_basis": "Direct page-to-anchor provenance; no engineering identity inferred.",
            "status": status,
        }
    return nodes, edges


def graph_records(snapshot):
    nodes, edges = {}, {}
    revision = str(snapshot["revision"]["id"])
    by_evidence = defaultdict(set)
    identities = {}

    def link(source, target, label, anchors, basis, status):
        if not anchors:
            return
        id_ = stable(source, target, label)
        edges[id_] = {"id": id_, "source": source, "target": target, "label": label,
                      "evidence_id": anchors[0], "evidence_ids": anchors, "match_basis": basis, "status": status}

    for row in snapshot["rows"]:
        a, f = row["anchor"], row["fields"]
        kind = {"schedule": "schedule_row", "drawing": "drawing", "gad": "drawing",
                "boq": "boq_item", "estimate": "estimate_item"}.get(a["role"], "source_row")
        citations = list(dict.fromkeys([a["id"], *(c["id"] for c in row["citations"])]))
        id_ = a["id"]
        nodes[id_] = {"id": id_, "label": row_label(row), "kind": kind, "evidence_id": id_,
                      "evidence_ids": citations, "status": "source",
                      "metadata": {k: f[k] for k in ("alignment", "carriageway", "structure", "item", "group")
                                   if k in f}}
        for cite in row["citations"]:
            if cite["id"] == id_ or key(cite["raw_text"]) not in LOCATION_COLUMNS:
                by_evidence[cite["id"]].add(id_)
        if row["identity"]:
            entity = stable(revision, row["identity"])
            identities[row["identity"]] = entity
            nodes.setdefault(entity, {"id": entity, "label": f["structure"], "kind": "structure", "status": "source",
                                      "evidence_id": id_, "metadata": nodes[id_]["metadata"] | {
                                          "station": row["station_label"]}})
            link(entity, id_, "source identifies structure", citations,
                 "Explicit alignment, carriageway, station and structure fields in the cited row.", "source")
    for obs in snapshot["observations"]:
        f, id_ = obs["finding"], obs["id"]
        status = ("ambiguous" if f["outcome"] == "ambiguous" else
                  "unresolved" if f["outcome"] == "insufficient_evidence" else obs["status"])
        nodes[id_] = {"id": id_, "label": f["title"], "kind": "observation", "observation_id": id_,
                      "evidence_id": observation_anchor(obs), "status": status, "impact": f.get("impact"),
                      "metadata": {"alignment": f.get("alignment"), "carriageway": f.get("carriageway"),
                                   "Officer status": obs["status"]}}
        links_by_row = defaultdict(list)
        for evidence in f["evidence_links"]:
            cite, role = evidence["evidence_id"], evidence["role"]
            if role == "requirement":
                if cite not in obs["clauses"]:
                    continue
                nodes.setdefault(cite, {"id": cite, "kind": "clause", "label": evidence["label"], "evidence_id": cite})
                link(id_, cite, role, [cite], f["applicability_basis"], status)
                continue
            for row_id in by_evidence[cite]:
                links_by_row[row_id, role].append(cite)
            if not by_evidence[cite]:
                nodes.setdefault(cite, {"id": cite, "kind": "evidence", "label": evidence["label"], "evidence_id": cite})
                link(id_, cite, role, [cite], f["applicability_basis"], status)
        for (row_id, role), citations in links_by_row.items():
            if row_id in citations:
                citations = [row_id, *(i for i in citations if i != row_id)]
            link(id_, row_id, role, citations, f["applicability_basis"], status)
        identity = source_record({"alignment": f.get("alignment") or "", "carriageway": f.get("carriageway") or "",
                                  "chainage": f.get("station_label") or "", "structure": f.get("structure_key") or ""},
                                 None, [])["identity"]
        if entity := identities.get(identity):
            link(entity, id_, "observation", [observation_anchor(obs)] if observation_anchor(obs) else [],
                 f["applicability_basis"], status)
    if not nodes and snapshot.get("anchors"):
        return evidence_graph(snapshot)
    return nodes, edges


def marker(row, *, observation=None):
    f, a = row["fields"], row["anchor"]
    if not located(f) or not row["station_label"]:
        return None
    result = {"id": a["id"], "label": row_label(row), "kind": "equation" if "equation" in f else "structure",
              "alignment": key(f["alignment"]), "carriageway": key(f["carriageway"]),
              "station_label": row["station_label"], "start_m": row["start"], "end_m": row["end"],
              "unresolved_equation": row["unresolved"], "evidence_id": a["id"]}
    if observation:
        finding = observation["finding"]
        result.update(id=observation["id"], label=finding["title"], kind="observation",
                      severity=finding["severity"], observation_id=observation["id"], impact=finding.get("impact"))
    return result


_SOURCE_STATION = re.compile(r"(?<!\d)(?:km\s*)?(\d{1,9}\+\d{3}(?:\.\d{1,6})?)(?!\d)", re.I)


def source_station_markers(snapshot):
    """Expose literal station strings as cited source markers, not inferred assets."""
    row_anchor_ids = {row["anchor"]["id"] for row in snapshot.get("rows", [])}
    for anchor in snapshot.get("anchors", []):
        if anchor["id"] in row_anchor_ids:
            continue
        text = (anchor.get("raw_text") or "").strip()
        if anchor.get("drawing_category") != "station" and "chainage" not in text.casefold():
            continue
        matches = list(_SOURCE_STATION.finditer(text))
        if not matches:
            continue
        as_interval = (len(matches) >= 2 and "chainage" in text.casefold() and
                       re.search(r"\b(?:to|through|until)\b|[–—-]", text[matches[0].end():matches[1].start()], re.I))
        groups = [matches[:2]] if as_interval else [[match] for match in matches]
        for group in groups:
            start_label, end_label = group[0].group(1), group[-1].group(1)
            start, end = station(start_label), station(end_label) if len(group) == 2 else (None)
            label = f"{start_label} – {end_label}" if len(group) == 2 else start_label
            yield {
                "id": stable("source-station", anchor["id"], group[0].start()),
                "label": text[:180], "kind": "source_interval" if len(group) == 2 else "source_station",
                "alignment": "unassigned", "carriageway": "unspecified",
                "station_label": label, "start_m": start, "end_m": end,
                "unresolved_equation": False, "unresolved_location": True,
                "review_status": anchor.get("page_status"), "page_issue": anchor.get("page_issue"),
                "evidence_id": anchor["id"], "evidence_ids": [anchor["id"]],
                "source_sha256": anchor["source_sha256"], "filename": anchor["filename"],
                "printed_page": anchor["printed_label"],
            }


def chainage_records(snapshot):
    for row in snapshot["rows"]:
        if not row["fields"].get("unmapped_column") and (m := marker(row)):
            yield m
    for obs in snapshot["observations"]:
        if obs["status"] in ("agreed", "dismissed"):
            continue
        f = obs["finding"]
        fields = {"alignment": f.get("alignment") or "", "carriageway": f.get("carriageway") or "",
                  "chainage": f.get("station_label") or ""}
        if evidence := observation_anchor(obs):
            if m := marker(source_record(fields, {"id": evidence}, []), observation=obs):
                yield m
    yield from source_station_markers(snapshot)


def measurement(value):
    if match := MEASURE.fullmatch(value):
        unit, exponent = UNITS[match[2]]
        return Decimal(match[1]).scaleb(exponent), unit
    if re.fullmatch(r"[+-]?[0-9]{1,27}(?:\.[0-9]{1,9})?", value):
        return Decimal(value)
    return key(value)


def revision_fields(snapshot):
    groups = defaultdict(list)
    for row in snapshot["rows"]:
        f, a = row["fields"], row["anchor"]
        role = a["role"]
        if f.get("kind", "").casefold() == "item" and present(f.get("item")) and present(f.get("group")):
            entity = (role, key(f["group"]), key(f["item"]))
            fields = ("quantity", "unit", "rate", "amount", "currency")
        elif row["identity"] and present(f.get("parameter")):
            entity = (role, *row["identity"], key(f["parameter"]))
            fields = ("value",)
        else:
            continue
        if f.get("unmapped_column"):
            continue
        for field in fields:
            if present(f.get(field)):
                # A ruled row's individual field is preferred to the row's primary cell.
                expected = f[field]
                matches = [c for c in row["citations"] if c["raw_text"] == expected]
                cite = matches[0] if len(matches) == 1 else a
                groups[entity, field].append({"value": expected, "anchor": cite})
    return groups


def observation_fields(snapshot):
    groups = defaultdict(list)
    source_keys = defaultdict(set)
    for (entity, _), fields in revision_fields(snapshot).items():
        for item in fields:
            source_keys[item["anchor"]["id"]].add(entity)
    for obs in snapshot["observations"]:
        f = obs["finding"]
        kind = f.get("check_kind", "comparison")
        if kind == "comparison":
            # The cited schedule row supplies the parameter and full original identity.
            matches = {entity for link in f["evidence_links"] if link["role"] == "observed"
                       for entity in source_keys[link["evidence_id"]] if entity[0] == "schedule"}
            if len(matches) != 1:
                entity = ("unresolved identity", obs["id"])
            else:
                entity = next(iter(matches))
            ids = ("comparison", *entity)
        elif kind == "geometry" and present(f.get("structure_key")) and located(f) and station(f.get("station_label") or "") is not None:
            ids = (kind, key(f["alignment"]), key(f["carriageway"]), key(f["structure_key"]),
                   str(station(f["station_label"]).normalize()), key(f["title"]), f.get("rule_code") or "")
        elif kind in ("impact", "rate"):
            # Historical issue keys identify the item code. The cited rows also establish its group.
            items = {entity[1:] for link in f["evidence_links"] if link["role"] == "observed"
                     for entity in source_keys[link["evidence_id"]] if entity[0] in ("boq", "estimate")}
            ids = ((kind, *next(iter(items)), f.get("rule_code") or "") if len(items) == 1 else
                   (kind, "unresolved identity", obs["id"]))
        elif kind == "completeness":
            ids = (kind, key(f["title"]), f.get("rule_code") or "")
        else:
            entity = {entity for link in f["evidence_links"] if link["role"] == "observed"
                      for entity in source_keys[link["evidence_id"]]}
            ids = (kind, *next(iter(entity)), key(f["title"])) if len(entity) == 1 else (
                kind, "unresolved identity", obs["id"])
        groups[ids].append(obs)
    return groups


def describe(item):
    if item is None:
        return None
    finding = item["finding"]
    value = " / ".join(filter(None, (finding.get("observed_value"), finding.get("comparator_value"))))
    return f'{finding["title"]}: {value}' if value else finding["title"]


def signature(obs):
    f = obs["finding"]
    impact = f.get("impact") or {}
    return (f["outcome"], f["severity"],
            *(measurement(f.get(k) or "") for k in ("observed_value", "comparator_value")),
            *(impact.get(k) for k in ("currency", "pricing_status", "overlap_group")),
            measurement(impact.get("signed_exposure") or ""))


def diff_records(base, target, ruleset_changed):
    left, right = revision_fields(base), revision_fields(target)
    for ids in sorted(left.keys() | right.keys()):
        befores, afters = left.get(ids, []), right.get(ids, [])
        before, after = next(iter(befores), None), next(iter(afters), None)
        if len(befores) > 1 or len(afters) > 1:
            category, note = "unresolved", "Multiple source rows share this identity. Inspect the cited alternatives."
        elif not before:
            category, note = "added", "A supported field is present in the target."
        elif not after:
            category, note = "unresolved", "This field was not located in the target’s inspected sources."
        elif measurement(before["value"]) != measurement(after["value"]):
            category, note = "changed", None
        elif (before["anchor"]["page_index"], before["anchor"]["printed_label"]) != (
                after["anchor"]["page_index"], after["anchor"]["printed_label"]):
            category, note = "page_moved", "The normalized value agrees. The source page or printed label moved."
        else:
            continue
        yield {"id": stable("field", ids), "category": category, "entity_key": " · ".join(filter(None, ids[0])),
               "field": ids[1], "note": note, "base_value": before["value"] if before else None,
               "target_value": after["value"] if after else None,
               "base_evidence_id": before["anchor"]["id"] if before else None,
               "target_evidence_id": after["anchor"]["id"] if after else None,
               "base_evidence_ids": list(dict.fromkeys(v["anchor"]["id"] for v in befores)),
               "target_evidence_ids": list(dict.fromkeys(v["anchor"]["id"] for v in afters))}
    left, right = observation_fields(base), observation_fields(target)
    for ids in sorted(left.keys() | right.keys()):
        befores, afters = left.get(ids, []), right.get(ids, [])
        b, t = next(iter(befores), None), next(iter(afters), None)
        b_issue = b and b["status"] != "agreed"
        t_issue = t and t["status"] != "agreed"
        if not (b_issue or t_issue):
            continue
        if len(befores) > 1 or len(afters) > 1 or "unresolved identity" in ids:
            category, note = "unresolved", "The available citations do not identify one corresponding observation."
        elif b_issue and not t_issue:
            if t and not ruleset_changed and not (base["partial"] or target["partial"]):
                category, note = "potentially_resolved", "The corresponding pinned target check passed. Review both sources."
            else:
                category, note = "unresolved", "A matching pass under comparable rules and coverage is required."
        elif not b_issue:
            category, note = "added", ("The target run reports an issue. Review base coverage."
                                       if not b and base["partial"] else None)
        elif signature(b) != signature(t):
            category, note = "changed", None
        else:
            category, note = "persisted", "Matched by engineering identity and check. Page locations do not affect identity."
        display = (t or b)["finding"]["title"]
        if ids[0] == "comparison" and "unresolved identity" not in ids:
            display = " · ".join(filter(None, ids[1:]))
        yield {"id": stable("observation", ids), "category": category, "entity_key": display,
               "field": "observation", "note": note, "base_value": describe(b), "target_value": describe(t),
               "base_evidence_id": observation_anchor(b) if b else None,
               "target_evidence_id": observation_anchor(t) if t else None,
               "observation_id": t["id"] if t else None, "base_observation_id": b["id"] if b else None,
               "base_evidence_ids": list(dict.fromkeys(i for o in befores for i in o["finding"]["evidence_ids"])),
               "target_evidence_ids": list(dict.fromkeys(i for o in afters for i in o["finding"]["evidence_ids"]))}
