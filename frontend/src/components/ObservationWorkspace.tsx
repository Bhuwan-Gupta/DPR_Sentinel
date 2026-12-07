import React, { FormEvent, useEffect, useRef, useState } from "react";
import { LinkedImpact } from "./LinkedEvidence";
import {
  CheckCircle2,
  Columns2,
  Download,
  FileSearch,
  Filter,
  IndianRupee,
  Play,
  Scale,
} from "lucide-react";
import { ApiError, fetchAuthorizedBlob, useRemote, type ApiClient } from "../lib/api";
import { formatTitle, isUuid, shortHash } from "../lib/utils";
import type {
  AnalysisRun,
  ExportJob,
  ObservationDetail,
  ObservationSeverity,
  ObservationStatus,
  ObservationSummary,
  OfficerDecision,
  Revision,
} from "../types/api";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select, Textarea } from "./ui/input";
import { RegulatoryLibrary } from "./RegulatoryLibrary";

function severityVariant(severity: ObservationSeverity): "danger" | "warning" | "info" | "secondary" {
  if (severity === "Critical") return "danger";
  if (severity === "Major") return "warning";
  if (severity === "Minor") return "info";
  return "secondary";
}

function statusVariant(status: ObservationStatus): "success" | "warning" | "danger" | "outline" {
  if (status === "confirmed" || status === "agreed") return "success";
  if (status === "amended") return "warning";
  if (status === "dismissed") return "outline";
  return "danger";
}

