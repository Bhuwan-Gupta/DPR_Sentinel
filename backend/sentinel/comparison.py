"""Deterministic cross-source comparisons. Inputs are localized, immutable anchors."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
import re

PACK = "schedule-equality-v1"
CORPUS = "sealed-sources-v1"
FIELDS = ("alignment", "carriageway", "chainage", "structure", "parameter")
COLUMNS = {key: key for key in (*FIELDS, "value")}
COLUMNS.update({"structure id": "structure", "station": "chainage", "measurement": "value"})
UNITS = {
    "mm": ("m", -3), "cm": ("m", -2), "m": ("m", 0), "km": ("m", 3),
    "m²": ("m²", 0), "m2": ("m²", 0), "m³": ("m³", 0), "m3": ("m³", 0),
    "kg": ("kg", 0), "t": ("kg", 3), "%": ("%", 0), "°": ("°", 0),
    "MPa": ("MPa", 0), "kN": ("kN", 0),
}
MEASURE = re.compile(r"([+-]?[0-9]{1,18}(?:\.[0-9]{1,9})?)\s*(" + "|".join(UNITS) + ")")
MISSING = {"", "-", "--", "—", "?", "unknown", "n/a", "na", "nil", "none", "unspecified",
           "tbd", "not available", "not applicable", "ditto", "as above"}


def key(text):
    return " ".join(text.split()).casefold()


def labeled_fields(text, columns=COLUMNS, required=("parameter",)):
    """One complete, delimited callout. Never inherit context from nearby prose."""
    fields = {}
    for part in re.split(r"[|;]", text):
        pair = re.fullmatch(r"\s*([^:=]+?)\s*[:=]\s*(.*?)\s*", part)
        if not pair or (name := columns.get(key(pair[1]))) is None or name in fields:
            return {}
        fields[name] = pair[2]
    return fields if all(name in fields for name in required) and len(fields) > 1 else {}


def station(text):
    value = key(text)
    if m := re.fullmatch(r"(?:km\s*)?(\d{1,9})\+(\d{3}(?:\.\d{1,6})?)", value):
        return Decimal(m[1]) * 1000 + Decimal(m[2])
    if m := re.fullmatch(r"(\d{1,12}(?:\.\d{1,6})?)\s*(km|m)", value):
        return Decimal(m[1]).scaleb(3 if m[2] == "km" else 0)
    return None


def identity(fields):
    values = [key(fields.get(f, "")) for f in FIELDS]
    values[2] = station(values[2])
    return tuple(None if v in MISSING else v for v in values)


def source_box(anchor):
    x, y, r, b = anchor["region"]
    if anchor.get("drawing_category"):
        # These cells were detected on the upright sheet.
        return x, y, r, b
    # Return to unrotated normalized coordinates before grouping PDF table cells.
    return {0: (x, y, r, b), 90: (y, 1-r, b, 1-x),
            180: (1-r, 1-b, 1-x, 1-y), 270: (1-b, x, 1-y, r)}[anchor["rotation"]]


def table_records(anchors, aliases=COLUMNS, required=("parameter", "value"), primary="value"):
    rows = defaultdict(list)
    for a in anchors:
        if a["method"] == "pdf_table":
            x, y, r, b = (round(n, 6) for n in source_box(a))
            rows[y, b].append((x, r, a))
    headers = defaultdict(list)
    for (y, b), cells in sorted(rows.items()):
        # Abutting cells form a row. Disjoint tables on the same page stay separate.
        groups = []
        for cell in sorted(cells, key=lambda c: c[:2]):
            if not groups or groups[-1][-1][1] != cell[0]:
                groups.append([])
            groups[-1].append(cell)
        for group in groups:
            bounds = tuple((x, r) for x, r, _ in group)
            items = [a for _, _, a in group]
            names = [aliases.get(key(a["raw_text"])) for a in items]
            if all(name in names for name in required):
                recognized = [name for name in names if name]
                if len(set(recognized)) == len(recognized):
                    headers[b].append((bounds, names, items))
        for bounds, columns, headings in headers.get(y, []):
            within = [(x,r,a) for x,r,a in cells if x < bounds[-1][1] and r > bounds[0][0]]
            if not within or any((x,r) not in bounds for x,r,_ in within):
                continue
            by_name = {columns[bounds.index((x,r))]: a for x,r,a in within}
            labels = {aliases.get(key(a["raw_text"])) for _,_,a in within}
            if all(name in labels for name in required):
                continue
            headers[b].append((bounds, columns, headings))
            fields = {name: a["raw_text"] for name,a in by_name.items() if name}
            if None in by_name:
                # An extra column can distinguish design options or construction phases.
                fields["unmapped_column"] = True
            anchor = by_name.get(primary) or by_name.get(required[0]) or within[0][2]
            yield fields, anchor, [a for _,_,a in within] + headings


def page_records(anchors, facts):
    used = set()
    for fields, a, context in table_records(anchors):
        used.update(item["id"] for item in context)
        if labeled_fields(a["raw_text"]):
            fields["unmapped_column"] = True
        yield record(fields, a, context, facts.get(a["id"]) if "value" in fields else None)
    for a in anchors:
        if a["id"] in used:
            continue
        if fields := labeled_fields(a["raw_text"]):
            yield record(fields, a, [a], facts.get(a["id"]))
        elif a["id"] in facts:
            yield record({}, a, [a], facts[a["id"]])


def record(fields, anchor, context, fact):
    return {"fields": fields, "identity": identity(fields), "anchor": anchor,
            "context": context, "fact": fact}


def canonical(fact):
    if not fact or fact["unit"] not in UNITS:
        return None
    if fact.get("localized_support") is False:
        return None
    unit, places = UNITS[fact["unit"]]
    return Decimal(fact["normalized_value"]).scaleb(places), unit


def compatible(left, right):
    shared = [(a,b) for a,b in zip(left,right,strict=True) if a is not None and b is not None]
    return bool(shared) and all(a == b for a,b in shared)


def compare(rows):
    schedules = [row for row in rows if row["anchor"]["role"] == "schedule"]
    references = [row for row in rows if row["anchor"]["role"] != "schedule"]
    for observed in schedules:
        ident = observed["identity"]
        candidates = [r for r in references if compatible(ident, r["identity"])
                      and r["anchor"]["source_sha256"] != observed["anchor"]["source_sha256"]]
        others = [s for s in schedules if s is not observed and compatible(ident, s["identity"])]
        if observed["fields"].get("unmapped_column") or any(r["fields"].get("unmapped_column") for r in candidates):
            outcome, basis = "insufficient_evidence", "A populated table column may qualify the entity or measurement."
        elif None in ident:
            outcome, basis = "insufficient_evidence", "Schedule identity is incomplete or its station is unresolved."
        elif len(candidates) > 1 or others:
            outcome, basis = "ambiguous", "Multiple compatible source rows require officer identification."
        elif not candidates:
            outcome, basis = "insufficient_evidence", "No compatible row in an independent reference was identified in the inspected sources."
        elif candidates[0]["identity"] != ident:
            outcome, basis = "insufficient_evidence", "The reference lacks a complete matching identity."
        else:
            left, right = canonical(observed["fact"]), canonical(candidates[0]["fact"])
            if not left or not right or left[1] != right[1]:
                outcome, basis = "insufficient_evidence", "A measurement lacks localized support, is missing, or has incompatible units."
            else:
                outcome = "equivalent" if left == right else "mismatch"
                basis = (f"Same alignment, carriageway, station, structure and parameter. "
                         f"Compared {left[0]:f} {left[1]} with {right[0]:f} {right[1]} at zero tolerance.")
        yield finding(observed, candidates, others, outcome, basis)


def finding(row, candidates, others, outcome, basis):
    fields = row["fields"]
    anchor = row["anchor"]
    # File hash, page and displayed geometry also distinguish duplicate rows across runs.
    source = [anchor["source_sha256"], anchor["page_index"], anchor["region"], anchor["raw_text"]]
    issue_key = sha256(json.dumps(source, ensure_ascii=False).encode()).hexdigest()
    facts, links = [], {}
    for item in [row, *others, *candidates]:
        role = "observed" if item["anchor"]["role"] == "schedule" else "comparator"
        fact = item["fact"]
        citations = item["context"]
        if fact:
            facts.append({k: v for k, v in fact.items() if k != "citations"} | {"role": role})
            citations = [item["anchor"], *fact["citations"], *citations]
        for a in citations:
            links[role, a["id"]] = {"role": role, "evidence_id": a["id"], "raw_value": a["raw_text"],
                                    "label": f'{a["filename"]} · p. {a["printed_label"]}',
                                    "source_sha256": a["source_sha256"], "page_index": a["page_index"]}
    def value(item):
        return item["fact"]["raw_value"] if item["fact"] else item["fields"].get("value")
    title = {"equivalent": "Equivalent measurements", "mismatch": "Measurement mismatch",
             "ambiguous": "Ambiguous entity match", "insufficient_evidence": "Insufficient evidence"}[outcome]
    action = {"equivalent": "No discrepancy in this pair.", "mismatch": "Reconcile the two cited measurements.",
              "ambiguous": "Identify the intended entity and document the decision.",
              "insufficient_evidence": "Verify the missing identity, source or measurement."}[outcome]
    return {"issue_key": issue_key, "outcome": outcome, "title": f'{title} · {fields.get("structure", "Unidentified structure")} · {fields.get("parameter", "Unidentified parameter")}',
            "severity": "Advisory", "deficiency": basis, "applicability_basis": basis,
            "suggested_action": action, "rule_code": PACK, "rule_version": PACK,
            "alignment": fields.get("alignment"), "carriageway": fields.get("carriageway"),
            "station_label": fields.get("chainage"), "structure_key": fields.get("structure"),
            "observed_value": value(row), "comparator_value": value(candidates[0]) if len(candidates) == 1 else None,
            "compared_facts": facts, "evidence_links": list(links.values()),
            "evidence_ids": list(dict.fromkeys(link["evidence_id"] for link in links.values()))}
