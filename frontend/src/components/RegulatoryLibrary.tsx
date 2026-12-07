import React, { useState, type FormEvent } from "react";
import { type ApiClient, useRemote } from "../lib/api";
import { formatTitle } from "../lib/utils";
import { DOCUMENT_ROLES, SUPPORTED_UNITS } from "../types/api";
import { Pager } from "./Pager";
import { Alert } from "./ui/alert";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Input, Select, Textarea } from "./ui/input";

type Edition = { id: string; authority: string; edition: string; source_sha256: string; effective_from: string; effective_to: string | null; usage_rights: string };
type Clause = { id: string; label: string; authority: string; edition: string; printed_label: string; raw_text: string; applicability: string };
type Rule = {
  id: string;
  code: string;
  version: number;
  status: string;
  decision_version: number;
  clauses: Clause[];
  decisions: Array<{ id: string; decision: string; reason: string; created_at: string }>;
  specification: { severity: string; corrective_action: string; specification: Record<string, string | number | null> };
};
type Library = { editions: Edition[]; clauses: Clause[]; rules: Rule[]; can_curate: boolean; similarity_coverage?: string };

const pageSize = 25;

export function RegulatoryLibrary({ api, projectId, openAnchor }: {
  api: ApiClient;
  projectId: string;
  openAnchor: (id: string) => void;
}) {
  const base = `/projects/${projectId}/regulatory`;
  const [refresh, setRefresh] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState("");
  const [kind, setKind] = useState("geometry");
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<{ error: boolean; text: string }>();
  const [busy, setBusy] = useState(false);
  const library = useRemote<Library>(api, `${base}/library?limit=${pageSize}&offset=${offset}${filters}`, refresh);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const [name, value] of values) if (String(value).trim()) params.set(name, String(value).trim());
    setFilters(params.size ? `&${params}` : "");
    setOffset(0);
  }

  async function submit(event: FormEvent<HTMLFormElement>, task: (values: FormData) => Promise<void>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setNotice(undefined);
    try {
      await task(new FormData(form));
      setRefresh((value) => value + 1);
      form.reset();
      setNotice({ error: false, text: "Saved to the project regulatory library." });
    } catch (error) {
      setNotice({ error: true, text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  function post(path: string, payload: unknown) {
    return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  }

  return (
    <Card>
      <CardHeader><CardTitle>Regulatory library</CardTitle></CardHeader>
      <CardContent>
        <details>
          <summary className="cursor-pointer text-sm">Search editions, inspect clauses and manage rules</summary>
          <div className="mt-3 space-y-4">
            <form className="grid gap-2 sm:grid-cols-4 sm:items-end" onSubmit={search}>
              <label className="field">Clause search<Input name="q" maxLength={160} /></label>
              <label className="field">Authority<Input name="authority" maxLength={160} /></label>
              <label className="field">Edition filter<Input name="edition" maxLength={160} /></label>
              <label className="field">Applicability filter<Input name="applicability" maxLength={160} /></label>
              <label className="field">Effective on<Input name="effective_on" type="date" /></label>
              <label className="field">Rule status<Select name="status">
                <option value="">All statuses</option>
                {["draft", "approved", "rejected", "retired"].map((status) =>
                  <option key={status} value={status}>{formatTitle(status)}</option>)}
              </Select></label>
              <Button type="submit">Search library</Button>
            </form>
            {library.error && <Alert variant="error">{library.error}</Alert>}
            {notice && <Alert role="status" variant={notice.error ? "error" : "success"}>{notice.text}</Alert>}
            {library.data?.similarity_coverage === "unavailable" &&
              <Alert variant="warning">Local similarity search is unavailable. Exact clause results are shown.</Alert>}
            {library.data?.similarity_coverage === "bounded" &&
              <Alert variant="info">Similarity search covered the first 1,000 clauses in scope. Filter by authority or date to narrow the search.</Alert>}
            <details>
              <summary className="cursor-pointer text-sm">Registered editions</summary>
              <ul className="space-y-2 py-2 text-sm">
                {library.data?.editions.map((edition) => <li key={edition.id}>
                  <strong>{edition.authority} · {edition.edition}</strong>
                  <div>{edition.effective_from} to {edition.effective_to ?? "open"} · {edition.usage_rights}</div>
                  <div className="break-all font-mono text-xs">SHA-256 {edition.source_sha256}</div>
                </li>)}
              </ul>
            </details>
            <div className="space-y-2">
              <h3 className="text-sm font-semibold">Verified clauses</h3>
              {library.data?.clauses.length === 0 && <p className="text-sm">No clauses match these filters.</p>}
              {library.data?.clauses.map((clause) => (
                <div key={clause.id} className="space-y-1 rounded border border-slate-200 p-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong>{clause.authority} · {clause.edition} · {clause.label} · p. {clause.printed_label}</strong>
                    <Button type="button" size="sm" onClick={() => openAnchor(clause.id)}>Open clause</Button>
                    {library.data?.can_curate && <label className="flex items-center gap-2">
                      <input type="checkbox" checked={selected.includes(clause.id)} onChange={(event) => {
                        const checked = event.currentTarget.checked;
                        setSelected((ids) => checked ? [...ids, clause.id] : ids.filter((id) => id !== clause.id));
                      }} />
                      Cite in draft rule
                    </label>}
                  </div>
                  <p>{clause.raw_text}</p><p className="text-slate-600">{clause.applicability}</p>
                </div>
              ))}
            </div>
            <div className="space-y-2">
              <h3 className="text-sm font-semibold">Rule versions</h3>
              {library.data?.rules.length === 0 && <p className="text-sm">No rules match these filters.</p>}
              {library.data?.rules.map((rule) => (
                <details key={rule.id} className="rounded border border-slate-200 p-2 text-sm">
                  <summary className="cursor-pointer">{rule.code} · v{rule.version} · {formatTitle(rule.status)}</summary>
                  <dl className="mt-2 grid gap-x-4 sm:grid-cols-2">
                    {Object.entries(rule.specification.specification).filter(([, value]) => value !== null).map(([name, value]) =>
                      <div key={name}><dt className="inline font-medium">{formatTitle(name)} </dt><dd className="inline">{value}</dd></div>)}
                  </dl>
                  <p>{rule.specification.severity} · {rule.specification.corrective_action}</p>
                  {rule.clauses.map((clause) => <Button key={clause.id} size="sm" type="button" onClick={() => openAnchor(clause.id)}>
                    {clause.authority} · {clause.edition} · {clause.label}
                  </Button>)}
                  {rule.decisions.map((decision) =>
                    <p key={decision.id}>{formatTitle(decision.decision)} · {decision.created_at} · {decision.reason}</p>)}
                  {library.data?.can_curate && ["draft", "approved"].includes(rule.status) && (
                    <form className="mt-2 grid gap-2 sm:grid-cols-3 sm:items-end" onSubmit={(event) => void submit(event, async (values) => {
                      await post(`/regulatory/rules/${rule.id}/decisions`, {
                        decision: values.get("decision"), reason: values.get("reason"), expected_version: rule.decision_version,
                      });
                    })}>
                      <label className="field">Decision<Select name="decision">
                        {rule.status === "draft" ? <><option value="approve">Approve</option><option value="reject">Reject</option></>
                          : <option value="retire">Retire</option>}
                      </Select></label>
                      <label className="field">Rationale<Input name="reason" required maxLength={2000} /></label>
                      <Button type="submit" disabled={busy}>Record rule decision</Button>
                    </form>
                  )}
                </details>
              ))}
            </div>
            {library.data && <Pager offset={offset} setOffset={setOffset} pageSize={pageSize}
              count={Math.max(library.data.clauses.length, library.data.rules.length, library.data.editions.length)} />}
            {library.data?.can_curate && <>
              <details>
                <summary className="cursor-pointer text-sm">Register an edition</summary>
                <form className="mt-2 grid gap-2 sm:grid-cols-2" onSubmit={(event) => void submit(event, async (values) => {
                  await api(`${base}/editions`, { method: "POST", body: values });
                })}>
                  <label className="field">Authority<Input name="authority" required maxLength={160} /></label>
                  <label className="field">Edition<Input name="edition" required maxLength={160} /></label>
                  <label className="field">Effective from<Input name="effective_from" type="date" required /></label>
                  <label className="field">Effective to<Input name="effective_to" type="date" /></label>
                  <label className="field">Usage rights<Input name="usage_rights" required maxLength={160} /></label>
                  <label className="field">Local original PDF<Input name="file" type="file" accept="application/pdf,.pdf" required /></label>
                  <Button disabled={busy} type="submit">Register edition</Button>
                </form>
              </details>
              <details>
                <summary className="cursor-pointer text-sm">Verify a clause</summary>
                <form className="mt-2 grid gap-2 sm:grid-cols-2" onSubmit={(event) => void submit(event, async (values) => {
                  const region = String(values.get("region")).trim();
                  const coordinates = region ? region.split(",").map((value) => Number(value.trim())) : undefined;
                  if (coordinates && (coordinates.length !== 4 || coordinates.some((value) => !Number.isFinite(value)))) {
                    throw new Error("Supply four displayed coordinates between 0 and 1.");
                  }
                  await post(`/regulatory/editions/${values.get("edition_id")}/clauses`, {
                    label: values.get("label"), applicability: values.get("applicability"),
                    page_index: Number(values.get("page")) - 1, quote: values.get("quote"), region: coordinates,
                  });
                })}>
                  <label className="field">Source edition<Select name="edition_id" required>
                    {library.data.editions.map((edition) =>
                      <option value={edition.id} key={edition.id}>{edition.authority} · {edition.edition}</option>)}
                  </Select></label>
                  <label className="field">PDF page<Input name="page" type="number" min="1" max="300" required /></label>
                  <label className="field">Clause label<Input name="label" required maxLength={160} /></label>
                  <label className="field">Applicability note<Input name="applicability" required maxLength={160} /></label>
                  <label className="field">Exact PDF passage<Textarea name="quote" required maxLength={4000} /></label>
                  <label className="field">Displayed region, if needed<Input name="region" placeholder="left, top, right, bottom (0–1)" /></label>
                  <Button disabled={busy || !library.data.editions.length} type="submit">Verify and register clause</Button>
                </form>
              </details>
              <details>
                <summary className="cursor-pointer text-sm">Draft a rule</summary>
                <form className="mt-2 grid gap-2 sm:grid-cols-2" onSubmit={(event) => void submit(event, async (values) => {
                  const definition = Object.fromEntries(values);
                  const { code, version, severity, corrective_action, ...settings } = definition;
                  for (const [name, value] of Object.entries(settings)) if (value === "") delete settings[name];
                  await post(`${base}/rules`, { code, version: Number(version), severity, corrective_action,
                    clause_ids: selected, specification: settings });
                  setSelected([]);
                })}>
                  <label className="field">Rule code<Input name="code" required maxLength={160} /></label>
                  <label className="field">Rule version<Input name="version" type="number" min="1" required /></label>
                  <label className="field">Severity<Select name="severity">
                    {["Advisory", "Minor", "Major", "Critical"].map((level) => <option key={level}>{level}</option>)}
                  </Select></label>
                  <label className="field">Corrective action<Input name="corrective_action" required maxLength={160} /></label>
                  <label className="field">Check type<Select name="kind" value={kind} onChange={(event) => setKind(event.target.value)}>
                    <option value="geometry">Geometry</option><option value="completeness">Checklist</option>
                    <option value="boq">BOQ and pricing</option>
                  </Select></label>
                  {kind !== "boq" && <label className="field">Submission role<Select name="document_role">
                    {DOCUMENT_ROLES.filter((role) => kind !== "geometry" || ["schedule", "report", "drawing", "gad"].includes(role))
                      .map((role) => <option key={role} value={role}>{formatTitle(role)}</option>)}
                  </Select></label>}
                  {kind === "geometry" && <>
                    <label className="field">Parameter<Input name="parameter" required maxLength={160} /></label>
                    <label className="field">Comparator<Select name="comparator">
                      <option value="min">Minimum</option><option value="max">Maximum</option><option value="equal">Equal</option>
                    </Select></label>
                    <label className="field">Limit<Input name="limit" required inputMode="decimal" /></label>
                    <label className="field">Unit<Select name="unit">{SUPPORTED_UNITS.map((unit) => <option key={unit}>{unit}</option>)}</Select></label>
                    {["alignment", "carriageway", "structure"].map((name) =>
                      <label key={name} className="field">{formatTitle(name)} scope (optional)<Input name={name} maxLength={160} /></label>)}
                    <label className="field">Start station in metres (optional)<Input name="station_min_m" inputMode="decimal" /></label>
                    <label className="field">End station in metres (optional)<Input name="station_max_m" inputMode="decimal" /></label>
                  </>}
                  {kind === "completeness" && <label className="field">Required localized text (optional)<Input name="required_text" maxLength={160} /></label>}
                  {kind === "boq" && <>
                    <label className="field">Currency<Input name="currency" pattern="[A-Z]{3}" required /></label>
                    <label className="field">Money decimal places<Input name="money_places" type="number" min="0" max="4" required /></label>
                    <label className="field">Pricing basis (optional)<Input name="pricing_basis" maxLength={160} /></label>
                  </>}
                  {kind !== "completeness" && <label className="field">Tolerance<Input name="tolerance" required inputMode="decimal" /></label>}
                  <div className="flex items-center gap-2 text-sm">
                    <span>{selected.length} clauses selected</span>
                    {selected.length > 0 && <Button type="button" size="sm" onClick={() => setSelected([])}>Clear</Button>}
                  </div>
                  <Button disabled={busy || !selected.length} type="submit">Save rule draft</Button>
                </form>
              </details>
            </>}
          </div>
        </details>
      </CardContent>
    </Card>
  );
}
