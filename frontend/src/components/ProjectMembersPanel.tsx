import React, { FormEvent, useState } from "react";
import { UserMinus, UserPlus } from "lucide-react";
import { type ApiClient, useRemote } from "../lib/api";
import { MEMBER_ROLES, type Account, type MemberRole, type Project, type ProjectRole } from "../types/api";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input, Select } from "./ui/input";

type ProjectMember = { id: string; username: string; roles: ProjectRole[] };

export function ProjectMembersPanel({ api, project, account }: {
  api: ApiClient;
  project: Project;
  account: Account;
}) {
  const [refresh, setRefresh] = useState(0);
  const [role, setRole] = useState<MemberRole>("reviewer");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const members = useRemote<ProjectMember[]>(api, `/projects/${project.id}/members`, refresh);

  async function grant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const password = String(values.get("password") ?? "");
    setBusy(true);
    setMessage(null);
    try {
      await api(`/projects/${project.id}/members`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: values.get("username"), password: password || null, role,
          reason: values.get("reason") }),
      });
      form.reset();
      setRefresh((v) => v + 1);
      setMessage({ kind: "success", text: `Granted ${role.replaceAll("_", " ")} access.` });
    } catch (error) {
      setMessage({ kind: "error", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function revoke(member: ProjectMember, memberRole: ProjectRole) {
    const reason = window.prompt(`Reason for removing ${memberRole.replaceAll("_", " ")} from ${member.username}:`);
    if (!reason?.trim()) return;
    setBusy(true);
    setMessage(null);
    try {
      await api(`/projects/${project.id}/members/${member.id}/roles/${memberRole}`, {
        method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason }),
      });
      setRefresh((v) => v + 1);
      setMessage({ kind: "success", text: `Removed ${memberRole.replaceAll("_", " ")} from ${member.username}.` });
    } catch (error) {
      setMessage({ kind: "error", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Project access & roles</CardTitle>
        <CardDescription>Signed in as {account.username}. Grant named analyst, reviewer, regulatory curator or owner access. Grants and removals require a reason and are audited.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => void grant(event)}>
          <label className="field">Username
            <Input name="username" minLength={3} maxLength={80} pattern="[A-Za-z0-9_.@+-]+" placeholder="e.g. review.officer" required />
          </label>
          <label className="field">Initial password (new accounts only)
            <Input name="password" type="password" minLength={12} maxLength={1024} autoComplete="new-password" placeholder="Leave blank for an existing account" />
          </label>
          <label className="field">Project role
            <Select value={role} onChange={(event) => setRole(event.target.value as MemberRole)}>
              {MEMBER_ROLES.map((item) => <option key={item} value={item}>{item.replaceAll("_", " ")}</option>)}
            </Select>
          </label>
          <label className="field">Reason for grant
            <Input name="reason" maxLength={2000} required placeholder="Operational justification" />
          </label>
          <div className="sm:col-span-2"><Button type="submit" variant="primary" disabled={busy}><UserPlus className="h-3.5 w-3.5" />Grant role</Button></div>
        </form>

        {members.error && <Alert variant="error" role="alert">{members.error}</Alert>}
        {members.data && <div className="space-y-2 border-t border-slate-100 pt-3">
          <h3 className="text-sm font-semibold">Current project members</h3>
          {members.data.map((member) => <div key={member.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white px-3 py-2">
            <span className="font-medium text-slate-900">{member.username}{member.id === account.id ? " (you)" : ""}</span>
            <div className="flex flex-wrap gap-1">
              {member.roles.map((memberRole) => <span key={memberRole} className="inline-flex items-center gap-1">
                <Badge variant="outline">{memberRole.replaceAll("_", " ")}</Badge>
                <Button type="button" size="sm" variant="ghost" disabled={busy} title={`Remove ${memberRole} role`} onClick={() => void revoke(member, memberRole)}>
                  <UserMinus className="h-3 w-3" />Remove
                </Button>
              </span>)}
            </div>
          </div>)}
        </div>}
        {message && <Alert variant={message.kind === "success" ? "success" : "error"} role="status">{message.text}</Alert>}
      </CardContent>
    </Card>
  );
}
