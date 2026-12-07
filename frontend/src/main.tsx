import React, { FormEvent, Suspense, lazy, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  FileCheck2,
  GitCompare,
  LogOut,
  MapPin,
  Network,
  Scale,
  Shield,
  Users,
} from "lucide-react";
import { AuthGate, type Session } from "./components/AuthGate";
import { ChainageWorkspace } from "./components/ChainageWorkspace";
import { IngestionWorkspace } from "./components/IngestionWorkspace";
import { ObservationWorkspace } from "./components/ObservationWorkspace";
import { ProjectMembersPanel } from "./components/ProjectMembersPanel";
import { ProjectReviewQueue } from "./components/ProjectReviewQueue";
import { RevisionSelectorCard } from "./components/RevisionBar";
import { RevisionDiffWorkspace } from "./components/RevisionDiffWorkspace";
import { Alert } from "./components/ui/alert";
import { Badge } from "./components/ui/badge";
import { Button } from "./components/ui/button";
import { Tabs, type TabItem } from "./components/ui/tabs";
import { useRemote, type RemoteState } from "./lib/api";
import { SplitEvidencePane, type Anchor } from "./PdfEvidence";
import "./style.css";
import type { Revision } from "./types/api";

const PAGE_SIZE = 25;

const GraphWorkspace = lazy(() =>
  import("./components/GraphWorkspace").then((mod) => ({ default: mod.GraphWorkspace })),
);

type WorkbenchTab = "evidence" | "observations" | "graph" | "chainage" | "diff";

