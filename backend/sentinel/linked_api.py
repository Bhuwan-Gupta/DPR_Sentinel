"""Project-scoped endpoints for the engineering views."""

from collections import defaultdict
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from .auth import Account
from .comparison import key
from .db import connect
from .evidence_api import Offset, PageLimit, error, require_revision, revision_status
from .linked_projection import project
from .linked_views import chainage_records, diff_records, graph_records, read_snapshot

router = APIRouter(prefix="/api/v1")
TextFilter = Annotated[str | None, Query(min_length=1, max_length=160)]
StationFilter = Annotated[Decimal | None, Query(ge=0, le=10**15, allow_inf_nan=False)]


def consistent(conn):
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")


def snapshot(conn, revision, run):
    state = read_snapshot(conn, revision_status(conn, revision), run)
    if run and not state["run"]:
        error(404, "not_found", "Completed revision run not found", run)
    return state


def run_id(state):
    return state["run"]["id"] if state["run"] else None


def page(items, offset, limit):
    return {"offset": offset, "next_offset": offset + limit if offset + limit < len(items) else None}


@router.get("/revisions/{revision}/graph")
def graph(revision: UUID, account: Account, node: UUID | None = None, run: UUID | None = None,
          limit: PageLimit = 100, offset: Offset = 0, structure_offset: Offset = 0):
    with connect() as conn:
        consistent(conn)
        state = snapshot(conn, require_revision(conn, revision, account), run)
    nodes, edges = graph_records(state)
    structures = sorted((n for n in nodes.values() if n["kind"] == "structure"),
                        key=lambda n: (key(n["label"]), n["id"]))
    if node and str(node) not in nodes:
        error(404, "not_found", "Node not found in the selected revision and run", node)
    center = str(node) if node else None
    if center:
        adjacent = defaultdict(set)
        for e in edges.values():
            adjacent[e["source"]].add(e["target"])
            adjacent[e["target"]].add(e["source"])
        neighbors = adjacent[center]
        second_hop = {other for n in neighbors for other in adjacent[n]} - neighbors - {center}
        candidates = sorted(neighbors) + sorted(second_hop)
        visible = {center, *candidates[offset:offset + limit]}
    else:
        # Keep directly related source rows together in the overview order.
        candidates = list(nodes)
        visible = set(candidates[offset:offset + limit])
    subgraph = {id_: e for id_, e in edges.items() if {e["source"], e["target"]} <= visible}
    if len(subgraph) > 600:
        subgraph = dict(list(subgraph.items())[:600])
        state["notes"].append("The visible edge limit was reached. Select a smaller neighborhood.")
    # Projection is rebuildable from canonical records. No projection content grants access.
    indexed = project(revision, nodes, edges, visible) if visible else (visible, set())
    if indexed is None:
        state["notes"].append("Neo4j projection unavailable or out of date. Showing current PostgreSQL evidence.")
    else:
        visible, projected_edges = indexed
        subgraph = {id_: edge for id_, edge in subgraph.items() if id_ in projected_edges}
    return {"revision_id": revision, "run_id": run_id(state), "stale": indexed is None,
            "coverage_note": " ".join(state["notes"]) or None,
            "nodes": [n for id_, n in nodes.items() if id_ in visible],
            "edges": list(subgraph.values()), "structures": structures[structure_offset:structure_offset + 100],
            "next_structure_offset": page(structures, structure_offset, 100)["next_offset"],
            **page(candidates, offset, limit)}


@router.get("/revisions/{revision}/chainage")
def chainage(revision: UUID, account: Account, alignment: TextFilter = None, carriageway: TextFilter = None,
             start_m: StationFilter = None, end_m: StationFilter = None, run: UUID | None = None,
             limit: PageLimit = 100, offset: Offset = 0):
    with connect() as conn:
        consistent(conn)
        row = require_revision(conn, revision, account)
        if start_m is not None and end_m is not None and start_m > end_m:
            error(422, "invalid_interval", "Start station must be at or before the end station", revision)
        state = snapshot(conn, row, run)
    markers = list(chainage_records(state))
    if any(m.get("unresolved_location") for m in markers):
        state["notes"].append("Source chainage labels are shown as cited, unassigned locations; alignment, carriageway and structure were not inferred.")
    alignments = sorted({m["alignment"] for m in markers})
    candidates = []
    for m in markers:
        if alignment is not None and m["alignment"] != key(alignment):
            continue
        if carriageway is not None and m["carriageway"] != key(carriageway):
            continue
        start = m["start_m"]
        end = m["end_m"] if m["end_m"] is not None else start
        if start is not None and ((end_m is not None and start > end_m) or (start_m is not None and end < start_m)):
            continue
        candidates.append(m)
    candidates.sort(key=lambda m: (m["alignment"], m["carriageway"], m["start_m"] is None, m["start_m"], m["id"]))
    if any(m["unresolved_equation"] for m in candidates):
        state["notes"].append("Unresolved station labels remain visible without a position on the strip.")
    visible = candidates[offset:offset + limit]
    for m in visible:
        for field in ("start_m", "end_m"):
            if m[field] is not None:
                m[field] = format(m[field], "f")
    return {"revision_id": revision, "run_id": run_id(state), "alignments": alignments[:100],
            "markers": visible, "coverage_note": " ".join(state["notes"]) or None,
            **page(candidates, offset, limit)}


@router.get("/revisions/{revision}/diff")
def revision_diff(revision: UUID, base: UUID, account: Account, base_run: UUID | None = None,
                  target_run: UUID | None = None, limit: PageLimit = 100, offset: Offset = 0):
    with connect() as conn:
        consistent(conn)
        right = require_revision(conn, revision, account)
        left = require_revision(conn, base, account)
        if left["project_id"] != right["project_id"]:
            error(404, "not_found", "Base revision not found in the target project", base)
        if base == revision:
            error(422, "same_revision", "Select two distinct revisions", revision)
        if not (left["sealed_at"] and right["sealed_at"]):
            error(409, "revision_unsealed", "Seal both revisions before comparing their engineering records", revision)
        earlier, later = snapshot(conn, left, base_run), snapshot(conn, right, target_run)

    keys = ("rule_pack_version", "corpus_version", "regulatory_version", "engineering_date", "parser_version")
    ruleset_changed = any((earlier["run"] or {}).get(k) != (later["run"] or {}).get(k) for k in keys)
    notes = list(dict.fromkeys([*earlier["notes"], *later["notes"]]))
    if ruleset_changed:
        notes.append("Run rules, applicability date or parser differ across revisions. Review findings in their pinned contexts.")
    results = list(diff_records(earlier, later, ruleset_changed))
    return {"base_revision_id": base, "target_revision_id": revision,
            "base_run_id": run_id(earlier), "target_run_id": run_id(later), "ruleset_changed": ruleset_changed,
            "coverage_warning": " ".join(notes) or None, "items": results[offset:offset + limit],
            **page(results, offset, limit)}
