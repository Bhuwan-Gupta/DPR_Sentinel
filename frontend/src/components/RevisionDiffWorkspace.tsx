import React, { useState } from "react";
import { Columns2, GitCompare } from "lucide-react";
import { useRemote, type ApiClient } from "../lib/api";
import { formatBytes, formatTitle, shortHash } from "../lib/utils";
import type { Revision, RevisionDiffResponse, SourceDocument } from "../types/api";
import { LinkedEvidence } from "./LinkedEvidence";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Select } from "./ui/input";

export function RevisionDiffWorkspace({
  api,
  revisions,
  currentRevision,
  openAnchor,
  onSelectObservation,
}: {
  api: ApiClient;
  revisions: Revision[];
  currentRevision: Revision;
  openAnchor: (id: string, slot?: "primary" | "secondary") => void;
  onSelectObservation: (observationId: string, runId: string) => void;
}) {
  const otherRevisions = revisions.filter((r) => r.id !== currentRevision.id);
  const defaultBase =
    currentRevision.parent_revision_id && otherRevisions.some((r) => r.id === currentRevision.parent_revision_id)
      ? currentRevision.parent_revision_id
      : otherRevisions[0]?.id ?? "";

  const [baseId, setBaseId] = useState(defaultBase);
  const [offset, setOffset] = useState(0);
  const selectedBase = otherRevisions.find((r) => r.id === baseId) ?? otherRevisions[0];

  const baseDetail = useRemote<Revision>(api, selectedBase ? `/revisions/${selectedBase.id}` : null);
  const baseDocs = useRemote<SourceDocument[]>(
    api,
    selectedBase ? `/revisions/${selectedBase.id}/documents?limit=100&offset=0` : null,
  );
  const targetDocs = useRemote<SourceDocument[]>(
    api,
    `/revisions/${currentRevision.id}/documents?limit=100&offset=0`,
  );

  const entityDiff = useRemote<RevisionDiffResponse>(
    api,
    selectedBase && selectedBase.sealed_at && currentRevision.sealed_at
      ? `/revisions/${currentRevision.id}/diff?base=${encodeURIComponent(selectedBase.id)}&offset=${offset}` : null,
  );

  const baseByKey = new Map((baseDocs.data ?? []).map((doc) => [`${doc.role}:${doc.source_sha256}`, doc]));
  const targetByKey = new Map((targetDocs.data ?? []).map((doc) => [`${doc.role}:${doc.source_sha256}`, doc]));

  const unchanged = (targetDocs.data ?? []).filter((doc) => baseByKey.has(`${doc.role}:${doc.source_sha256}`));
  const added = (targetDocs.data ?? []).filter((doc) => !baseByKey.has(`${doc.role}:${doc.source_sha256}`));
  const removed = (baseDocs.data ?? []).filter((doc) => !targetByKey.has(`${doc.role}:${doc.source_sha256}`));
  const manifestComplete = baseDocs.data && targetDocs.data && baseDetail.data?.coverage && currentRevision.coverage &&
    baseDocs.data.length === baseDetail.data.coverage.documents && targetDocs.data.length === currentRevision.coverage.documents;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <GitCompare className="h-4 w-4 text-[#144d63]" />
              DPR Revision Manifest & Source Comparison
            </CardTitle>
            <CardDescription>
              Compare immutable source SHA-256 manifests and engineering identity changes between two project revisions.
            </CardDescription>
          </div>
          {otherRevisions.length > 0 && (
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              Base revision
              <Select
                className="w-auto"
                value={selectedBase?.id ?? ""}
                onChange={(e) => { setBaseId(e.target.value); setOffset(0); }}
              >
                {otherRevisions.map((rev) => (
                  <option key={rev.id} value={rev.id}>
                    {rev.label}
                  </option>
                ))}
              </Select>
            </label>
          )}
        </CardHeader>
        <CardContent className="space-y-4">
          {otherRevisions.length === 0 ? (
            <p className="text-sm text-slate-600">
              Create a second revision in this project (for example with a parent revision link) to compare manifests
              and engineering changes.
            </p>
          ) : (
            selectedBase && (
              <>
                <div className="grid gap-3 md:grid-cols-2">
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800">Base: {selectedBase.label}</span>
                      <Badge variant={selectedBase.sealed_at ? "success" : "warning"}>
                        {selectedBase.sealed_at ? "Sealed" : "Draft"}
                      </Badge>
                    </div>
                    <p className="font-mono text-slate-600">
                      Manifest: {shortHash(baseDetail.data?.manifest_sha256 ?? selectedBase.manifest_sha256, 20)}
                    </p>
                    {baseDetail.data?.coverage && (
                      <p className="text-slate-600 tabular">
                        {baseDetail.data.coverage.documents} docs · {baseDetail.data.coverage.pages} pages ·{" "}
                        {baseDetail.data.coverage.extracted} extracted
                      </p>
                    )}
                  </div>
                  <div className="rounded-md border border-[#0f293a]/30 bg-[#0f293a]/5 p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900">Target: {currentRevision.label}</span>
                      <Badge variant={currentRevision.sealed_at ? "success" : "warning"}>
                        {currentRevision.sealed_at ? "Sealed" : "Draft"}
                      </Badge>
                    </div>
                    <p className="font-mono text-slate-700">
                      Manifest: {shortHash(currentRevision.manifest_sha256, 20)}
                    </p>
                    {currentRevision.coverage && (
                      <p className="text-slate-700 tabular">
                        {currentRevision.coverage.documents} docs · {currentRevision.coverage.pages} pages ·{" "}
                        {currentRevision.coverage.extracted} extracted
                      </p>
                    )}
                  </div>
                </div>

                {baseDetail.data?.manifest_sha256 &&
                  currentRevision.manifest_sha256 &&
                  baseDetail.data.manifest_sha256 === currentRevision.manifest_sha256 && (
                    <Alert variant="success">
                      Identical immutable manifest SHA-256 across both revisions — submitted source files and roles match
                      byte-for-byte.
                    </Alert>
                  )}

                {(baseDetail.error || baseDocs.error || targetDocs.error) && (
                  <Alert variant="error" role="alert">
                    {baseDetail.error || baseDocs.error || targetDocs.error}
                  </Alert>
                )}

                {baseDocs.data && targetDocs.data && baseDetail.data?.coverage && !manifestComplete && (
                  <Alert variant="warning">The document list exceeds the comparison limit. The full immutable manifest hashes are shown above.</Alert>
                )}
                {manifestComplete && <div className="grid gap-3 md:grid-cols-3">
                  <div className="min-w-0 rounded border border-emerald-200 bg-emerald-50/50 p-3 text-xs">
                    <h4 className="font-semibold text-emerald-900">Added / Updated in Target ({added.length})</h4>
                    <ul className="mt-2 space-y-1 break-words">
                      {added.map((d) => (
                        <li key={d.id} className="text-emerald-950">
                          <span className="capitalize">{formatTitle(d.role)}</span> · {d.filename} (
                          {formatBytes(d.byte_size)})
                        </li>
                      ))}
                      {added.length === 0 && <li className="text-slate-500">None</li>}
                    </ul>
                  </div>
                  <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                    <h4 className="font-semibold text-slate-800">Unchanged Source Hash ({unchanged.length})</h4>
                    <ul className="mt-2 space-y-1">
                      {unchanged.map((d) => (
                        <li key={d.id} className="text-slate-700">
                          <span className="capitalize">{formatTitle(d.role)}</span> · {d.filename}
                        </li>
                      ))}
                      {unchanged.length === 0 && <li className="text-slate-500">None</li>}
                    </ul>
                  </div>
                  <div className="rounded border border-rose-200 bg-rose-50/50 p-3 text-xs">
                    <h4 className="font-semibold text-rose-900">Absent from Target ({removed.length})</h4>
                    <ul className="mt-2 space-y-1">
                      {removed.map((d) => (
                        <li key={d.id} className="text-rose-950">
                          <span className="capitalize">{formatTitle(d.role)}</span> · {d.filename}
                        </li>
                      ))}
                      {removed.length === 0 && <li className="text-slate-500">None</li>}
                    </ul>
                  </div>
                </div>}
              </>
            )
          )}
        </CardContent>
      </Card>

      {selectedBase && (
        <Card>
          <CardHeader>
            <CardTitle>Engineering Entity & Observation Diff</CardTitle>
            <CardDescription>
              Added, changed, persisted, and potentially resolved observations with page-move suppression.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {entityDiff.error && (
              <Alert variant="error" role="alert">{entityDiff.error}</Alert>
            )}
            {entityDiff.loading && <p role="status" className="text-sm text-slate-600">Comparing sealed revisions…</p>}
            {(!selectedBase.sealed_at || !currentRevision.sealed_at) && (
              <Alert variant="info">Seal both revisions to compare engineering records.</Alert>
            )}

            {entityDiff.data?.coverage_warning && (
              <Alert variant="warning">{entityDiff.data.coverage_warning}</Alert>
            )}

            {entityDiff.data && entityDiff.data.items.length === 0 && (
              <Alert variant="info">No engineering changes, page moves, or tracked issues were found in this selection.</Alert>
            )}
            {entityDiff.data && (
              <ul className="space-y-2">
                {entityDiff.data.items.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white p-3 text-xs"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="outline" className="capitalize">
                          {formatTitle(item.category)}
                        </Badge>
                        <span className="font-semibold text-slate-900">{item.entity_key}</span>
                        {item.field && <span className="text-slate-600">· {item.field}</span>}
                      </div>
                      {(item.base_value || item.target_value) && (
                        <p className="text-slate-700 tabular">
                          Base: {item.base_value ?? "—"} → Target: {item.target_value ?? "—"}
                        </p>
                      )}
                      {item.note && <p className="text-slate-600">{item.note}</p>}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {item.base_evidence_id && item.target_evidence_id && (
                        <Button type="button" size="sm" variant="outline" onClick={() => {
                          openAnchor(item.base_evidence_id!, "primary");
                          openAnchor(item.target_evidence_id!, "secondary");
                        }}><Columns2 className="h-3.5 w-3.5" />Compare PDFs</Button>
                      )}
                      {item.base_evidence_id && (
                        <LinkedEvidence ids={[...new Set([item.base_evidence_id, ...(item.base_evidence_ids ?? [])])]}
                          openAnchor={openAnchor} label="Base PDF" />
                      )}
                      {item.target_evidence_id && (
                        <LinkedEvidence ids={[...new Set([item.target_evidence_id, ...(item.target_evidence_ids ?? [])])]}
                          openAnchor={openAnchor} label="Target PDF" slot="secondary" />
                      )}
                      {item.observation_id && entityDiff.data?.target_run_id && (
                        <Button type="button" size="sm" onClick={() => onSelectObservation(item.observation_id!, entityDiff.data!.target_run_id!)}>
                          Open observation
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {offset > 0 && <Button size="sm" onClick={() => setOffset(offset - 100)}>Previous changes</Button>}
            {entityDiff.data?.next_offset != null && (
              <Button size="sm" onClick={() => setOffset(entityDiff.data!.next_offset!)}>More changes</Button>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
