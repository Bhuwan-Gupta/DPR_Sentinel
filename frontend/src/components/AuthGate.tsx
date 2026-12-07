import React, { FormEvent, useEffect, useMemo, useState } from "react";
import { FolderPlus, KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { apiFor, type ApiClient } from "../lib/api";
import type { Account, Project, ProjectRole } from "../types/api";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input } from "./ui/input";

export type Session = {
  api: ApiClient;
  project: Project;
  account: Account;
  roles: ProjectRole[];
};

type SetupState = { setup_required: boolean };

export function AuthGate({ onOpen }: { onOpen: (session: Session) => void }) {
  const api = useMemo(() => apiFor(), []);
  const [account, setAccount] = useState<Account>();
  const [projects, setProjects] = useState<Project[]>([]);
  const [setupRequired, setSetupRequired] = useState<boolean>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [success, setSuccess] = useState("");

  async function loadWorkspace() {
    const current = await api<Account>("/auth/me");
    const accessible = await api<Project[]>("/projects");
    setAccount(current);
    setProjects(accessible);
  }

  useEffect(() => {
    let active = true;
    async function restore() {
      try {
        const setup = await api<SetupState>("/auth/setup-status");
        if (active) setSetupRequired(setup.setup_required);
        try {
          const current = await api<Account>("/auth/me");
          const accessible = await api<Project[]>("/projects");
          if (active) {
            setAccount(current);
            setProjects(accessible);
          }
        } catch (error) {
          if ((error as { status?: number }).status !== 401 && active) setFailure((error as Error).message);
        }
      } catch (error) {
        if (active) setFailure(`DPR Sentinel could not connect to its local API: ${(error as Error).message}`);
      } finally {
        if (active) setLoading(false);
      }
    }
    void restore();
    return () => { active = false; };
  }, [api]);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setFailure("");
    try {
      await api("/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: values.get("username"), password: values.get("password") }),
      });
      await loadWorkspace();
      setSuccess("Signed in. Choose a project to continue.");
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function bootstrap(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setFailure("");
    try {
      await api("/auth/setup", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: values.get("username"), password: values.get("password"), confirm_password: values.get("confirm_password") }),
      });
      setSetupRequired(false);
      await loadWorkspace();
      setSuccess("Local account created. You now have owner access to existing local projects.");
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!account) return;
    const form = event.currentTarget;
    const name = String(new FormData(form).get("name") ?? "").trim();
    setBusy(true);
    setFailure("");
    try {
      const created = await api<Project>("/projects", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
      });
      const project = { ...created, roles: ["owner"] as ProjectRole[] };
      setProjects((items) => [project, ...items]);
      form.reset();
      setSuccess(`Project “${project.name}” is ready.`);
    } catch (error) {
      setFailure((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    setBusy(true);
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      setAccount(undefined);
      setProjects([]);
      setSuccess("");
      setBusy(false);
    }
  }

  function openProject(project: Project) {
    if (!account) return;
    onOpen({ api, account, project, roles: project.roles ?? [] });
  }

  if (loading) {
    return <Card><CardContent><p role="status" className="text-sm text-slate-600">Checking your secure local session…</p></CardContent></Card>;
  }

  return (
    <div className="grid gap-4 lg:grid-cols-12">
      <Card className="lg:col-span-8">
        <CardHeader>
          <CardTitle>{account ? "Your DPR projects" : setupRequired ? "Set up your local account" : "Sign in to DPR Sentinel"}</CardTitle>
          <CardDescription>
            {account
              ? `Signed in as ${account.username}. Select a project, or create a new workspace.`
              : setupRequired
                ? "One-time setup for this loopback installation. This first account becomes owner of existing local projects; additional users receive named project roles."
                : "Sign in with your project account. Sessions are private, browser-managed and expire automatically."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {!account && setupRequired && (
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => void bootstrap(event)}>
              <label className="field">Username
                <Input name="username" minLength={3} maxLength={80} autoComplete="username" required />
              </label>
              <label className="field">Password (12 characters minimum)
                <Input name="password" type="password" minLength={12} maxLength={1024} autoComplete="new-password" required />
              </label>
              <label className="field sm:col-span-2">Confirm password
                <Input name="confirm_password" type="password" minLength={12} maxLength={1024} autoComplete="new-password" required />
              </label>
              <div className="sm:col-span-2"><Button variant="primary" disabled={busy}>Create secure local account</Button></div>
            </form>
          )}
          {!account && setupRequired === false && (
            <form className="grid gap-3 sm:grid-cols-2 sm:items-end" onSubmit={(event) => void signIn(event)}>
              <label className="field">Username
                <Input name="username" autoComplete="username" required />
              </label>
              <label className="field">Password
                <Input name="password" type="password" autoComplete="current-password" required />
              </label>
              <div className="sm:col-span-2"><Button variant="primary" disabled={busy}><KeyRound className="h-4 w-4" />Sign in</Button></div>
            </form>
          )}
          {account && (
            <>
              {projects.length ? (
                <ul className="grid gap-2 sm:grid-cols-2" aria-label="Available projects">
                  {projects.map((project) => (
                    <li key={project.id}>
                      <button type="button" onClick={() => openProject(project)}
                        className="w-full rounded-md border border-slate-200 bg-white p-3 text-left hover:border-[#144d63] hover:bg-slate-50">
                        <span className="block font-semibold text-slate-900">{project.name}</span>
                        <span className="mt-1 flex flex-wrap gap-1">{(project.roles ?? []).map((role) => <Badge key={role} variant="outline">{role.replaceAll("_", " ")}</Badge>)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : <Alert variant="info">No project memberships yet. Create a project below or ask a project owner to add your account.</Alert>}
              <form className="grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end" onSubmit={(event) => void createProject(event)}>
                <label className="field">New project name
                  <Input name="name" maxLength={160} placeholder="e.g. NH-44 DPR review" required />
                </label>
                <Button type="submit" variant="outline" disabled={busy}><FolderPlus className="h-4 w-4" />Create project</Button>
              </form>
              <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => void signOut()}><LogOut className="h-3.5 w-3.5" />Sign out</Button>
            </>
          )}
          {failure && <Alert variant="error" role="alert">{failure}</Alert>}
          {success && <Alert variant="success" role="status">{success}</Alert>}
        </CardContent>
      </Card>

      <Card className="lg:col-span-4">
        <CardHeader><div className="flex items-center justify-between gap-2"><CardTitle>Local-first security</CardTitle><Badge variant="success"><ShieldCheck className="h-3 w-3" />Loopback</Badge></div></CardHeader>
        <CardContent className="space-y-2.5 text-xs leading-relaxed text-slate-600">
          <p>Browser sessions use an HttpOnly, SameSite cookie with a 12-hour expiry. Passwords are stored as salted scrypt hashes; sign-in attempts are throttled.</p>
          <p>Project roles are shown before opening a workspace. Reviewer decisions and curator actions remain enforced by the API.</p>
          <p>Source PDFs, extraction, evidence IDs and sealed manifests stay in the existing local project store.</p>
        </CardContent>
      </Card>
    </div>
  );
}
