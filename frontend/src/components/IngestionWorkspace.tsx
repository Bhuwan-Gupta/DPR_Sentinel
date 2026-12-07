import React, { FormEvent, useState } from "react";
import { AlertTriangle, Columns2, FileUp, Lock, Search } from "lucide-react";
import { useRemote, type ApiClient } from "../lib/api";
import { formatBytes, formatTitle, shortHash } from "../lib/utils";
import {
  DOCUMENT_ROLES,
  type AnchorDetail,
  type EvidenceSummary,
  type PageRecord,
  type ReviewPage,
  type Revision,
  type SourceDocument,
} from "../types/api";
import { FactInspector } from "./FactInspector";
import { Pager } from "./Pager";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select } from "./ui/input";

const PAGE_SIZE = 25;

function statusBadgeVariant(status: string): "success" | "warning" | "danger" | "secondary" {
  if (status === "extracted") return "success";
  if (status === "needs_review") return "warning";
  if (status === "failed") return "danger";
  return "secondary";
}

function PageEvidencePanel({
  api,
  source,
  page,
  open,
  refresh,
  selectedPrimaryId,
  selectedSecondaryId,
}: {
  api: ApiClient;
  source: SourceDocument;
  page: PageRecord;
  open: (id: string, slot?: "primary" | "secondary") => void;
  refresh: string;
  selectedPrimaryId?: string;
  selectedSecondaryId?: string;
}) {
  const [offset, setOffset] = useState(0);
  const [filterText, setFilterText] = useState("");
  const base = `/documents/${source.id}/pages/${page.page_index}/evidence`;
  const evidence = useRemote<EvidenceSummary[]>(api, `${base}?limit=${PAGE_SIZE}&offset=${offset}`, refresh);

  const items = (evidence.data ?? []).filter((item) => {
    if (!filterText.trim()) return true;
    const query = filterText.trim().toLowerCase();
    return (
      (item.raw_text ?? "").toLowerCase().includes(query) ||
      item.kind.toLowerCase().includes(query) ||
      item.method.toLowerCase().includes(query)
    );
  });

  return (
    <Card aria-label="Page evidence">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div>
          <CardTitle>Page {page.printed_label} evidence</CardTitle>
          <CardDescription>
            Click an anchor to highlight its exact source region in PDF.js, or compare two sources side by side.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" onClick={() => open(page.evidence_id, "primary")}>
            Open whole page
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => open(page.evidence_id, "secondary")}
            title="Open whole page in comparison pane"
          >
            <Columns2 className="h-3.5 w-3.5" />
            Compare page
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {(evidence.data?.length ?? 0) > 4 && (
          <div className="relative max-w-sm">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={filterText}
              onChange={(event) => setFilterText(event.target.value)}
              placeholder="Filter page anchors by text, kind, or method..."
              className="pl-8"
            />
          </div>
        )}

        {evidence.error && (
          <Alert variant="error" role="alert">
            {evidence.error}
          </Alert>
        )}

        {evidence.data?.length === 0 && (
          <p className="text-sm text-slate-600">No localized evidence available.</p>
        )}

        <ul className="grid gap-2 sm:grid-cols-2">
          {items.map((item) => {
            const isPrimary = item.id === selectedPrimaryId;
            const isSecondary = item.id === selectedSecondaryId;
            return (
              <li
                key={item.id}
                className={`flex items-stretch gap-1 rounded-md border p-1 transition-colors ${
                  isPrimary
                    ? "border-[#0f293a] bg-[#0f293a]/5"
                    : isSecondary
                      ? "border-amber-500 bg-amber-50/50"
                      : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <button
                  type="button"
                  className="evidence-option min-w-0 flex-1 cursor-pointer rounded px-2.5 py-2 text-left text-sm"
                  onClick={() => open(item.id, "primary")}
                >
                  <small className="block capitalize text-slate-600">
                    {formatTitle(item.kind)} · {formatTitle(item.method)}
                  </small>
                  <span className="break-words font-medium text-slate-900">{item.raw_text}</span>
                </button>
                <Button
                  type="button"
                  size="sm"
                  variant={isSecondary ? "primary" : "ghost"}
                  className="shrink-0 self-center"
                  title="Pin to side-by-side comparison pane"
                  onClick={() => open(item.id, "secondary")}
                >
                  <Columns2 className="h-3.5 w-3.5" />
                </Button>
              </li>
            );
          })}
        </ul>
        <Pager offset={offset} count={evidence.data?.length ?? 0} pageSize={PAGE_SIZE} setOffset={setOffset} />
      </CardContent>
    </Card>
  );
}

function DocumentPagesPanel({
  api,
  source,
  open,
  refresh,
  selectedPrimaryId,
  selectedSecondaryId,
}: {
  api: ApiClient;
  source: SourceDocument;
  open: (id: string, slot?: "primary" | "secondary") => void;
  refresh: string;
  selectedPrimaryId?: string;
  selectedSecondaryId?: string;
}) {
  const [offset, setOffset] = useState(0);
  const [selected, select] = useState<number>();
  const pages = useRemote<PageRecord[]>(api, `/documents/${source.id}/pages?limit=${PAGE_SIZE}&offset=${offset}`, refresh);
  const page = pages.data?.find((item) => item.page_index === selected) ?? pages.data?.[0];

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <CardTitle className="break-words">{source.filename}</CardTitle>
            <CardDescription className="flex flex-wrap items-center gap-2">
              <span className="capitalize">{formatTitle(source.role)}</span>
              <span>·</span>
              <span>{formatBytes(source.byte_size)}</span>
              <span>·</span>
              <span className="font-mono text-[11px]">SHA {shortHash(source.source_sha256, 12)}</span>
            </CardDescription>
          </div>
          {page && (
            <Badge variant={statusBadgeVariant(page.status)} className="capitalize">
              Page {page.printed_label} · {formatTitle(page.status)}
            </Badge>
          )}
        </CardHeader>
        <CardContent>
          {pages.error && (
            <Alert variant="error" role="alert" className="mb-3">
              {pages.error}
            </Alert>
          )}
          <div className="flex flex-wrap gap-2">
            {pages.data?.map((item) => (
              <Button
                type="button"
                key={item.page_index}
                size="sm"
                aria-pressed={page?.page_index === item.page_index}
                onClick={() => {
                  select(item.page_index);
                  open(item.evidence_id, "primary");
                }}
              >
                {item.printed_label} · {formatTitle(item.status)}
              </Button>
            ))}
          </div>
          {page?.issue && (
            <Alert variant="warning" className="mt-3">
              Review needed · {formatTitle(page.issue)}
            </Alert>
          )}
          <Pager offset={offset} count={pages.data?.length ?? 0} pageSize={PAGE_SIZE} setOffset={setOffset} />
        </CardContent>
      </Card>

      {page && (
        <PageEvidencePanel
          key={page.page_index}
          api={api}
          source={source}
          page={page}
          open={open}
          refresh={refresh}
          selectedPrimaryId={selectedPrimaryId}
          selectedSecondaryId={selectedSecondaryId}
        />
      )}
    </div>
  );
}

function ReviewPagesPanel({
  api,
  revisionId,
  open,
  refresh,
}: {
  api: ApiClient;
  revisionId: string;
  open: (id: string, slot?: "primary" | "secondary") => void;
  refresh: string;
}) {
  const [offset, setOffset] = useState(0);
  const queue = useRemote<ReviewPage[]>(
    api,
    `/revisions/${revisionId}/review-pages?limit=${PAGE_SIZE}&offset=${offset}`,
    refresh,
  );

  return (
    <section className="panel border-amber-300 bg-amber-50/40" aria-label="Pages needing review">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-700" />
          <h2 className="font-semibold text-slate-900">Pages needing review</h2>
        </div>
        <Badge variant="warning" className="tabular">
          {queue.data?.length ?? 0} queued
        </Badge>
      </div>
      {queue.error && (
        <Alert variant="error" role="alert">
          {queue.error}
        </Alert>
      )}
      <ul className="grid gap-2 sm:grid-cols-2">
        {queue.data?.map((page) => (
          <li key={page.evidence_id}>
            <button
              type="button"
              className="evidence-option cursor-pointer rounded-md border border-amber-300 bg-white px-3 py-2 text-left text-sm hover:bg-amber-50"
              onClick={() => open(page.evidence_id, "primary")}
            >
              <span className="block break-words font-medium text-slate-900">
                {page.filename} · Page {page.printed_label}
              </span>
              {page.issue && (
                <small className="block capitalize text-amber-800">{formatTitle(page.issue)}</small>
              )}
            </button>
          </li>
        ))}
      </ul>
      <Pager offset={offset} count={queue.data?.length ?? 0} pageSize={PAGE_SIZE} setOffset={setOffset} />
    </section>
  );
}

export function IngestionWorkspace({
  api,
  revisionId,
  revision,
  extractionState,
  onMutated,
  openAnchor,
  primaryAnchor,
  secondaryAnchor,
  canSubmit,
  canCorrect,
}: {
  api: ApiClient;
  revisionId: string;
  revision?: Revision;
  extractionState: string;
  onMutated: () => void;
  openAnchor: (id: string, slot?: "primary" | "secondary") => void;
  primaryAnchor?: AnchorDetail;
  secondaryAnchor?: AnchorDetail;
  canSubmit: boolean;
  canCorrect: boolean;
}) {
  const [offset, setOffset] = useState(0);
  const [sourceId, selectSource] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);

  const base = `/revisions/${revisionId}`;
  const files = useRemote<SourceDocument[]>(
    api,
    `${base}/documents?limit=${PAGE_SIZE}&offset=${offset}`,
    extractionState,
  );
  const source = files.data?.find((item) => item.id === sourceId) ?? files.data?.[0];
  const coverage = revision?.coverage;

  async function mutate(action: "documents" | "seal", event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const form = event?.currentTarget;
    setBusy(true);
    setFailure("");
    try {
      await api(`${base}/${action}`, {
        method: "POST",
        body: form ? new FormData(form) : undefined,
      });
      form?.reset();
      onMutated();
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {revision && !revision.sealed_at && canSubmit && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileUp className="h-4 w-4 text-[#144d63]" />
              Draft Submission & Manifest Sealing
            </CardTitle>
            <CardDescription>
              Upload immutable PDFs (max 384 MiB, 300 pages per file), then seal the manifest to enqueue local
              Docling/PyMuPDF/OCR extraction.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap items-end gap-3">
              <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => void mutate("documents", event)}>
                <label className="field">
                  Document role
                  <Select name="role">
                    {DOCUMENT_ROLES.map((role) => (
                      <option key={role} value={role}>
                        {role}
                      </option>
                    ))}
                  </Select>
                </label>
                <label className="field">
                  PDF{" "}
                  <Input name="file" type="file" accept="application/pdf,.pdf" required />
                </label>
                <label className="field">
                  PDF page numbers
                  <Input name="source_pages" placeholder="All pages, or e.g. 2, 5" />
                </label>
                <Button disabled={busy}>Upload PDF</Button>
              </form>
              <Button
                type="button"
                variant="primary"
                disabled={busy || !coverage?.documents}
                onClick={() => void mutate("seal")}
              >
                <Lock className="h-3.5 w-3.5" />
                Seal and extract
              </Button>
            </div>
            {failure && (
              <Alert variant="error" role="alert">
                {failure}
              </Alert>
            )}
          </CardContent>
        </Card>
      )}

      {revision && !revision.sealed_at && !canSubmit && (
        <Alert variant="info">This draft is read-only for your project role. An analyst or owner must upload evidence and seal the manifest.</Alert>
      )}

      {coverage && coverage.needs_review + coverage.failed > 0 && (
        <ReviewPagesPanel api={api} revisionId={revisionId} open={openAnchor} refresh={extractionState} />
      )}

      {files.error && (
        <Alert variant="error" role="alert">
          {files.error}
        </Alert>
      )}

      {source ? (
        <>
          <Card>
            <CardContent className="space-y-3">
              <label className="field">
                Submitted document
                <Select
                  value={source.id}
                  onChange={(event) => {
                    selectSource(event.target.value);
                  }}
                >
                  {files.data?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.role} · {item.filename}
                    </option>
                  ))}
                </Select>
              </label>
              <Pager
                offset={offset}
                count={files.data?.length ?? 0}
                pageSize={PAGE_SIZE}
                setOffset={setOffset}
              />
            </CardContent>
          </Card>

          <DocumentPagesPanel
            key={source.id}
            api={api}
            source={source}
            open={openAnchor}
            refresh={extractionState}
            selectedPrimaryId={primaryAnchor?.id}
            selectedSecondaryId={secondaryAnchor?.id}
          />
        </>
      ) : (
        revision &&
        !files.loading && (
          <Card>
            <CardContent>
              <p className="text-sm text-slate-600">
                No documents uploaded to this revision yet. Upload a technical schedule, DPR chapter, drawing/GAD, BOQ,
                or supporting investigation PDF above.
              </p>
            </CardContent>
          </Card>
        )
      )}

      {primaryAnchor && (
        <FactInspector
          api={api}
          anchor={primaryAnchor}
          secondaryAnchor={secondaryAnchor}
          onOpenAnchor={openAnchor}
          onCorrected={onMutated}
          canCorrect={canCorrect}
        />
      )}
    </div>
  );
}
