import React, { useState } from "react";
import { FileSearch, MapPin } from "lucide-react";
import { useRemote, type ApiClient } from "../lib/api";
import type { ChainageMarker, ChainageResponse } from "../types/api";
import { LinkedImpact } from "./LinkedEvidence";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select } from "./ui/input";

export function ChainageWorkspace({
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
  const [alignmentFilter, setAlignmentFilter] = useState("");
  const [carriageway, setCarriageway] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [offset, setOffset] = useState(0);
  const [interval, setInterval] = useState({ carriageway: "", start: "", end: "" });
  const query = new URLSearchParams({ offset: String(offset) });
  if (alignmentFilter) query.set("alignment", alignmentFilter);
  if (interval.carriageway) query.set("carriageway", interval.carriageway);
  if (interval.start) query.set("start_m", interval.start);
  if (interval.end) query.set("end_m", interval.end);
  const chainageState = useRemote<ChainageResponse>(api, `/revisions/${revisionId}/chainage?${query}`);

  const markers = chainageState.data?.markers ?? [];

  const grouped = new Map<string, ChainageMarker[]>();
  for (const marker of markers) {
    const key = JSON.stringify([marker.alignment, marker.carriageway]);
    const list = grouped.get(key) ?? [];
    list.push(marker);
    grouped.set(key, list);
  }

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div>
          <CardTitle className="flex items-center gap-2">
            <MapPin className="h-4 w-4 text-[#144d63]" />
            Chainage Alignment Strip
          </CardTitle>
          <CardDescription>
            Structures, intervals, station equations, and observations grouped by alignment and carriageway with
            original station labels preserved alongside normalized metres.
          </CardDescription>
        </div>
        {chainageState.data && chainageState.data.alignments.length > 0 && (
          <Select
            className="w-auto"
            value={alignmentFilter}
            aria-label="Alignment"
            onChange={(e) => { setAlignmentFilter(e.target.value); setOffset(0); }}
          >
            <option value="">All alignments</option>
            {chainageState.data.alignments.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </Select>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
          e.preventDefault();
          setInterval({ carriageway: carriageway.trim(), start, end });
          setOffset(0);
        }}>
          <label className="space-y-1 text-xs"><span>Carriageway</span>
            <Input value={carriageway} onChange={(e) => setCarriageway(e.target.value)} maxLength={160} />
          </label>
          <label className="space-y-1 text-xs"><span>Start (m)</span>
            <Input type="number" min="0" step="any" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label className="space-y-1 text-xs"><span>End (m)</span>
            <Input type="number" min="0" step="any" value={end} onChange={(e) => setEnd(e.target.value)} />
          </label>
          <Button type="submit">Apply interval</Button>
        </form>
        {chainageState.error && <Alert variant="error" role="alert">{chainageState.error}</Alert>}
        {chainageState.loading && <p role="status" className="text-sm text-slate-600">Loading chainage…</p>}

        {chainageState.data?.coverage_note && (
          <Alert variant="warning">{chainageState.data.coverage_note}</Alert>
        )}

        {Array.from(grouped.entries()).map(([groupKey, items]) => {
          const positions = items.flatMap((m) => m.start_m == null ? [] : [Number(m.start_m), Number(m.end_m ?? m.start_m)]);
          const min = positions.length ? Math.min(...positions) : 0;
          const max = positions.length ? Math.max(...positions) : 0;
          const pct = (metres: number) => max === min ? 50 : 2 + (metres - min) / (max - min) * 96;
          return (
            <div key={groupKey} className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-slate-900">{items[0].alignment} · {items[0].carriageway}</h3>
                <Badge variant="outline" className="tabular">
                  {items.length} markers
                </Badge>
              </div>
              {positions.length > 0 && (
                <div className="flex justify-between border-b border-slate-400 px-2 text-xs tabular text-slate-600" aria-label="Chainage scale">
                  <span>{min} m</span>{max !== min && <span>{max} m</span>}
                </div>
              )}
              <div className="space-y-2">
                {items.map((marker) => (
                  <div
                    key={marker.id}
                    className="flex flex-col justify-between gap-2 rounded border border-slate-200 bg-white p-2.5 text-xs"
                  >
                    {marker.start_m != null && (
                      <div className="relative h-5" aria-label={`Strip position for ${marker.station_label}`}>
                        <div className="absolute inset-x-0 top-2.5 border-t border-slate-200" />
                        <button type="button" aria-label={`Open ${marker.label} at ${marker.station_label}`}
                          className={`absolute top-1 h-3 min-w-3 rounded-full outline-offset-2 ${marker.kind === "observation" ? "bg-amber-600" : "bg-[#144d63]"}`}
                          style={{
                            left: `calc(${pct(Number(marker.start_m))}% - 6px)`,
                            width: `calc(${pct(Number(marker.end_m ?? marker.start_m)) - pct(Number(marker.start_m))}% + 12px)`,
                          }}
                          onClick={() => marker.evidence_id && openAnchor(marker.evidence_id)}
                        />
                      </div>
                    )}
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <Badge variant="default" className="font-mono">
                          {marker.station_label}
                        </Badge>
                        <span className="text-slate-500 tabular">
                          {marker.start_m != null && `${marker.start_m} m`}{marker.end_m != null ? ` – ${marker.end_m} m` : ""}
                        </span>
                      </div>
                      <p className="font-medium text-slate-900">{marker.label}</p>
                      {marker.impact && <LinkedImpact impact={marker.impact} />}
                      <div className="flex flex-wrap gap-1">
                        <Badge variant="secondary">{marker.kind}</Badge>
                        {marker.severity && <Badge variant="danger">{marker.severity}</Badge>}
                        {marker.unresolved_equation && (
                          <Badge variant="warning">Unresolved station equation</Badge>
                        )}
                        {marker.unresolved_location && (
                          <Badge variant="warning">Source label · location unassigned</Badge>
                        )}
                        {marker.review_status === "needs_review" && (
                          <Badge variant="warning">Needs review · OCR</Badge>
                        )}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {marker.evidence_id && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => openAnchor(marker.evidence_id!, "primary")}
                        >
                          <FileSearch className="h-3 w-3" />
                          Evidence
                        </Button>
                      )}
                      {marker.observation_id && chainageState.data?.run_id && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() => onSelectObservation(marker.observation_id!, chainageState.data!.run_id!)}
                        >
                          Observation
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
        {chainageState.data && !markers.length && <Alert variant="info">No supported station markers in this selection.</Alert>}
        {offset > 0 && <Button size="sm" onClick={() => setOffset(offset - 100)}>Previous markers</Button>}
        {chainageState.data?.next_offset != null && (
          <Button size="sm" onClick={() => setOffset(chainageState.data!.next_offset!)}>More markers</Button>
        )}
      </CardContent>
    </Card>
  );
}