export function ObservationWorkspace({
  api,
  revisionId,
  revision,
  openAnchor,
  initialObservationId,
  initialRunId,
  canSubmit,
  canReview,
  canCurate,
  onReviewed,
}: {
  api: ApiClient;
  revisionId: string;
  revision?: Revision;
  openAnchor: (id: string, slot?: "primary" | "secondary") => void;
  initialObservationId?: string;
  initialRunId?: string;
  canSubmit: boolean;
  canReview: boolean;
  canCurate: boolean;
  onReviewed: () => void;
}) {
  const [rulePackVersion, setRulePackVersion] = useState("schedule-equality-v1");
  const [corpusVersion, setCorpusVersion] = useState("sealed-sources-v1");
  const [engineering, setEngineering] = useState(false);
  const [engineeringDate, setEngineeringDate] = useState("");
  const [approvalReason, setApprovalReason] = useState("");
  const [needsApproval, setNeedsApproval] = useState(false);
  const [approvalResult, setApprovalResult] = useState("");
  const [activeRunId, setActiveRunId] = useState(initialRunId ?? "");
  const [launchError, setLaunchError] = useState<{ message: string; status?: number } | null>(null);
  const [launching, setLaunching] = useState(false);
  const retry = useRef<{ pins: string; key: string } | null>(null);

  const [severityFilter, setSeverityFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState(canReview ? "pending" : "");
  const [alignmentFilter, setAlignmentFilter] = useState("");
  const [ruleFilter, setRuleFilter] = useState("");
  const [cursor, setCursor] = useState("");
  const [selectedObsId, setSelectedObsId] = useState(initialObservationId ?? "");
  const [linkedObservationId, setLinkedObservationId] = useState(initialObservationId ?? "");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!initialRunId) return;
    setActiveRunId(initialRunId);
    setSelectedObsId(initialObservationId ?? "");
    setLinkedObservationId(initialObservationId ?? "");
    setCursor("");
    if (canReview) setStatusFilter("pending");
  }, [initialRunId, initialObservationId, canReview]);

  const [decision, setDecision] = useState<OfficerDecision>("confirm");
  const [reason, setReason] = useState("");
  const [amendNote, setAmendNote] = useState("");
  const [comparatorId, setComparatorId] = useState("");
  const [reviewError, setReviewError] = useState<{ message: string; stale?: boolean } | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);

  const [exportScope, setExportScope] = useState<"reviewed" | "draft">("reviewed");
  const [activeExportId, setActiveExportId] = useState("");
  const [exportError, setExportError] = useState("");
  const [exportBusy, setExportBusy] = useState(false);

  const validRunId = isUuid(activeRunId) ? activeRunId.trim() : "";
  const recentRuns = useRemote<AnalysisRun[]>(api, `/revisions/${revisionId}/runs?limit=25`, refresh);

  const runState = useRemote<AnalysisRun>(
    api,
    validRunId ? `/runs/${validRunId}` : null,
    refresh,
    (data) => Boolean(validRunId && (!data || !["completed", "succeeded", "failed"].includes(data.status))),
  );

  const obsParams = new URLSearchParams();
  if (severityFilter) obsParams.set("severity", severityFilter);
  if (statusFilter) obsParams.set("status", statusFilter);
  if (alignmentFilter.trim()) obsParams.set("alignment", alignmentFilter.trim());
  if (ruleFilter.trim()) obsParams.set("rule", ruleFilter.trim());
  if (cursor) obsParams.set("cursor", cursor);
  const obsQuery = obsParams.toString();

  const observationsState = useRemote<ObservationSummary[]>(
    api,
    runState.data?.revision_id === revisionId && runState.data.status === "completed"
      ? `/runs/${validRunId}/observations${obsQuery ? `?${obsQuery}` : ""}` : null,
    refresh,
  );

  const effectiveObsId = (linkedObservationId && runState.data?.revision_id === revisionId ? linkedObservationId : undefined)
    ?? observationsState.data?.find((item) => item.id === selectedObsId)?.id
    ?? observationsState.data?.[0]?.id ?? "";
  useEffect(() => {
    setDecision("confirm");
    setReason("");
    setAmendNote("");
    setComparatorId("");
    setReviewError(null);
  }, [effectiveObsId]);
  const observationDetail = useRemote<ObservationDetail>(
    api,
    effectiveObsId ? `/observations/${effectiveObsId}` : null,
    refresh,
  );

  const exportState = useRemote<ExportJob>(
    api,
    activeExportId ? `/exports/${activeExportId}` : null,
    refresh,
    (data) => Boolean(activeExportId && (!data || !["completed", "succeeded", "failed"].includes(data.status))),
  );

  async function launchRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLaunching(true);
    setLaunchError(null);
    try {
      const pins = JSON.stringify({ rule_pack_version: rulePackVersion.trim(), corpus_version: corpusVersion.trim(),
        engineering_date: engineering ? engineeringDate : undefined });
      if (retry.current?.pins !== pins) retry.current = {pins, key: crypto.randomUUID()};
      const created = await api<AnalysisRun>(`/revisions/${revisionId}/runs`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": retry.current.key,
        },
        body: pins,
      });
      switchRun(created.id);
      retry.current = null;
      setNeedsApproval(false);
      setRefresh((v) => v + 1);
    } catch (error) {
      const apiErr = error instanceof ApiError ? error : undefined;
      setNeedsApproval(apiErr?.code === "approval_required");
      setLaunchError({ message: (error as Error).message, status: apiErr?.status });
    } finally {
      setLaunching(false);
    }
  }

  function switchRun(id: string) {
    setLinkedObservationId("");
    setActiveRunId(id);
    setActiveExportId("");
    setExportError("");
    setSelectedObsId("");
    setCursor("");
  }

  async function approvePack(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const approval = await api<{ reason: string }>(`/projects/${revision?.project_id}/comparison-packs/${encodeURIComponent(rulePackVersion)}/approval`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: approvalReason }),
      });
      setNeedsApproval(false);
      setApprovalResult(`Recorded project approval · ${approval.reason}`);
      setLaunchError(null);
    } catch (error) {
      setLaunchError({ message: (error as Error).message });
    }
  }

  async function submitReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const detail = observationDetail.data;
    if (!detail) return;
    setReviewBusy(true);
    setReviewError(null);
    try {
      await api(`/observations/${detail.id}/reviews`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          reason: reason.trim(),
          amendments: decision === "amend" ? { note: amendNote.trim(), comparator_fact_id: comparatorId || undefined } : undefined,
          expected_version: detail.current_version,
        }),
      });
      setReason("");
      setAmendNote("");
      setRefresh((v) => v + 1);
      onReviewed();
    } catch (error) {
      const apiErr = error instanceof ApiError ? error : undefined;
      setReviewError({ message: (error as Error).message, stale: apiErr?.status === 409 });
    } finally {
      setReviewBusy(false);
    }
  }

  async function requestExport() {
    if (!activeRunId) return;
    setExportBusy(true);
    setExportError("");
    try {
      const job = await api<ExportJob>(`/runs/${activeRunId}/exports`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scope: exportScope }),
      });
      setActiveExportId(job.id);
      setRefresh((v) => v + 1);
    } catch (error) {
      setExportError((error as Error).message);
    } finally {
      setExportBusy(false);
    }
  }

  async function downloadExport(url: string) {
    try {
      const blob = await fetchAuthorizedBlob(url);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `dpr-sentinel-run-${shortHash(activeRunId, 8)}.pdf`;
      link.click();
      URL.revokeObjectURL(objectUrl);
    } catch (error) {
      setExportError((error as Error).message);
    }
  }

  const observations = observationsState.data ?? [];
  const impactSummary = runState.data?.impact_summary;
  const totals = Object.entries(impactSummary?.totals ?? {});

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Scale className="h-4 w-4 text-[#144d63]" />
              Validation Run & Compliance Queue
            </CardTitle>
            <CardDescription>
              Compare schedule measurements with cited reference values using the approved project comparison pack.
            </CardDescription>
          </div>
          {runState.data && (
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="outline">Run {shortHash(runState.data.id, 8)}</Badge>
              <Badge variant="info">{runState.data.status}</Badge>
              {runState.data.stage && <Badge variant="secondary">Stage: {runState.data.stage}</Badge>}
            </div>
          )}
        </CardHeader>
        <CardContent className="space-y-4">
          {canSubmit ? (
            <form className="grid gap-3 sm:grid-cols-12 sm:items-end" onSubmit={launchRun}>
              <label className="field sm:col-span-4">Rule pack version
                <Input value={rulePackVersion} onChange={(e) => setRulePackVersion(e.target.value)} required />
              </label>
              <label className="field sm:col-span-4">Corpus version
                <Input value={corpusVersion} onChange={(e) => setCorpusVersion(e.target.value)} required />
              </label>
              <div className="sm:col-span-4">
                <Button type="submit" variant="primary" className="w-full"
                  disabled={launching || !revision?.sealed_at || Boolean(revision.coverage?.pending)}
                  title={!revision?.sealed_at ? "Seal the revision manifest before starting a validation run" : undefined}>
                  <Play className="h-3.5 w-3.5" />Run checks
                </Button>
              </div>
              <label className="flex items-center gap-2 text-sm sm:col-span-6">
                <input type="checkbox" checked={engineering} onChange={(event) => setEngineering(event.target.checked)} />
                Include geometry, checklist and BOQ checks
              </label>
              {engineering && <label className="field sm:col-span-6">Regulatory applicability date
                <Input type="date" required value={engineeringDate} onChange={(event) => setEngineeringDate(event.target.value)} />
              </label>}
            </form>
          ) : <Alert variant="info">Analysis runs are submitted by analysts and project owners. You can inspect completed runs and findings here.</Alert>}
          {Boolean(recentRuns.data?.length) && (
            <label className="field">Recent revision runs
              <Select value={recentRuns.data?.some((r) => r.id === activeRunId) ? activeRunId : ""}
                      onChange={(event) => switchRun(event.target.value)}>
                <option value="">Select a run</option>
                {recentRuns.data?.map((r) => <option key={r.id} value={r.id}>{r.created_at} · {r.id}</option>)}
              </Select>
            </label>
          )}

          {!revision?.sealed_at && (
            <Alert variant="info">
              Seal the active revision manifest in <strong>Evidence & Facts</strong> before launching an analysis run.
            </Alert>
          )}

          {activeRunId.trim() !== "" && !validRunId && (
            <Alert variant="warning">Enter a valid Run UUID to load run status and observations.</Alert>
          )}

          {launchError && (
            <Alert variant="error" role="alert">{launchError.message}</Alert>
          )}
          {canCurate && <details open={needsApproval} onToggle={(e) => setNeedsApproval(e.currentTarget.open)}>
            <summary className="cursor-pointer text-sm">Project comparison pack approval</summary>
            <form onSubmit={approvePack} className="space-y-2">
              <label className="field">Curator approval rationale
                <Input required maxLength={2000} value={approvalReason} onChange={(e) => setApprovalReason(e.target.value)} />
              </label>
              <p className="text-sm">This pack compares exact values at zero tolerance after unit conversion.
                Findings start as Advisory and require officer review.</p>
              <Button type="submit">Approve comparison pack</Button>
            </form>
          </details>}
          {approvalResult && <p className="text-sm">{approvalResult}</p>}
          {runState.data && runState.data.revision_id !== revisionId && <Alert variant="warning">This run belongs to a different revision.</Alert>}
          {runState.data?.revision_id === revisionId && <>
            {runState.data.regulatory_version &&
              <p className="break-all text-sm">Regulatory date {runState.data.engineering_date} · Snapshot {runState.data.regulatory_version}</p>}
            <p className="text-sm">{Object.entries(runState.data.counts ?? {}).map(([k,v]) => `${v} ${formatTitle(k)}`).join(" · ")}</p>
            {runState.data.errors?.map((e) => <Alert variant="warning" key={e.code}>{e.detail}</Alert>)}
          </>}

          {runState.error && (
            <Alert variant="error" role="alert">{runState.error}</Alert>
          )}

          {observationsState.error && (
            <Alert variant="error" role="alert">{observationsState.error}</Alert>
          )}
        </CardContent>
      </Card>
      {canCurate && revision?.project_id && <RegulatoryLibrary api={api} projectId={revision.project_id} openAnchor={openAnchor} />}

      {runState.data?.revision_id === revisionId && runState.data.status === "completed" && (
        <div className="grid gap-4 lg:grid-cols-12">
          <Card className="lg:col-span-5">
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2">
                  <Filter className="h-4 w-4" />
                  Observation Queue
                </CardTitle>
                <Badge variant="secondary" className="tabular">
                  {observations.length} shown
                </Badge>
              </div>
              <div className="mt-2 grid grid-cols-2 gap-2">
                <Select value={severityFilter} onChange={(e) => { setSeverityFilter(e.target.value); setCursor(""); }}>
                  <option value="">All severities</option>
                  <option value="Critical">Critical</option>
                  <option value="Major">Major</option>
                  <option value="Minor">Minor</option>
                  <option value="Advisory">Advisory</option>
                </Select>
                <Select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setCursor(""); }}>
                  <option value="">All statuses</option>
                  <option value="pending">Pending review</option>
                  <option value="confirmed">Confirmed</option>
                  <option value="amended">Amended</option>
                  <option value="dismissed">Dismissed</option>
                  <option value="agreed">{runState.data?.engineering_date ? "Passing checks and equivalent pairs" : "Equivalent pairs"}</option>
                </Select>
                <Input
                  value={alignmentFilter}
                  onChange={(e) => { setAlignmentFilter(e.target.value); setCursor(""); }}
                  placeholder="Alignment filter"
                />
                <Input
                  value={ruleFilter}
                  onChange={(e) => { setRuleFilter(e.target.value); setCursor(""); }}
                  placeholder="Rule / clause filter"
                />
              </div>
            </CardHeader>
            <CardContent className="space-y-2">
              {observations.length === 0 && !observationsState.error && (
                <p className="text-sm text-slate-600">No observations returned for the selected filters.</p>
              )}
              <ul className="space-y-2">
                {observations.map((obs) => (
                  <li key={obs.id}>
                    <button
                      type="button"
                      onClick={() => { setLinkedObservationId(""); setSelectedObsId(obs.id); }}
                      className={`w-full cursor-pointer rounded-md border p-3 text-left transition-colors ${
                        effectiveObsId === obs.id
                          ? "border-[#0f293a] bg-[#0f293a]/5"
                          : "border-slate-200 bg-white hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <Badge variant={severityVariant(obs.severity)}>{obs.severity}</Badge>
                        <Badge variant={statusVariant(obs.status)} className="capitalize">
                          {formatTitle(obs.status)}
                        </Badge>
                      </div>
                      <p className="mt-1.5 text-sm font-semibold text-slate-900">{obs.title}</p>
                      <div className="mt-1 flex flex-wrap gap-2 text-xs text-slate-600">
                        {obs.station_label && <span className="tabular">{obs.station_label}</span>}
                        {obs.rule_code && <span className="font-mono">{obs.rule_code}</span>}
                        {obs.impact?.signed_exposure && (
                          <span className="font-medium text-slate-800 tabular">
                            {obs.impact.currency} {obs.impact.signed_exposure}
                          </span>
                        )}
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
              {observations.length === 50 && <Button onClick={() => setCursor(observations[49].id)}>Next page</Button>}
              {cursor && <Button onClick={() => setCursor("")}>First page</Button>}
            </CardContent>
          </Card>

          <div className="space-y-4 lg:col-span-7">
            <Card>
              <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>Observation Detail & Officer Decision</CardTitle>
                  <CardDescription>
                    Inspect compared source values, rule applicability basis, and record an immutable officer decision.
                  </CardDescription>
                </div>
                {observationDetail.data && (
                  <Badge variant="outline" className="tabular">
                    v{observationDetail.data.current_version}
                  </Badge>
                )}
              </CardHeader>
              <CardContent className="space-y-4">
                {observationDetail.error && (
                  <Alert variant="error" role="alert">{observationDetail.error}</Alert>
                )}
                {!effectiveObsId && !observationDetail.error && (
                  <p className="text-sm text-slate-600">Select an observation from the queue to review its evidence.</p>
                )}
                {observationDetail.data && (
                  <>
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={severityVariant(observationDetail.data.severity)}>
                          {observationDetail.data.severity}
                        </Badge>
                        <Badge variant={statusVariant(observationDetail.data.status)} className="capitalize">
                          {formatTitle(observationDetail.data.status)}
                        </Badge>
                        {observationDetail.data.clause_ref && (
                          <Badge variant="secondary">{observationDetail.data.clause_ref}</Badge>
                        )}
                      </div>
                      <h3 className="text-base font-semibold text-slate-900">{observationDetail.data.title}</h3>
                      {observationDetail.data.compared_facts?.map((fact) => (
                        <p className="text-sm" key={fact.fact_id}>
                          {formatTitle(fact.role)} · {fact.raw_value} · {fact.normalized_value} {fact.unit}
                        </p>
                      ))}
                      {observationDetail.data.deficiency && (
                        <p className="text-sm text-slate-700">{observationDetail.data.deficiency}</p>
                      )}
                      {observationDetail.data.rule_approvals?.map((approval) => (
                        <p className="text-sm" key={approval.approval_id}>
                          {approval.rule_code} v{approval.version} · Approved {approval.approved_at} · {approval.reason}
                        </p>
                      ))}
                      {observationDetail.data.suggested_action && (
                        <Alert variant="info">
                          <strong>Suggested action:</strong> {observationDetail.data.suggested_action}
                        </Alert>
                      )}
                    </div>

                    {observationDetail.data.impact && (
                      <div className="rounded border border-slate-200 bg-slate-50 p-3">
                        <LinkedImpact impact={observationDetail.data.impact} details />
                      </div>
                    )}
                    {observationDetail.data.evidence_links && observationDetail.data.evidence_links.length > 0 && (
                      <div className="space-y-2">
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                          Linked Source Evidence
                        </h4>
                        <div className="grid gap-2 sm:grid-cols-2">
                          {observationDetail.data.evidence_links.map((link, idx) => (
                            <div
                              key={`${link.evidence_id}-${idx}`}
                              className="flex items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                            >
                              <div className="min-w-0">
                                <span className="font-semibold capitalize text-slate-800">{link.role}</span>
                                {link.document_role && <span> · {formatTitle(link.document_role)}</span>}
                                <p>{link.label}</p>
                                {link.raw_value && (
                                  <p className={link.role === "requirement" ? "break-words text-slate-600" : "truncate text-slate-600"}>{link.raw_value}</p>
                                )}
                                {link.effective_from && <p>Effective {link.effective_from} to {link.effective_to ?? "open"}</p>}
                                {link.applicability && <p>{link.applicability}</p>}
                              </div>
                              <div className="flex shrink-0 gap-1">
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  onClick={() => openAnchor(link.evidence_id, "primary")}
                                >
                                  <FileSearch className="h-3.5 w-3.5" />
                                  Open
                                </Button>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => openAnchor(link.evidence_id, "secondary")}
                                  title="Open in split comparison pane"
                                >
                                  <Columns2 className="h-3.5 w-3.5" />
                                </Button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {observationDetail.data.reviews?.map((event) => (
                      <div className="rounded border border-slate-200 bg-white px-2.5 py-1.5" key={event.id}>
                        <p className="text-sm">v{event.new_version} · {formatTitle(event.decision)} · {event.reason}
                          {event.amendments?.note ? ` · ${event.amendments.note}` : ""}
                          {event.amendments?.comparator_fact_id ? ` · Comparator ${event.amendments.comparator_fact_id}` : ""}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">By {event.reviewer_username ?? shortHash(event.reviewer_id ?? "", 8)} · {event.created_at ? new Date(event.created_at).toLocaleString() : "time unavailable"}</p>
                      </div>
                    ))}
                    {canReview && observationDetail.data.status !== "agreed" && <form onSubmit={submitReview} className="space-y-3 rounded-md border border-slate-200 bg-slate-50 p-3">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <label className="field">
                          Officer decision
                          <Select
                            value={decision}
                            onChange={(e) => setDecision(e.target.value as OfficerDecision)}
                          >
                            <option value="confirm">Confirm finding</option>
                            <option value="amend">Amend finding</option>
                            <option value="dismiss">Dismiss finding</option>
                          </Select>
                        </label>
                        {decision === "amend" && (
                          <label className="field">
                            Amendment note
                            <Input
                              value={amendNote}
                              onChange={(e) => setAmendNote(e.target.value)}
                              placeholder="Amended value, severity, or action"
                              required
                            />
                          </label>
                        )}
                      </div>
                      {decision === "amend" && <label className="field">Officer-selected comparator (optional)
                        <Select value={comparatorId} onChange={(e) => setComparatorId(e.target.value)}>
                          <option value="">Leave match unresolved</option>
                          {observationDetail.data.compared_facts?.filter((f) => f.role === "comparator").map((f) => (
                            <option key={f.fact_id} value={f.fact_id}>{f.raw_value} · {f.fact_id}</option>
                          ))}
                        </Select>
                      </label>}
                      <label className="field">
                        Decision rationale
                        <Textarea
                          rows={2}
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          placeholder="Record engineering basis for confirmation, amendment, or dismissal..."
                          required
                        />
                      </label>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button type="submit" variant="primary" size="sm" disabled={reviewBusy}>
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Record decision
                        </Button>
                        {reviewError?.stale && (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setRefresh((v) => v + 1);
                              setReviewError(null);
                            }}
                          >
                            Reload observation
                          </Button>
                        )}
                      </div>
                      {reviewError && (
                        <Alert variant="error" role="alert">
                          {reviewError.message}
                        </Alert>
                      )}
                    </form>}
                    {!canReview && observationDetail.data.status !== "agreed" && (
                      <Alert variant="info">Only project members with the reviewer role can record a decision. This finding is read-only for your role.</Alert>
                    )}
                  </>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <IndianRupee className="h-4 w-4 text-[#144d63]" />
                    Financial Impact Exposure & Report Export
                  </CardTitle>
                  <CardDescription>
                    Estimated exposure uses the quantity difference and the cited BOQ rate. Totals cover the full run.
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    className="w-auto"
                    value={exportScope}
                    onChange={(e) => setExportScope(e.target.value as "reviewed" | "draft")}
                  >
                    <option value="reviewed">Reviewed scope</option>
                    <option value="draft">Draft scope</option>
                  </Select>
                  <Button type="button" size="sm" onClick={requestExport} disabled={exportBusy}>
                    <Download className="h-3.5 w-3.5" />
                    Export PDF
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {impactSummary && <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
                    <span className="text-xs text-slate-500">Net priced exposure</span>
                    <div className="mt-1 text-base font-semibold text-slate-900 tabular">
                      {totals.length ? totals.map(([currency, value]) => <div key={currency}>{currency} {value}</div>) : "—"}
                    </div>
                  </div>
                  <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
                    <span className="text-xs text-slate-500">Priced items</span>
                    <div className="mt-1 text-base font-semibold text-slate-900 tabular">
                      {impactSummary.priced ?? 0}
                    </div>
                  </div>
                  <div className="rounded border border-amber-200 bg-amber-50 px-3 py-2">
                    <span className="text-xs text-amber-800">Unpriced items</span>
                    <div className="mt-1 text-base font-semibold text-amber-950 tabular">
                      {impactSummary.unpriced ?? 0}
                    </div>
                  </div>
                  <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
                    <span className="text-xs text-slate-500">Overlaps excluded</span>
                    <div className="mt-1 text-base font-semibold text-slate-900 tabular">
                      {impactSummary.overlap ?? 0}
                    </div>
                  </div>
                </div>}

                {observations.some((obs) => Boolean(obs.impact)) && (
                  <div className="overflow-x-auto rounded border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-2.5 py-2 font-medium">Observation</th>
                          <th className="px-2.5 py-2 font-medium">Qty Delta × Rate</th>
                          <th className="px-2.5 py-2 font-medium">Exposure</th>
                          <th className="px-2.5 py-2 font-medium">Basis / Overlap</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {observations
                          .filter((obs) => Boolean(obs.impact))
                          .map((obs) => {
                            const imp = obs.impact!;
                            return (
                              <tr key={obs.id} className="bg-white">
                                <td className="px-2.5 py-2 font-medium text-slate-900">{obs.title}</td>
                                <td className="px-2.5 py-2 text-slate-700 tabular">
                                  ({imp.candidate_quantity ?? "—"} − {imp.boq_quantity ?? "—"}) {imp.unit ?? ""} ×{" "}
                                  {imp.unit_rate ?? "unpriced"}
                                </td>
                                <td className="px-2.5 py-2 tabular">
                                  {imp.pricing_status === "unpriced" || imp.signed_exposure === null ? (
                                    <Badge variant="warning">Unpriced</Badge>
                                  ) : (
                                    <span className="font-semibold text-slate-900">
                                      {imp.currency} {imp.signed_exposure}
                                      {imp.direction ? ` (${imp.direction})` : ""}
                                    </span>
                                  )}
                                  {imp.approved_adjustment && (
                                    <div className="text-[11px] text-emerald-700">
                                      Approved adj: {imp.currency} {imp.approved_adjustment}
                                    </div>
                                  )}
                                </td>
                                <td className="px-2.5 py-2 text-slate-600">
                                  <div>{imp.rate_source ?? "No rate source"}</div>
                                  {imp.overlap_group && (
                                    <div className="font-mono text-[11px]">Overlap: {imp.overlap_group}</div>
                                  )}
                                  {imp.assumptions.length > 0 && (
                                    <div className="text-[11px] text-slate-500">
                                      {imp.assumptions.join("; ")}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                      </tbody>
                    </table>
                  </div>
                )}

                {exportError && (
                  <Alert variant="error" role="alert">
                    {exportError}
                  </Alert>
                )}
                {exportState.error && <Alert variant="error">{exportState.error}</Alert>}
                {exportState.data && !exportState.data.content_url && <p>Export {exportState.data.status}</p>}

                {exportState.data?.content_url && (
                  <Alert variant="success" className="flex items-center justify-between gap-2">
                    <span>{formatTitle(exportState.data.scope)} export · {exportState.data.status}</span>
                    <Button
                      type="button"
                      size="sm"
                      variant="primary"
                      onClick={() => void downloadExport(exportState.data!.content_url!)}
                    >
                      Download ReportLab PDF
                    </Button>
                  </Alert>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