function RevisionWorkbench({
  session,
  revisionId,
  revision,
  revisions,
  onMutated,
  queueFocus,
}: {
  session: Session;
  revisionId: string;
  revision: RemoteState<Revision>;
  revisions: Revision[];
  onMutated: () => void;
  queueFocus?: { id: string; runId: string };
}) {
  const [refresh, setRefresh] = useState(0);
  const [activeTab, setActiveTab] = useState<WorkbenchTab>("evidence");
  const [primaryId, setPrimaryId] = useState("");
  const [secondaryId, setSecondaryId] = useState("");
  const [focusedObservation, setFocusedObservation] = useState<{ id: string; runId: string }>();

  useEffect(() => {
    if (!queueFocus) return;
    setFocusedObservation(queueFocus);
    setActiveTab("observations");
  }, [queueFocus?.id, queueFocus?.runId]);

  const primaryAnchor = useRemote<Anchor>(session.api, primaryId ? `/evidence/${primaryId}` : null, refresh);
  const secondaryAnchor = useRemote<Anchor>(session.api, secondaryId ? `/evidence/${secondaryId}` : null, refresh);

  const data = revision.data;
  const canSubmit = session.roles.includes("owner") || session.roles.includes("analyst");
  const canReview = session.roles.includes("reviewer");
  const canCurate = session.roles.includes("regulatory_curator");
  const coverage = data?.coverage;
  const extractionState = JSON.stringify(coverage);
  const reviewCount = coverage ? coverage.needs_review + coverage.failed : 0;

  function openAnchor(id: string, slot: "primary" | "secondary" = "primary") {
    if (!id) {
      setPrimaryId("");
      return;
    }
    if (slot === "secondary") {
      setSecondaryId(id);
    } else {
      setPrimaryId(id);
    }
  }

  function handleSelectObservation(observationId: string, runId: string) {
    setFocusedObservation({ id: observationId, runId });
    setActiveTab("observations");
  }

  const tabs: TabItem<WorkbenchTab>[] = [
    {
      id: "evidence",
      label: "Evidence & Facts",
      badge: reviewCount > 0 ? reviewCount : undefined,
      icon: <FileCheck2 className="h-3.5 w-3.5" />,
    },
    {
      id: "observations",
      label: "Observations & Impact",
      icon: <Scale className="h-3.5 w-3.5" />,
    },
    {
      id: "graph",
      label: "Knowledge Graph",
      icon: <Network className="h-3.5 w-3.5" />,
    },
    {
      id: "chainage",
      label: "Chainage Strip",
      icon: <MapPin className="h-3.5 w-3.5" />,
    },
    {
      id: "diff",
      label: "Revision Diff",
      badge: revisions.length > 1 ? revisions.length : undefined,
      icon: <GitCompare className="h-3.5 w-3.5" />,
    },
  ];

  return (
    <div className="space-y-4">
      {revision.error && (
        <Alert variant="error" role="alert">
          {revision.error}
        </Alert>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs items={tabs} active={activeTab} onChange={setActiveTab} ariaLabel="Workbench views" />
        {(primaryId || secondaryId) && (
          <div className="flex items-center gap-2 text-xs text-slate-600">
            <Badge variant="outline">
              {primaryId && secondaryId ? "Split PDF view active" : "PDF viewer active"}
            </Badge>
            {secondaryId && (
              <Button type="button" size="sm" variant="ghost" onClick={() => setSecondaryId("")}>
                Close compare
              </Button>
            )}
          </div>
        )}
      </div>

      {activeTab === "evidence" && (
        <IngestionWorkspace
          api={session.api}
          revisionId={revisionId}
          revision={data}
          extractionState={extractionState}
          onMutated={() => {
            setRefresh((v) => v + 1);
            onMutated();
          }}
          openAnchor={openAnchor}
          primaryAnchor={primaryAnchor.data}
          secondaryAnchor={secondaryAnchor.data}
          canSubmit={canSubmit}
          canCorrect={canReview}
        />
      )}

      {activeTab === "observations" && (
        <ObservationWorkspace
          api={session.api}
          revisionId={revisionId}
          revision={data}
          openAnchor={openAnchor}
          initialObservationId={focusedObservation?.id}
          initialRunId={focusedObservation?.runId}
          canSubmit={canSubmit}
          canReview={canReview}
          canCurate={canCurate}
          onReviewed={() => { setRefresh((v) => v + 1); onMutated(); }}
        />
      )}

      {activeTab === "graph" && (
        <Suspense fallback={<div className="panel text-sm text-slate-600">Loading graph viewer...</div>}>
          <GraphWorkspace
            api={session.api}
            revisionId={revisionId}
            openAnchor={openAnchor}
            onSelectObservation={handleSelectObservation}
          />
        </Suspense>
      )}

      {activeTab === "chainage" && (
        <ChainageWorkspace
          api={session.api}
          revisionId={revisionId}
          openAnchor={openAnchor}
          onSelectObservation={handleSelectObservation}
        />
      )}

      {activeTab === "diff" && data && (
        <RevisionDiffWorkspace
          api={session.api}
          revisions={revisions}
          currentRevision={data}
          openAnchor={openAnchor}
          onSelectObservation={handleSelectObservation}
        />
      )}

      {primaryAnchor.error && (
        <Alert variant="error" role="alert">
          {primaryAnchor.error}
        </Alert>
      )}
      {secondaryAnchor.error && (
        <Alert variant="error" role="alert">
          {secondaryAnchor.error}
        </Alert>
      )}

      <SplitEvidencePane
        primary={primaryAnchor.data}
        secondary={secondaryAnchor.data}
        onClearPrimary={() => setPrimaryId("")}
        onClearSecondary={() => setSecondaryId("")}
        onSwap={() => {
          setPrimaryId(secondaryId);
          setSecondaryId(primaryId);
        }}
      />
    </div>
  );
}

function ProjectWorkspace({ session }: { session: Session }) {
  const [refresh, setRefresh] = useState(0);
  const [offset, setOffset] = useState(0);
  const [revisionId, selectRevision] = useState("");
  const [queueFocus, setQueueFocus] = useState<{ id: string; runId: string }>();
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const [showMembers, setShowMembers] = useState(false);
  const canSubmit = session.roles.includes("owner") || session.roles.includes("analyst");
  const canReview = session.roles.includes("reviewer");

  const route = `/projects/${session.project.id}/revisions`;
  const revisions = useRemote<Revision[]>(session.api, `${route}?limit=${PAGE_SIZE}&offset=${offset}`, refresh);
  const selected = revisions.data?.find((item) => item.id === revisionId) ?? revisions.data?.[0];
  const selectedDetail = useRemote<Revision>(
    session.api,
    selected ? `/revisions/${selected.id}` : null,
    refresh,
    (data) => Boolean(data && (!data.sealed_at || (data.coverage?.pending ?? 0) > 0)),
  );

  function selectRevisionFromList(id: string) {
    selectRevision(id);
    setQueueFocus(undefined);
  }

  function openQueueItem(item: { id: string; run_id: string; revision_id: string }) {
    setQueueFocus({ id: item.id, runId: item.run_id });
    selectRevision(item.revision_id);
  }

  async function createRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const label = String(formData.get("label") ?? "").trim();
    const parentId = String(formData.get("parent_revision_id") ?? "").trim();
    setBusy(true);
    setFailure("");
    try {
      const revision = await session.api<Revision>(route, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          label,
          parent_revision_id: parentId || null,
        }),
      });
      selectRevision(revision.id);
      setQueueFocus(undefined);
      setOffset(0);
      setRefresh((value) => value + 1);
      form.reset();
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-xs sm:px-5">
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="break-words text-lg font-semibold text-slate-900">{session.project.name}</h2>
            {session.roles.map((role) => <Badge key={role} variant="outline">{role.replaceAll("_", " ")}</Badge>)}
          </div>
          <p className="text-xs text-slate-600">Signed in as <strong className="text-slate-800">{session.account.username}</strong></p>
        </div>
        {session.roles.includes("owner") && <Button type="button" size="sm" variant={showMembers ? "primary" : "outline"}
          onClick={() => setShowMembers((prev) => !prev)}><Users className="h-3.5 w-3.5" />Project access</Button>}
      </div>

      {showMembers && session.roles.includes("owner") && (
        <ProjectMembersPanel api={session.api} project={session.project} account={session.account} />
      )}
      <ProjectReviewQueue api={session.api} projectId={session.project.id} canReview={canReview}
        refresh={refresh} onOpen={openQueueItem} />

      <RevisionSelectorCard
        revisions={revisions.data ?? []}
        selected={selected}
        activeDetail={selectedDetail.data}
        onSelect={selectRevisionFromList}
        onCreate={createRevision}
        canCreate={canSubmit}
        offset={offset}
        pageSize={PAGE_SIZE}
        setOffset={setOffset}
        busy={busy}
        error={failure || revisions.error}
      />

      {selected && (
        <RevisionWorkbench
          key={selected.id}
          session={session}
          revisionId={selected.id}
          revision={selectedDetail}
          revisions={revisions.data ?? []}
          onMutated={() => setRefresh((value) => value + 1)}
          queueFocus={queueFocus}
        />
      )}
    </div>
  );
}

