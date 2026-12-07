import React, { useEffect, useRef, useState } from "react";
import cytoscape, { type Core } from "cytoscape";
import { Network } from "lucide-react";
import { useRemote, type ApiClient } from "../lib/api";
import type { GraphEdge, GraphNode, GraphResponse } from "../types/api";
import { LinkedEvidence, LinkedImpact } from "./LinkedEvidence";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select } from "./ui/input";

const CATEGORY_COLORS: Record<string, string> = {
  source_page: "#0f766e",
  structure: "#1d4ed8",
  observation: "#b91c1c",
  schedule_row: "#7c3aed",
  drawing: "#0369a1",
  gad: "#0369a1",
  source_evidence: "#64748b",
  boq_item: "#a16207",
  estimate_item: "#a16207",
  clause: "#15803d",
  evidence: "#475569",
  source_row: "#475569",
  annotation: "#475569",
  callout: "#c2410c",
  legend: "#15803d",
  schedule: "#7c3aed",
  station: "#0369a1",
  pdf_text: "#475569",
  pdf_table: "#7c3aed",
  ocr: "#c2410c",
  docling: "#0f766e",
};

const kindLabel = (kind: string) => kind.replaceAll("_", " ");

function sourceGroup(node: GraphNode): string {
  if (node.kind !== "source_evidence") return "";
  return String(node.metadata?.drawing_category || node.metadata?.method || "uncategorized");
}

function provenancePositions(nodes: GraphNode[]): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const pages = nodes.filter((node) => node.kind === "source_page");
  const evidence = nodes.filter((node) => node.kind === "source_evidence");
  const lanes = new Map<string, GraphNode[]>();
  for (const node of evidence) {
    const group = sourceGroup(node);
    lanes.set(group, [...(lanes.get(group) ?? []), node]);
  }

  const columns = 12;
  const horizontalGap = 34;
  const verticalGap = 32;
  const laneGap = 42;
  const startX = 250;
  let top = 30;
  for (const group of [...lanes.keys()].sort((a, b) => a.localeCompare(b))) {
    const items = lanes.get(group)!;
    const rowCount = Math.ceil(items.length / columns);
    items.forEach((node, index) => {
      positions.set(node.id, {
        x: startX + (index % columns) * horizontalGap,
        y: top + Math.floor(index / columns) * verticalGap,
      });
    });
    top += rowCount * verticalGap + laneGap;
  }
  const laneHeight = Math.max(top - laneGap, 160);
  pages.forEach((node, index) => {
    positions.set(node.id, { x: 54, y: laneHeight * ((index + 1) / (pages.length + 1)) });
  });
  return positions;
}

