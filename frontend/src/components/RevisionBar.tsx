import React, { FormEvent } from "react";
import { CheckCircle2, Clock, FileStack, GitBranch, Lock, AlertCircle, ShieldAlert } from "lucide-react";
import { formatTimestamp, shortHash } from "../lib/utils";
import type { Coverage, Revision } from "../types/api";
import { Pager } from "./Pager";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Input, Select } from "./ui/input";

export function CoverageStrip({
  revision,
  coverage,
}: {
  revision?: Revision;
  coverage?: Coverage;
}) {
  if (!coverage) return null;
  const reviewCount = coverage.needs_review + coverage.failed;

  return (
    <div className="space-y-3 border-t border-slate-100 pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-slate-700" role="status">
          {coverage.documents} documents · {coverage.pages} pages · {coverage.extracted} extracted · {coverage.pending} pending ·{" "}
          {reviewCount} need review{coverage.failed ? ` (${coverage.failed} failed)` : ""}
        </p>
        {revision?.parser_version && (
          <Badge variant="outline" className="font-mono text-[11px]">
            Parser: {revision.parser_version}
          </Badge>
        )}
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Documents</span>
            <FileStack className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-slate-900 tabular">{coverage.documents}</div>
        </div>
        <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Total pages</span>
            <FileStack className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-slate-900 tabular">{coverage.pages}</div>
        </div>
        <div className="rounded-md border border-emerald-200 bg-emerald-50/60 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-emerald-800">
            <span>Extracted</span>
            <CheckCircle2 className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-emerald-950 tabular">{coverage.extracted}</div>
        </div>
        <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Pending</span>
            <Clock className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-slate-900 tabular">{coverage.pending}</div>
        </div>
        <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-amber-900">
            <span>Needs review</span>
            <AlertCircle className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-amber-950 tabular">{coverage.needs_review}</div>
        </div>
        <div className="rounded-md border border-rose-200 bg-rose-50/60 px-3 py-2">
          <div className="flex items-center justify-between text-xs text-rose-800">
            <span>Failed</span>
            <ShieldAlert className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-lg font-semibold text-rose-950 tabular">{coverage.failed}</div>
        </div>
      </div>

      {revision?.manifest_sha256 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
          <span className="inline-flex items-center gap-1 font-medium text-slate-700">
            <Lock className="h-3.5 w-3.5 text-emerald-700" />
            Manifest SHA-256
          </span>
          <code className="break-all rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-800">
            {revision.manifest_sha256}
          </code>
          {revision.sealed_at && <span>Sealed {formatTimestamp(revision.sealed_at)}</span>}
        </div>
      )}
    </div>
  );
}

export function RevisionSelectorCard({
  revisions,
  selected,
  activeDetail,
  onSelect,
  onCreate,
  offset,
  pageSize,
  setOffset,
  busy,
  error,
  canCreate,
}: {
  revisions: Revision[];
  selected?: Revision;
  activeDetail?: Revision;
  onSelect: (id: string) => void;
  onCreate: (event: FormEvent<HTMLFormElement>) => void;
  offset: number;
  pageSize: number;
  setOffset: (offset: number) => void;
  busy: boolean;
  error?: string;
  canCreate: boolean;
}) {
  const sealedRevisions = revisions.filter((item) => Boolean(item.sealed_at));
  const detail = activeDetail ?? selected;
  const parent = detail?.parent_revision_id
    ? revisions.find((item) => item.id === detail.parent_revision_id)
    : undefined;

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>Revision & Manifest Coverage</CardTitle>
          {detail && (
            <Badge variant={detail.sealed_at ? "success" : "warning"}>
              {detail.sealed_at ? "Sealed immutable" : "Draft manifest"}
            </Badge>
          )}
          {detail?.parent_revision_id && (
            <Badge variant="outline" className="max-w-full gap-1 truncate">
              <GitBranch className="h-3 w-3 shrink-0" />
              <span className="truncate">
                Parent: {parent ? parent.label : shortHash(detail.parent_revision_id, 8)}
              </span>
            </Badge>
          )}
        </div>
        {detail && (
          <span className="break-all font-mono text-xs text-slate-500">Revision ID: {detail.id}</span>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 lg:grid-cols-12 lg:items-end">
          {selected && (
            <label className="field lg:col-span-4">
              Revision
              <Select value={selected.id} onChange={(event) => onSelect(event.target.value)}>
                {revisions.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </Select>
            </label>
          )}
          {canCreate ? (
            <form
              className={selected ? "grid gap-2 sm:grid-cols-12 sm:items-end lg:col-span-8" : "grid gap-2 sm:grid-cols-12 sm:items-end lg:col-span-12"}
              onSubmit={onCreate}
            >
              <label className="field sm:col-span-5">
                New revision label
                <Input name="label" required maxLength={160} placeholder="e.g. Rev 1 - Mainline Schedule & GAD" />
              </label>
              <label className="field sm:col-span-4">
                Parent revision (optional)
                <Select name="parent_revision_id" defaultValue="">
                  <option value="">None (initial baseline)</option>
                  {sealedRevisions.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label} ({shortHash(item.manifest_sha256, 8)})
                    </option>
                  ))}
                </Select>
              </label>
              <div className="sm:col-span-3"><Button disabled={busy} className="w-full">Create revision</Button></div>
            </form>
          ) : <p className="text-sm text-slate-600">Your project role is read-only for revision submissions.</p>}
        </div>

        <Pager offset={offset} count={revisions.length} pageSize={pageSize} setOffset={setOffset} />

        {error && (
          <Alert variant="error" role="alert">
            {error}
          </Alert>
        )}

        <CoverageStrip revision={detail} coverage={detail?.coverage} />
      </CardContent>
    </Card>
  );
}