function App() {
  const [status, setStatus] = useState("Checking API");
  const [session, setSession] = useState<Session>();

  useEffect(() => {
    fetch("/api/v1/ready", { cache: "no-store" })
      .then((response) => setStatus(response.ok ? "API ready" : "API unavailable"))
      .catch(() => setStatus("API unavailable"));
  }, []);

  async function signOut() {
    if (!session) return;
    try { await session.api("/auth/logout", { method: "POST" }); }
    finally { setSession(undefined); }
  }

  return (
    <div className="min-h-screen bg-[#f1f5f9] text-slate-900">
      <header className="border-b border-[#0a1d2a] bg-[#0f293a] text-white shadow-xs">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-md bg-white/10 ring-1 ring-white/20">
              <Shield className="h-5 w-5 text-amber-300" />
            </div>
            <div>
              <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">DPR Sentinel</h1>
              <p className="text-xs text-slate-300">
                NHAI Technical Schedule & Evidence Verification Workbench
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <p
              role="status"
              className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                status === "API ready"
                  ? "bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-400/30"
                  : status === "API unavailable"
                    ? "bg-rose-500/20 text-rose-200 ring-1 ring-rose-400/30"
                    : "bg-white/10 text-slate-200"
              }`}
            >
              {status}
            </p>
            {session && <>
              <Button type="button" size="sm" variant="outline" className="border-white/25 bg-white/10 text-white hover:bg-white/20"
                onClick={() => setSession(undefined)}>Switch project</Button>
              <Button type="button" size="sm" variant="outline" className="border-white/25 bg-white/10 text-white hover:bg-white/20"
                onClick={() => void signOut()}><LogOut className="h-3.5 w-3.5" />Sign out</Button>
            </>}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-4 px-4 py-6 sm:px-8">
        {session ? (
          <ProjectWorkspace session={session} />
        ) : (
          <AuthGate onOpen={setSession} />
        )}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