export function GraphWorkspace({
  api,
  revisionId,
  openAnchor,
  onSelectObservation,
}: {
  api: ApiClient;
  revisionId: string;
  openAnchor: (id: string, slot?: "primary" | "secondary") => void;
  onSelectObservation: (observationId: string, runId: string) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [center, setCenter] = useState("");
  const [offset, setOffset] = useState(0);
  const [structureOffset, setStructureOffset] = useState(0);
  const [selection, setSelection] = useState("");
  const [hiddenKinds, setHiddenKinds] = useState<string[]>([]);
  const [hiddenSourceGroups, setHiddenSourceGroups] = useState<string[]>([]);
  const [includeReview, setIncludeReview] = useState(true);
  const [searchText, setSearchText] = useState("");
  const [visibleNodeCount, setVisibleNodeCount] = useState(0);
  const graphState = useRemote<GraphResponse>(
    api, `/revisions/${revisionId}/graph?offset=${offset}&structure_offset=${structureOffset}${center ? `&node=${center}` : ""}`,
  );
  const selectedNode: GraphNode | undefined = graphState.data?.nodes.find((item) => item.id === selection);
  const selectedEdge: GraphEdge | undefined = graphState.data?.edges.find((item) => item.id === selection);

  useEffect(() => {
    const data = graphState.data;
    const container = containerRef.current;
    if (!data || !container) return;

    const cy = cytoscape({
      container,
      elements: [
        ...data.nodes.map((node) => ({
          data: {
            id: node.id,
            label: node.label,
            kind: node.kind,
            status: node.status ?? "source",
            sourceGroup: sourceGroup(node),
            searchText: [node.label, node.kind, node.status, ...Object.values(node.metadata ?? {})]
              .filter(Boolean).join(" ").toLocaleLowerCase(),
          },
        })),
        ...data.edges.map((edge) => ({
          data: {
            id: edge.id,
            source: edge.source,
            target: edge.target,
            label: edge.label,
            status: edge.status ?? "source",
          },
        })),
      ],
      style: [
        {
          selector: "node",
          style: {
            label: "",
            "background-color": "#475569",
            color: "#0f172a",
            "font-size": "9px",
            "text-valign": "bottom",
            "text-margin-y": 4,
            "text-wrap": "ellipsis",
            "text-max-width": "135px",
            "text-background-color": "#ffffff",
            "text-background-opacity": 0.88,
            "text-background-padding": "2px",
            width: 20,
            height: 20,
            "border-width": 1,
            "border-color": "#ffffff",
          },
        },
        {
          selector: 'node[kind="source_page"]',
          style: { shape: "round-rectangle", width: 34, height: 28, "background-color": CATEGORY_COLORS.source_page, label: "data(label)", "font-size": "10px", "text-max-width": "190px" },
        },
        {
          selector: 'node[kind="structure"]',
          style: { shape: "diamond", width: 30, height: 30, "background-color": CATEGORY_COLORS.structure, label: "data(label)" },
        },
        {
          selector: 'node[kind="observation"]',
          style: { shape: "hexagon", width: 27, height: 27, "background-color": CATEGORY_COLORS.observation, label: "data(label)" },
        },
        {
          selector: 'node[kind="schedule_row"], node[kind="drawing"], node[kind="gad"], node[kind="boq_item"], node[kind="estimate_item"], node[kind="source_row"], node[kind="clause"]',
          style: { shape: "round-rectangle", "background-color": "#475569" },
        },
        {
          selector: 'node[kind="schedule_row"]',
          style: { "background-color": CATEGORY_COLORS.schedule_row },
        },
        {
          selector: 'node[kind="drawing"], node[kind="gad"]',
          style: { "background-color": CATEGORY_COLORS.drawing },
        },
        {
          selector: 'node[kind="boq_item"], node[kind="estimate_item"]',
          style: { "background-color": CATEGORY_COLORS.boq_item },
        },
        {
          selector: 'node[kind="clause"]',
          style: { "background-color": CATEGORY_COLORS.clause },
        },
        {
          selector: 'node[kind="source_evidence"], node[kind="evidence"]',
          style: { "background-color": CATEGORY_COLORS.source_evidence },
        },
        {
          selector: 'node[sourceGroup="callout"], node[sourceGroup="ocr"]',
          style: { "background-color": CATEGORY_COLORS.callout },
        },
        {
          selector: 'node[sourceGroup="legend"], node[sourceGroup="pdf_table"]',
          style: { "background-color": CATEGORY_COLORS.legend },
        },
        {
          selector: 'node[sourceGroup="schedule"]',
          style: { "background-color": CATEGORY_COLORS.schedule },
        },
        {
          selector: 'node[sourceGroup="station"]',
          style: { "background-color": CATEGORY_COLORS.station },
        },
        {
          selector: 'node[status="unresolved"], node[status="ambiguous"], node[status="needs_review"]',
          style: { "border-width": 3, "border-color": "#b45309", "border-style": "dashed" },
        },
        {
          selector: "node:selected, node.hover-label",
          style: { label: "data(label)", "font-size": "10px", "z-index": 10, "text-background-opacity": 0.98, "text-max-width": "220px" },
        },
        {
          selector: "node:selected",
          style: { "border-width": 3, "border-color": "#0f172a" },
        },
        {
          selector: ".filtered-out",
          style: { display: "none" },
        },
        {
          selector: "edge",
          style: {
            width: 1.4,
            opacity: 0.72,
            "line-color": "#94a3b8",
            "target-arrow-color": "#64748b",
            "target-arrow-shape": "triangle",
            "arrow-scale": 0.85,
            "curve-style": "bezier",
            label: "",
            color: "#334155",
            "font-size": "8px",
            "text-background-color": "#ffffff",
            "text-background-opacity": 0.95,
            "text-background-padding": "2px",
          },
        },
        {
          selector: 'edge[label="contains localized evidence"]',
          style: { width: 0.8, opacity: 0.22, "line-style": "solid", "curve-style": "straight", "line-color": "#64748b", "target-arrow-color": "#64748b" },
        },
        {
          selector: "edge.hover-linked",
          style: { width: 2.2, opacity: 1, "line-color": "#0f766e", "target-arrow-color": "#0f766e", "z-index": 10 },
        },
        {
          selector: 'edge[status="unresolved"], edge[status="ambiguous"], edge[status="needs_review"]',
          style: { "line-style": "dashed", "line-color": "#d97706", "target-arrow-color": "#d97706", opacity: 0.42 },
        },
        {
          selector: "edge:selected",
          style: { label: "data(label)", width: 2.8, opacity: 1, "line-color": "#0f172a", "target-arrow-color": "#0f172a", "font-size": "9px", "z-index": 10 },
        },
      ],
    });
    cyRef.current = cy;

    const provenanceOnly = data.nodes.some((node) => node.kind === "source_page") &&
      data.nodes.every((node) => node.kind === "source_page" || node.kind === "source_evidence") &&
      data.edges.every((edge) => edge.label === "contains localized evidence");
    if (provenanceOnly) {
      // Keep the actual one-to-many links, but place evidence in metadata-backed lanes instead of a radial star.
      const positions = provenancePositions(data.nodes);
      cy.nodes().forEach((node) => {
        const position = positions.get(node.id());
        if (position) node.position(position);
      });
      cy.fit(undefined, 30);
    } else {
      const preferredRoots = cy.nodes().filter((node) => ["source_page", "structure"].includes(node.data("kind")));
      const roots = preferredRoots.length ? preferredRoots : cy.nodes().filter((node) => node.indegree(false) === 0);
      const rootIds: string[] = [];
      roots.forEach((node) => { rootIds.push(node.id()); });
      cy.layout({
        name: "breadthfirst",
        directed: true,
        roots: rootIds.length ? rootIds : undefined,
        avoidOverlap: true,
        nodeDimensionsIncludeLabels: false,
        spacingFactor: 1.25,
        padding: 30,
        animate: false,
      }).run();
      cy.fit(undefined, 30);
    }

    cy.on("tap", "node, edge", (event) => setSelection(event.target.id()));
    cy.on("mouseover", "node", (event) => {
      event.target.addClass("hover-label");
      event.target.connectedEdges().addClass("hover-linked");
    });
    cy.on("mouseout", "node", (event) => {
      event.target.removeClass("hover-label");
      event.target.connectedEdges().removeClass("hover-linked");
    });

    return () => {
      cyRef.current = null;
      cy.destroy();
    };
  }, [graphState.data]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const hidden = new Set(hiddenKinds);
    const hiddenSources = new Set(hiddenSourceGroups);
    const query = searchText.trim().toLocaleLowerCase();
    const eligible = new Set<string>();
    const matches = new Set<string>();
    cy.nodes().forEach((node) => {
      const kind = String(node.data("kind"));
      const status = String(node.data("status"));
      const sourceCategory = String(node.data("sourceGroup") ?? "");
      if (hidden.has(kind) || (sourceCategory && hiddenSources.has(sourceCategory)) ||
          (!includeReview && status === "needs_review")) return;
      eligible.add(node.id());
      if (!query || String(node.data("searchText")).includes(query)) matches.add(node.id());
    });
    const visible = new Set(matches);
    if (query) {
      matches.forEach((id) => {
        cy.getElementById(id).connectedEdges().connectedNodes().forEach((node) => {
          if (eligible.has(node.id())) visible.add(node.id());
        });
      });
    }
    cy.nodes().forEach((node) => {
      if (visible.has(node.id())) node.removeClass("filtered-out");
      else node.addClass("filtered-out");
    });
    cy.edges().forEach((edge) => {
      const connected = visible.has(edge.source().id()) && visible.has(edge.target().id());
      if (connected) edge.removeClass("filtered-out");
      else edge.addClass("filtered-out");
    });
    setVisibleNodeCount(visible.size);
  }, [graphState.data, hiddenKinds, hiddenSourceGroups, includeReview, searchText]);

  const categories = Array.from(new Set((graphState.data?.nodes ?? []).map((node) => node.kind)))
    .sort((left, right) => left.localeCompare(right));
  const sourceCategories = Array.from(new Set((graphState.data?.nodes ?? []).map(sourceGroup).filter(Boolean)))
    .sort((left, right) => left.localeCompare(right));
  const toggleKind = (kind: string) => setHiddenKinds((current) =>
    current.includes(kind) ? current.filter((item) => item !== kind) : [...current, kind]);
  const toggleSourceGroup = (group: string) => setHiddenSourceGroups((current) =>
    current.includes(group) ? current.filter((item) => item !== group) : [...current, group]);

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div>
          <CardTitle className="flex items-center gap-2">
            <Network className="h-4 w-4 text-[#144d63]" />
            Engineering Knowledge Graph (Cytoscape / Neo4j)
          </CardTitle>
          <CardDescription>
            Source-page evidence is arranged in lanes using persisted drawing categories or extraction methods; no group nodes or relationships are invented. Select or hover a node to reveal its label; adjacent edges highlight for tracing.
          </CardDescription>
        </div>
        {graphState.data && (
          <div className="flex gap-1.5">
            <Badge variant="secondary" className="tabular">
              {visibleNodeCount} / {graphState.data.nodes.length} visible nodes
            </Badge>
            <Badge variant="secondary" className="tabular">
              {graphState.data.edges.length} edges
            </Badge>
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {graphState.error && (
          <Alert variant="error" role="alert">{graphState.error}</Alert>
        )}
        {graphState.loading && <p role="status" className="text-sm text-slate-600">Loading engineering graph…</p>}
        {graphState.data && (
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-sm">
              Structure
              <Select aria-label="Structure" value={center} onChange={(event) => {
                setCenter(event.target.value);
                setSelection(event.target.value);
                setOffset(0);
              }}>
                <option value="">Revision overview</option>
                {center && !graphState.data.structures.some((n) => n.id === center) && <option value={center}>Selected structure</option>}
                {graphState.data.structures.map((n) => (
                  <option key={n.id} value={n.id}>
                    {[n.label, n.metadata?.alignment, n.metadata?.carriageway, n.metadata?.station].filter(Boolean).join(" · ")}
                  </option>
                ))}
              </Select>
            </label>
            {structureOffset > 0 && <Button size="sm" onClick={() => setStructureOffset(structureOffset - 100)}>Previous structures</Button>}
            {graphState.data.next_structure_offset != null && (
              <Button size="sm" onClick={() => setStructureOffset(graphState.data!.next_structure_offset!)}>More structures</Button>
            )}
            {offset > 0 && <Button size="sm" onClick={() => setOffset(offset - 100)}>Previous graph results</Button>}
            {graphState.data.next_offset != null && (
              <Button size="sm" onClick={() => setOffset(graphState.data!.next_offset!)}>More graph results</Button>
            )}
          </div>
        )}

        {graphState.data?.coverage_note && (
          <Alert variant="warning">{graphState.data.coverage_note}</Alert>
        )}

        {graphState.data && graphState.data.nodes.length > 0 && (
          <section aria-label="Graph filters" className="space-y-3 rounded-md border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-end gap-3">
              <label className="min-w-[220px] flex-1 space-y-1 text-xs font-medium text-slate-700">
                Find node or metadata
                <Input aria-label="Search graph nodes" type="search" value={searchText}
                  onChange={(event) => setSearchText(event.target.value)} placeholder="Search labels, IDs, source metadata" />
              </label>
              <label className="flex items-center gap-2 pb-2 text-xs text-slate-700">
                <input type="checkbox" checked={includeReview} onChange={(event) => setIncludeReview(event.target.checked)} />
                Show needs_review
              </label>
              <Button size="sm" variant="outline" onClick={() => {
                setHiddenKinds([]);
                setHiddenSourceGroups([]);
                setIncludeReview(true);
                setSearchText("");
              }}>Reset filters</Button>
              <span className="pb-2 text-xs tabular text-slate-600">{visibleNodeCount} of {graphState.data.nodes.length} graph-page nodes shown</span>
            </div>
            <div className="space-y-1.5">
              <p className="text-xs font-semibold text-slate-700">Node kinds · color and shape</p>
              <div role="group" aria-label="Toggle graph node kinds" className="flex flex-wrap gap-1.5">
                {categories.map((kind) => {
                  const color = CATEGORY_COLORS[kind] ?? "#475569";
                  const active = !hiddenKinds.includes(kind);
                  const count = graphState.data!.nodes.filter((node) => node.kind === kind).length;
                  return (
                    <button key={kind} type="button" aria-pressed={active} aria-label={`${active ? "Hide" : "Show"} ${kindLabel(kind)} kind`}
                      onClick={() => toggleKind(kind)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs capitalize ${active ? "bg-white text-slate-800" : "bg-slate-200 text-slate-500"}`}
                      style={{ borderColor: active ? color : "#cbd5e1" }}>
                      <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
                      {kindLabel(kind)} <span className="tabular text-slate-500">{count}</span>
                    </button>
                  );
                })}
              </div>
            </div>
            {sourceCategories.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-xs font-semibold text-slate-700">Source evidence lanes · persisted drawing category or extraction method</p>
                <div role="group" aria-label="Toggle source evidence metadata lanes" className="flex flex-wrap gap-1.5">
                  {sourceCategories.map((group) => {
                    const color = CATEGORY_COLORS[group] ?? CATEGORY_COLORS.source_evidence;
                    const active = !hiddenSourceGroups.includes(group);
                    const count = graphState.data!.nodes.filter((node) => sourceGroup(node) === group).length;
                    return (
                      <button key={group} type="button" aria-pressed={active} aria-label={`${active ? "Hide" : "Show"} ${group} source lane`}
                        onClick={() => toggleSourceGroup(group)}
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs capitalize ${active ? "bg-white text-slate-800" : "bg-slate-200 text-slate-500"}`}
                        style={{ borderColor: active ? color : "#cbd5e1" }}>
                        <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
                        {kindLabel(group)} <span className="tabular text-slate-500">{count}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
            <p className="text-[11px] text-slate-500">Search keeps matching nodes and their one-hop context. Filters affect visibility only; source records, citations, and review flags are unchanged.</p>
          </section>
        )}

        {graphState.data && graphState.data.nodes.length === 0 && (
          <Alert variant="info">
            No graph nodes projected for this revision yet.
          </Alert>
        )}

        {graphState.data && graphState.data.nodes.length > 0 && (
          <div className="grid gap-4 lg:grid-cols-12">
            <div
              ref={containerRef}
              aria-label="Engineering knowledge graph canvas"
              className="h-[340px] min-w-0 rounded-md border border-slate-200 bg-slate-50 sm:h-[460px] lg:col-span-8"
            />
            <div className="min-w-0 space-y-3 rounded-md border border-slate-200 bg-slate-50 p-3 lg:col-span-4">
              <h3 className="text-sm font-semibold text-slate-900">Selection Inspector</h3>
              <label className="block space-y-1 text-xs">
                <span>Graph element</span>
                <Select aria-label="Graph element" value={selectedNode || selectedEdge ? selection : ""}
                  onChange={(event) => setSelection(event.target.value)}>
                  <option value="">Select a node or edge</option>
                  {graphState.data.nodes.map((node) => <option key={node.id} value={node.id}>{node.label} · {node.kind}</option>)}
                  {graphState.data.edges.map((edge) => <option key={edge.id} value={edge.id}>
                    {graphState.data!.nodes.find((node) => node.id === edge.source)?.label} → {edge.label} → {graphState.data!.nodes.find((node) => node.id === edge.target)?.label}
                  </option>)}
                </Select>
              </label>
              {!selectedNode && !selectedEdge && (
                <p className="text-xs text-slate-600">
                  Select a node or edge in the Cytoscape graph to inspect its match basis and supporting PDF evidence.
                </p>
              )}
              {selectedNode && (
                <div className="space-y-2 text-xs">
                  <div className="flex flex-wrap gap-1.5">
                    <Badge variant="outline">{selectedNode.kind}</Badge>
                    {selectedNode.status && <Badge variant="warning">{selectedNode.status}</Badge>}
                  </div>
                  <p className="break-words text-sm font-semibold text-slate-900">{selectedNode.label}</p>
                  {selectedNode.impact && <LinkedImpact impact={selectedNode.impact} details />}
                  {selectedNode.metadata && Object.keys(selectedNode.metadata).length > 0 && (
                    <dl className="space-y-1 rounded border border-slate-200 bg-white p-2">
                      {Object.entries(selectedNode.metadata).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2">
                          <dt className="text-slate-500">{k}</dt>
                          <dd className="break-all font-medium text-slate-800">{String(v ?? "—")}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                  <div className="flex flex-wrap gap-1.5">
                    {selectedNode.evidence_id && (
                      <LinkedEvidence ids={selectedNode.evidence_ids ?? [selectedNode.evidence_id]} openAnchor={openAnchor}
                        label="Open source evidence" />
                    )}
                    {selectedNode.observation_id && graphState.data.run_id && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => onSelectObservation(selectedNode.observation_id!, graphState.data!.run_id!)}
                      >
                        Open observation
                      </Button>
                    )}
                  </div>
                </div>
              )}
              {selectedEdge && (
                <div className="space-y-2 text-xs">
                  <div className="flex flex-wrap gap-1.5">
                    <Badge variant="outline">{selectedEdge.label}</Badge>
                    {selectedEdge.status && <Badge variant="warning">{selectedEdge.status}</Badge>}
                  </div>
                  {selectedEdge.match_basis && (
                    <p className="text-slate-700">
                      <strong>Match basis:</strong> {selectedEdge.match_basis}
                    </p>
                  )}
                  {selectedEdge.evidence_id && (
                    <LinkedEvidence ids={selectedEdge.evidence_ids ?? [selectedEdge.evidence_id]} openAnchor={openAnchor}
                      label="Open edge evidence" />
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
