import React, { FormEvent, useEffect, useState } from "react";
import { CheckCircle2, FileSearch, History, PenLine, RefreshCw } from "lucide-react";
import { ApiError, useRemote, type ApiClient } from "../lib/api";
import { formatTimestamp, shortHash } from "../lib/utils";
import {
  SUPPORTED_UNITS,
  type AnchorDetail,
  type FactHistory,
  type FactUnit,
} from "../types/api";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select, Textarea } from "./ui/input";

function FactCard({
  api,
  factId,
  anchor,
  secondaryAnchor,
  onOpenAnchor,
  onCorrected,
  canCorrect,
}: {
  api: ApiClient;
  factId: string;
  anchor: AnchorDetail;
  secondaryAnchor?: AnchorDetail;
  onOpenAnchor: (evidenceId: string, slot?: "primary" | "secondary") => void;
  onCorrected: () => void;
  canCorrect: boolean;
}) {
  const [refresh, setRefresh] = useState(0);
  const [editing, setEditing] = useState(false);
  const [rawValue, setRawValue] = useState("");
  const [normalizedValue, setNormalizedValue] = useState("");
  const [unit, setUnit] = useState<FactUnit>("m");
  const [reason, setReason] = useState("");
  const [evidenceIds, setEvidenceIds] = useState<string[]>([anchor.id]);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "success" | "error"; text: string; stale?: boolean } | null>(null);

  const history = useRemote<FactHistory>(api, `/facts/${factId}/history`, refresh);
  const current = history.data?.versions.find((v) => v.version === history.data?.current_version)
    ?? history.data?.versions[history.data.versions.length - 1];

  useEffect(() => {
    if (!current) return;
    setRawValue(current.raw_value);
    setNormalizedValue(current.normalized_value);
    if (SUPPORTED_UNITS.includes(current.unit as FactUnit)) {
      setUnit(current.unit as FactUnit);
    }
    setEvidenceIds(current.evidence_ids.length > 0 ? current.evidence_ids : [anchor.id]);
  }, [current?.version, current?.raw_value, current?.normalized_value, current?.unit, anchor.id]);

  const candidateEvidence = Array.from(
    new Set([
      anchor.id,
      ...(current?.evidence_ids ?? []),
      ...(secondaryAnchor && secondaryAnchor.revision_id === anchor.revision_id ? [secondaryAnchor.id] : []),
    ]),
  );

  function toggleEvidence(id: string) {
    setEvidenceIds((prev) =>
      prev.includes(id) ? (prev.length > 1 ? prev.filter((item) => item !== id) : prev) : [...prev, id],
    );
  }

  async function submitCorrection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!history.data) return;
    setBusy(true);
    setFeedback(null);
    try {
      await api(`/facts/${factId}/corrections`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_version: history.data.current_version,
          raw_value: rawValue.trim(),
          normalized_value: normalizedValue.trim(),
          unit,
          evidence_ids: evidenceIds,
          reason: reason.trim(),
        }),
      });
      setReason("");
      setEditing(false);
      setFeedback({ kind: "success", text: "Recorded immutable correction version." });
      setRefresh((value) => value + 1);
      onCorrected();
    } catch (error) {
      const apiErr = error instanceof ApiError ? error : undefined;
      setFeedback({
        kind: "error",
        text: (error as Error).message,
        stale: apiErr?.status === 409,
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 rounded-md border border-slate-200 bg-slate-50/70 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="default" className="font-mono text-[11px]">
            Fact {shortHash(factId, 8)}
          </Badge>
          {history.data && (
            <Badge variant="outline" className="tabular">
              v{history.data.current_version}
            </Badge>
          )}
          {current && (
            <span className="text-sm font-semibold text-slate-900 tabular">
              {current.normalized_value} {current.unit}
              <span className="ml-2 text-xs font-normal text-slate-600">(raw: “{current.raw_value}”)</span>
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <Button type="button" size="sm" variant="outline" onClick={() => setRefresh((v) => v + 1)}>
            <RefreshCw className="h-3 w-3" />
          </Button>
          {canCorrect && <Button
            type="button"
            size="sm"
            variant={editing ? "secondary" : "primary"}
            onClick={() => {
              setEditing((prev) => !prev);
              setFeedback(null);
            }}
          >
            <PenLine className="h-3 w-3" />
            {editing ? "Cancel" : "Correct fact"}
          </Button>}
        </div>
      </div>

      {history.loading && !history.data && (
        <p className="text-xs text-slate-500">Loading fact version history...</p>
      )}

      {history.error && (
        <Alert variant="error" role="alert">
          {history.error}
        </Alert>
      )}

      {current && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
          <span>Cited anchors:</span>
          {current.evidence_ids.map((id) => (
            <Button
              key={id}
              type="button"
              size="sm"
              variant="outline"
              className="h-6 px-2 py-0 font-mono text-[11px]"
              onClick={() => onOpenAnchor(id, "primary")}
            >
              <FileSearch className="h-3 w-3" />
              {shortHash(id, 8)}
            </Button>
          ))}
        </div>
      )}

      {history.data && history.data.events.length > 0 && (
        <div className="space-y-1.5 border-t border-slate-200 pt-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
            <History className="h-3.5 w-3.5" />
            Correction Audit History
          </div>
          <ul className="space-y-1.5">
            {history.data.events.map((evt) => {
              const ver = history.data?.versions.find((v) => v.version === evt.new_version);
              return (
                <li key={evt.id} className="rounded border border-slate-200 bg-white px-2.5 py-1.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-slate-900">
                      v{evt.prior_version} → v{evt.new_version}
                      {ver && ` · ${ver.normalized_value} ${ver.unit}`}
                    </span>
                    <span className="text-slate-500">{formatTimestamp(evt.created_at)}</span>
                  </div>
                  <p className="mt-0.5 text-slate-700">{evt.reason}</p>
                  <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                    Reviewer {shortHash(evt.reviewer_id, 10)}
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {editing && history.data && (
        <form onSubmit={submitCorrection} className="space-y-3 rounded border border-slate-300 bg-white p-3">
          <div className="flex items-center justify-between text-xs text-slate-600">
            <span className="font-semibold text-slate-800">Reviewer Correction (Requires reviewer role)</span>
            <span className="font-mono">expected_version = {history.data.current_version}</span>
          </div>
          <div className="grid gap-2.5 sm:grid-cols-3">
            <label className="field">
              Raw source text
              <Input
                value={rawValue}
                onChange={(e) => setRawValue(e.target.value)}
                maxLength={500}
                required
              />
            </label>
            <label className="field">
              Normalized decimal
              <Input
                value={normalizedValue}
                onChange={(e) => setNormalizedValue(e.target.value)}
                pattern="^[+-]?([0-9]{1,18}(\.[0-9]{1,9})?|\.[0-9]{1,9})$"
                title="Decimal number up to 9 decimal places"
                required
              />
            </label>
            <label className="field">
              Unit
              <Select value={unit} onChange={(e) => setUnit(e.target.value as FactUnit)}>
                {SUPPORTED_UNITS.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </Select>
            </label>
          </div>

          <div className="space-y-1">
            <span className="text-xs font-medium text-slate-700">Same-revision supporting evidence IDs</span>
            <div className="flex flex-wrap gap-2">
              {candidateEvidence.map((id) => (
                <label
                  key={id}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-slate-200 bg-slate-50 px-2 py-1 font-mono text-xs"
                >
                  <input
                    type="checkbox"
                    checked={evidenceIds.includes(id)}
                    onChange={() => toggleEvidence(id)}
                  />
                  <span>{shortHash(id, 10)}</span>
                </label>
              ))}
            </div>
          </div>

          <label className="field">
            Correction reason
            <Textarea
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={2000}
              placeholder="Explain why the extracted candidate measurement was corrected or confirmed..."
              required
            />
          </label>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={busy}>
              <CheckCircle2 className="h-3.5 w-3.5" />
              Save correction
            </Button>
            {feedback?.stale && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setRefresh((v) => v + 1);
                  setFeedback(null);
                }}
              >
                Reload latest version
              </Button>
            )}
          </div>
        </form>
      )}

      {feedback && (
        <Alert variant={feedback.kind === "success" ? "success" : "error"} role="alert">
          {feedback.text}
        </Alert>
      )}
    </div>
  );
}

export function FactInspector({
  api,
  anchor,
  secondaryAnchor,
  onOpenAnchor,
  onCorrected,
  canCorrect,
}: {
  api: ApiClient;
  anchor: AnchorDetail;
  secondaryAnchor?: AnchorDetail;
  onOpenAnchor: (evidenceId: string, slot?: "primary" | "secondary") => void;
  onCorrected: () => void;
  canCorrect: boolean;
}) {
  const facts = anchor.facts ?? [];

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div>
          <CardTitle>Extracted Candidate Facts & Corrections</CardTitle>
          <CardDescription>
            Decimal measurements linked to anchor {shortHash(anchor.id, 10)} with append-only reviewer correction history.
          </CardDescription>
        </div>
        <Badge variant="secondary" className="tabular">
          {facts.length} linked {facts.length === 1 ? "fact" : "facts"}
        </Badge>
      </CardHeader>
      <CardContent>
        {facts.length === 0 ? (
          <p className="text-sm text-slate-600">
            No numeric candidate measurement fact is attached to this anchor. Select a table cell, drawing callout, or
            extracted measurement anchor to inspect or correct its value.
          </p>
        ) : (
          <div className="space-y-3">
            {facts.map((fact) => (
              <FactCard
                key={fact.id}
                api={api}
                factId={fact.id}
                anchor={anchor}
                secondaryAnchor={secondaryAnchor}
                onOpenAnchor={onOpenAnchor}
                onCorrected={onCorrected}
                canCorrect={canCorrect}
              />
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
