"""Source-backed checks over immutable run inputs."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json
import re

from .comparison import MISSING, UNITS, canonical, key, labeled_fields, table_records
from .regulatory_api import rule_clauses
from .storage import verified_source

ENGINE = "engineering-v1"
GEOMETRY_ROLES = {"schedule", "drawing", "gad", "report"}
BOQ_COLUMNS = {name: name for name in ("kind", "item", "group", "quantity", "unit", "rate", "amount", "currency")}
BOQ_COLUMNS.update({"item code": "item", "unit rate": "rate", "line amount": "amount"})
BOQ_KINDS = {"item", "subtotal", "total"}
NUMBER = re.compile(r"[+-]?\d{1,15}(?:\.\d{1,6})?")


def active_approvals(conn, project):
    return conn.execute(
        """SELECT r.id,d.id AS approval_id FROM regulatory_rule r JOIN regulatory_decision d
           ON d.rule_id=r.id AND d.decision='approve' WHERE r.project_id=%s AND NOT EXISTS (
               SELECT 1 FROM regulatory_decision later WHERE later.rule_id=r.id AND later.version>d.version)
           ORDER BY r.id""", (project,),
    ).fetchall()


def corpus_version(on_date, approvals):
    data = [ENGINE, str(on_date), [[str(a["id"]), str(a["approval_id"])] for a in approvals]]
    return sha256(json.dumps(data).encode()).hexdigest()


def pinned_rules(conn, run):
    rules = conn.execute(
        """SELECT r.*,d.id AS approval_id,d.reviewer_id,d.created_at AS approved_at,d.reason
           FROM run_regulatory_rule pin JOIN regulatory_rule r ON r.id=pin.rule_id
           JOIN regulatory_decision d ON d.id=pin.approval_id WHERE pin.run_id=%s ORDER BY r.code,r.version,r.id""",
        (run,),
    ).fetchall()
    hashes = set()
    for rule in rules:
        rule["clauses"] = rule_clauses(conn, rule["id"])
        hashes.update(c["source_sha256"] for c in rule["clauses"])
    for digest in hashes:
        verified_source(digest)
    return rules


def spec(rule):
    return rule["specification"]["specification"]


def effective(rule, on_date):
    return all(c["effective_from"] <= on_date and (c["effective_to"] is None or on_date <= c["effective_to"])
               for c in rule["clauses"])


def anchor_link(anchor, role):
    return {"role": role, "evidence_id": anchor["id"], "raw_value": anchor["raw_text"],
            "label": f'{anchor["filename"]} · p. {anchor["printed_label"]}',
            "source_sha256": anchor["source_sha256"], "page_index": anchor["page_index"],
            "document_role": anchor.get("role")}


def requirement_link(clause):
    item = anchor_link({**clause, "id": str(clause["id"])}, "requirement")
    item.update({"label": f'{clause["authority"]} · {clause["edition"]} · {clause["label"]} · p. {clause["printed_label"]}',
                 "edition_id": str(clause["edition_id"]), "authority": clause["authority"], "edition": clause["edition"],
                 "effective_from": str(clause["effective_from"]), "effective_to": (
                     str(clause["effective_to"]) if clause["effective_to"] else None),
                 "applicability": clause["applicability"]})
    return item


def finding(identifier, kind, title, outcome, detail, *, rules=(), anchors=(), row=None,
            observed=None, expected=None, impact=None):
    facts, links = [], {}
    fields = row["fields"] if row else {}
    if row:
        anchors = [*anchors, *row["context"]]
        if fact := row["fact"]:
            anchors.extend(fact["citations"])
            facts.append({k: v for k, v in fact.items() if k != "citations"} | {"role": "observed"})
    for anchor in anchors:
        links["observed", anchor["id"]] = anchor_link(anchor, "observed")
    approvals = []
    for rule in rules:
        approvals.append({"rule_id": str(rule["id"]), "rule_code": rule["code"], "version": rule["version"],
                          "approval_id": str(rule["approval_id"]), "reviewer_id": str(rule["reviewer_id"]),
                          "approved_at": rule["approved_at"].isoformat(), "reason": rule["reason"]})
        for clause in rule["clauses"]:
            clause_id = str(clause["id"])
            links["requirement", clause_id] = requirement_link(clause)
    rule = rules[0] if len(rules) == 1 else None
    rule_settings = rule["specification"] if rule else {}
    return {
        "issue_key": sha256(json.dumps([ENGINE, kind, identifier]).encode()).hexdigest(),
        "check_kind": kind, "outcome": outcome, "title": title, "deficiency": detail,
        "applicability_basis": detail, "severity": rule_settings.get("severity", "Advisory"),
        "suggested_action": ("Inspect the cited evidence and resolve the missing or conflicting inputs."
                             if outcome in ("insufficient_evidence", "ambiguous") else
                             rule_settings.get("corrective_action", "Inspect the cited line references.")),
        "rule_code": rule["code"] if rule else None, "rule_version": str(rule["version"]) if rule else None,
        "rule_approvals": approvals,
        "clause_ref": " · ".join(dict.fromkeys(c["label"] for r in rules for c in r["clauses"])) or None,
        "alignment": fields.get("alignment"), "carriageway": fields.get("carriageway"),
        "station_label": fields.get("chainage"), "structure_key": fields.get("structure"),
        "observed_value": observed, "comparator_value": expected, "compared_facts": facts,
        "evidence_links": list(links.values()), "evidence_ids": list(dict.fromkeys(link["evidence_id"] for link in links.values())),
        "impact": impact,
    }


def geometry_match(rule, row):
    definition = spec(rule)
    fields = row["fields"]
    if definition["document_role"] != row["anchor"]["role"] or key(definition["parameter"]) != row["identity"][-1]:
        return False
    station = row["identity"][2]
    minimum, maximum = definition.get("station_min_m"), definition.get("station_max_m")
    if station is not None and ((minimum is not None and station < Decimal(minimum)) or
                                (maximum is not None and station > Decimal(maximum))):
        return False
    return all(not definition.get(field) or key(fields.get(field, "")) in MISSING
               or key(fields[field]) == key(definition[field]) for field in ("alignment", "carriageway", "structure"))


def geometry(rows, rules, on_date):
    seen_rules = set()
    has_measurement = False
    by_identity = defaultdict(list)
    for row in rows:
        if None not in row["identity"]:
            by_identity[row["anchor"]["role"], row["identity"]].append(row)
    for row in rows:
        fields, anchor = row["fields"], row["anchor"]
        if anchor["role"] not in GEOMETRY_ROLES or not (row["fact"] or "parameter" in fields):
            continue
        has_measurement = True
        candidates = [rule for rule in rules if geometry_match(rule, row)]
        applicable = [rule for rule in candidates if effective(rule, on_date)]
        seen_rules.update(rule["id"] for rule in applicable)
        outcome = "insufficient_evidence"
        expected = None
        overlaps = by_identity[anchor["role"], row["identity"]]
        actual = row["fact"]["raw_value"] if row["fact"] else fields.get("value")
        if None in row["identity"] or fields.get("unmapped_column"):
            detail = "The row lacks complete engineering identity or contains an unmapped qualifier."
        elif not applicable:
            detail = f"No approved, applicable edition and geometry rule resolve this measurement on {on_date}."
        elif len(applicable) > 1:
            outcome, detail = "ambiguous", "More than one approved rule applies. An officer must resolve precedence."
        elif len(overlaps) > 1:
            outcome, detail = "ambiguous", "Multiple rows share the same engineering identity in this submission role."
        else:
            definition = spec(applicable[0])
            measured = canonical(row["fact"])
            unit, places = UNITS[definition["unit"]]
            if not measured or measured[1] != unit:
                detail = "The measurement lacks localized support or has incompatible units."
            else:
                value = measured[0]
                limit = Decimal(definition["limit"]).scaleb(places)
                tolerance = Decimal(definition["tolerance"]).scaleb(places)
                comparator = definition["comparator"]
                passes = {"min": value >= limit - tolerance, "max": value <= limit + tolerance,
                          "equal": abs(value - limit) <= tolerance}[comparator]
                outcome = "compliant" if passes else "noncompliant"
                expected = f"{comparator} {limit:f} {unit}, tolerance {tolerance:f} {unit}"
                detail = f"Compared {value:f} {unit} with {expected} under the rule effective on {on_date}."
        yield finding(anchor["id"], "geometry", f'Geometry · {fields.get("parameter", "Unidentified measurement")}',
                      outcome, detail, rules=applicable or candidates, row=row, observed=actual, expected=expected,
                      anchors=[a for other in overlaps if other is not row for a in other["context"]])
    for rule in rules:
        if effective(rule, on_date) and rule["id"] not in seen_rules:
            yield finding(str(rule["id"]), "geometry", f'Geometry · {spec(rule)["parameter"]}', "insufficient_evidence",
                          "No localized measurement matched the approved applicability scope.", rules=[rule])
    if not has_measurement and not any(effective(rule, on_date) for rule in rules):
        yield finding("geometry-scope", "geometry", "Geometry coverage", "insufficient_evidence",
                      "No supported measurements and no effective geometry rule were identified.", rules=rules)


def completeness(page_anchors, localized, rules, on_date):
    scopes = defaultdict(list)
    for rule in rules:
        scopes[rule["code"]].append(rule)
    for code, versions in scopes.items():
        candidates = [rule for rule in versions if effective(rule, on_date)]
        if not candidates:
            yield finding(code, "completeness", f"Checklist · {code}", "insufficient_evidence",
                          f"No approved checklist edition is effective on {on_date}.", rules=versions)
            continue
        if len(candidates) > 1:
            yield finding(code, "completeness", f"Checklist · {code}", "ambiguous",
                          "Conflicting approved checklist versions require officer selection.", rules=candidates)
            continue
        rule = candidates[0]
        definition = spec(rule)
        role = definition["document_role"]
        marker = definition["required_text"]
        pages = [a for a in page_anchors if a["role"] == role]
        matches = [a for a in localized if a["role"] == role and marker and key(a["raw_text"]) == key(marker)]
        if not pages:
            outcome, detail = "incomplete", f"The sealed manifest contains no {role} submission required by the checklist."
        elif matches or (not marker and all(a["status"] == "extracted" for a in pages)):
            outcome, detail = "complete", f"Found the approved checklist evidence in the {role} submission."
        else:
            outcome, detail = "insufficient_evidence", f"Inspection did not verify the checklist requirement in the {role} submission."
        yield finding(code, "completeness", f"Checklist · {code}", outcome, detail, rules=[rule],
                      anchors=matches or pages)
    if not scopes:
        yield finding("checklist", "completeness", "Checklist applicability", "insufficient_evidence",
                      f"No approved checklist item is effective on {on_date}.", rules=rules)


def number(text):
    text = text.strip()
    return Decimal(text) if NUMBER.fullmatch(text) else None


def boq_rows(pages):
    for page in pages.values():
        if page[0]["role"] not in ("boq", "estimate"):
            continue
        used = set()
        for fields, anchor, context in table_records(page, BOQ_COLUMNS, ("kind", "item", "amount"), "amount"):
            used.update(a["id"] for a in context)
            yield commercial_row(fields, anchor, context)
        for anchor in page:
            if anchor["id"] not in used and (fields := labeled_fields(anchor["raw_text"], BOQ_COLUMNS, ("kind",))):
                yield commercial_row(fields, anchor, [anchor])


def commercial_row(fields, anchor, context):
    return {"fields": fields, "anchor": anchor, "context": context,
            "kind": key(fields.get("kind", "")), "item": key(fields.get("item", "")),
            "group": key(fields.get("group", "")), "quantity": number(fields.get("quantity", "")),
            "unit": fields.get("unit", "").strip(), "rate": number(fields.get("rate", "")),
            "amount": number(fields.get("amount", "")), "currency": fields.get("currency", "").strip()}


def usable(row, definition):
    return (row["kind"] in BOQ_KINDS and row["currency"] == definition["currency"]
            and not row["fields"].get("unmapped_column"))


def measurable(row):
    return (row["item"] not in MISSING and row["group"] not in MISSING and row["quantity"] is not None
            and row["quantity"] >= 0 and row["unit"] in UNITS)


def amount_check(row, others, expected, definition, rule, title):
    anchors = [a for r in [row, *others] for a in r["context"]]
    amount = row["amount"]
    outcome = "insufficient_evidence"
    if amount is not None and amount >= 0 and expected is not None:
        outcome = "arithmetically_consistent" if abs(amount - expected) <= Decimal(definition["tolerance"]) else "arithmetic_mismatch"
    cur = definition["currency"]
    detail = ("A signed, missing, ambiguous, or unsupported input prevented reconciliation." if expected is None
              or amount is None or amount < 0 else f"Recorded {amount:f} {cur} compared with calculated {expected:f} {cur}.")
    return finding(row["anchor"]["id"], "boq", title, outcome, detail, rules=[rule], anchors=anchors,
                   observed=f"{amount:f} {cur}" if amount is not None else None,
                   expected=f"{expected:f} {cur}" if expected is not None else None)


def document_amounts(rows, coverage, definition, rule):
    computed, groups, group_totals = {}, defaultdict(list), defaultdict(list)
    totals, unresolved = [], not coverage
    for row in rows:
        if not usable(row, definition):
            unresolved = True
        if row["kind"] == "subtotal":
            group_totals[row["group"]].append(row)
        elif row["kind"] == "total":
            totals.append(row)
        elif row["kind"] == "item":
            groups[row["group"]].append(row)
            amount = None
            if usable(row, definition) and measurable(row) and row["rate"] is not None and row["rate"] >= 0:
                quant = Decimal(1).scaleb(-definition["money_places"])
                amount = (row["quantity"] * row["rate"]).quantize(quant, rounding=ROUND_HALF_UP)
            computed[row["anchor"]["id"]] = amount
            yield amount_check(row, [], amount, definition, rule, f'Line amount · {row["item"] or "unidentified item"}')
        else:
            unresolved = True
            yield amount_check(row, [], None, definition, rule, "Unidentified commercial row")

    basis_totals = []
    for group in sorted(groups.keys() | group_totals.keys()):
        items, subtotals = groups[group], group_totals[group]
        amounts = [computed[item["anchor"]["id"]] for item in items]
        unique = len({r["item"] for r in items}) == len(items)
        expected = sum(amounts, Decimal(0)) if amounts and None not in amounts and unique and not unresolved else None
        if len(subtotals) == 1 and group not in MISSING and usable(subtotals[0], definition):
            subtotal = subtotals[0]
            yield amount_check(subtotal, items, expected, definition, rule, f"Subtotal · {group}")
            basis_totals.append(expected)
        else:
            basis_totals.append(None)
            yield finding([str(rows[0]["anchor"]["document_id"]), group], "boq", f"Subtotal · {group}",
                          "insufficient_evidence", "One uniquely identified subtotal is required for this group.",
                          rules=[rule], anchors=[a for r in [*items, *subtotals] for a in r["context"]])
    expected = sum(basis_totals, Decimal(0)) if basis_totals and None not in basis_totals and not unresolved else None
    role = "BOQ" if rows[0]["anchor"]["role"] == "boq" else "Estimate"
    if len(totals) == 1 and usable(totals[0], definition):
        basis_rows = [row for row in rows if row["kind"] in ("item", "subtotal")]
        yield amount_check(totals[0], basis_rows,
                           expected, definition, rule, f"{role} total")
    else:
        yield finding(str(rows[0]["anchor"]["document_id"]), "boq", f"{role} total",
                      "insufficient_evidence", "One uniquely identified total is required per document.",
                      rules=[rule], anchors=[r["anchor"] for r in totals] or [rows[0]["anchor"]])


def quantity_impact(candidate, baseline, definition):
    unit, candidate_places = UNITS[candidate["unit"]]
    baseline_unit, baseline_places = UNITS[baseline["unit"]]
    if unit != baseline_unit:
        return None
    # Rate applies to the original BOQ unit. Convert candidate quantity to that unit.
    quantity = candidate["quantity"].scaleb(candidate_places - baseline_places)
    delta = quantity - baseline["quantity"]
    rate = baseline["rate"]
    priced = bool(rate is not None and rate >= 0 and definition["pricing_basis"])
    exposure = (delta * rate).quantize(Decimal(1).scaleb(-definition["money_places"]),
                                       rounding=ROUND_HALF_UP) if priced else None
    return {"currency": definition["currency"], "signed_exposure": f"{exposure:f}" if priced else None,
            "candidate_quantity": f"{quantity:f}", "boq_quantity": f'{baseline["quantity"]:f}', "unit": baseline["unit"],
            "unit_rate": f"{rate:f}" if priced else None, "rate_source": (
                anchor_link(baseline["anchor"], "observed")["label"] if priced else None),
            "assumptions": [definition["pricing_basis"], "Candidate quantity converted to the cited BOQ unit."] if priced else
            ["An applicable BOQ rate and approved pricing basis are required."],
            "direction": ("increase" if delta > 0 else "decrease" if delta < 0 else "unchanged"),
            "pricing_status": "priced" if priced else "unpriced", "overlap_group": None}


def rate_check(item, candidate, baseline, anchors, definition, rule):
    left, right = candidate["rate"], baseline["rate"]
    currency, unit = definition["currency"], baseline["unit"]
    expected = f"{right:f} {currency}/{unit}" if right is not None and right >= 0 else None
    if left is None or left < 0 or expected is None:
        outcome, detail, observed = "insufficient_evidence", "One of the comparable unit rates is unavailable.", None
    else:
        places = UNITS[candidate["unit"]][1] - UNITS[unit][1]
        normalized = left.scaleb(-places)
        observed = f"{normalized:f} {currency}/{unit}"
        outcome = "rates_agree" if abs(normalized - right) <= Decimal(definition["tolerance"]) else "rate_mismatch"
        detail = f"Compared the estimate rate {observed} with the BOQ rate {expected} in the same quantity unit."
    return finding(item, "rate", f"Rate reconciliation · {item}", outcome, detail, rules=[rule],
                   anchors=anchors, observed=observed, expected=expected)


def commercial_reconciliation(rows, page_anchors, rules, on_date):
    active = [r for r in rules if effective(r, on_date)]
    if len(active) != 1:
        yield finding("commercial-scope", "boq", "BOQ and pricing applicability",
                      "ambiguous" if active else "insufficient_evidence",
                      "Select one applicable approved BOQ arithmetic and pricing policy.", rules=active or rules)
        return
    rule = active[0]
    definition = spec(rule)
    documents, items = defaultdict(list), defaultdict(list)
    for row in rows:
        documents[row["anchor"]["document_id"]].append(row)
        if row["kind"] == "item" and row["item"] not in MISSING:
            items[row["item"]].append(row)
    by_page = {(r["anchor"]["document_id"], r["anchor"]["page_index"]) for r in rows}
    coverage = defaultdict(lambda: True)
    for page in page_anchors:
        if page["role"] in ("boq", "estimate"):
            location = page["document_id"], page["page_index"]
            coverage[page["document_id"]] &= page["status"] == "extracted" and location in by_page
    for role in ("boq", "estimate"):
        evidence = [a for a in page_anchors if a["role"] == role]
        if not any(a["document_id"] in documents for a in evidence):
            yield finding(role, "boq", f"{role.title()} coverage", "insufficient_evidence",
                          "No supported commercial rows were found in the inspected submission.",
                          rules=[rule], anchors=evidence)
    for doc, records in documents.items():
        coverage[doc] &= all(usable(row, definition) and (row["kind"] != "item" or row["item"] not in MISSING)
                             for row in records)
        yield from document_amounts(records, coverage[doc], definition, rule)

    for item, records in items.items():
        anchors = [a for row in records for a in row["context"]]
        baseline = [r for r in records if r["anchor"]["role"] == "boq"]
        candidate = [r for r in records if r["anchor"]["role"] == "estimate"]
        if len(baseline) > 1 or len(candidate) > 1:
            impact = {"currency": definition["currency"], "signed_exposure": None, "pricing_status": "unpriced",
                      "assumptions": ["Resolve the overlapping line references before pricing."], "overlap_group": item}
            yield finding(item, "impact", f"Potential duplicate · {item}", "ambiguous",
                          "More than one line in a submission role shares the item code. Exposure is excluded.",
                          rules=[rule], anchors=anchors, impact=impact)
            continue
        if (not baseline or not candidate or baseline[0]["group"] != candidate[0]["group"]
                or baseline[0]["anchor"]["source_sha256"] == candidate[0]["anchor"]["source_sha256"]
                or not all(usable(r, definition) and measurable(r) for r in records)):
            yield finding(item, "impact", f"Quantity reconciliation · {item}", "insufficient_evidence",
                          "Independent, localized BOQ and estimate lines must resolve to the same item and group.",
                          rules=[rule], anchors=anchors)
            continue
        # An unreadable or unsupported page could contain a second line for this item.
        complete = all(coverage.values())
        impact = quantity_impact(candidate[0], baseline[0], definition if complete else {**definition, "pricing_basis": None})
        if impact is None:
            yield finding(item, "impact", f"Quantity reconciliation · {item}", "insufficient_evidence",
                          "The cited quantity units are incompatible.", rules=[rule], anchors=anchors)
            continue
        changed = impact["direction"] != "unchanged"
        detail = "Compared the cited candidate and BOQ quantities in the BOQ unit."
        if not complete:
            outcome = "insufficient_evidence"
            detail += " Commercial coverage is incomplete. Verify the full line scope before reconciling quantities."
            impact["assumptions"] = ["Commercial inspection coverage is incomplete."]
        else:
            outcome = "quantity_mismatch" if changed else "quantities_agree"
            if changed and impact["pricing_status"] == "unpriced":
                detail += " An applicable rate or approved pricing basis is unavailable."
        yield finding(item, "impact", f"Quantity reconciliation · {item}", outcome, detail, rules=[rule],
                      anchors=anchors, observed=f'{impact["candidate_quantity"]} {impact["unit"]}',
                      expected=f'{impact["boq_quantity"]} {impact["unit"]}', impact=impact if changed else None)
        if complete:
            yield rate_check(item, candidate[0], baseline[0], anchors, definition, rule)


def engineering_findings(conn, state, rows, pages, anchors):
    rules = pinned_rules(conn, state["id"])
    by_kind = defaultdict(list)
    for rule in rules:
        by_kind[spec(rule)["kind"]].append(rule)
    date = state["engineering_date"]
    page_anchors = [a for a in anchors.values() if a["region"] is None]
    yield from geometry(rows, by_kind["geometry"], date)
    yield from completeness(page_anchors, [a for page in pages.values() for a in page], by_kind["completeness"], date)
    with localcontext() as ctx:
        ctx.prec = 64
        yield from commercial_reconciliation(list(boq_rows(pages)), page_anchors, by_kind["boq"], date)
