import React, { useState } from "react";
import { ArrowRight, ClipboardCheck } from "lucide-react";
import { type ApiClient, useRemote } from "../lib/api";
import type { ReviewQueueResponse } from "../types/api";
import { formatTitle, formatTimestamp } from "../lib/utils";
import { Alert } from "./ui/alert";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";

const PAGE_SIZE = 25;

export function ProjectReviewQueue({ api, projectId, canReview, onOpen, refresh }: {
  api: ApiClient;
  projectId: string;
  canReview: boolean;
  onOpen: (item: { id: string; run_id: string; revision_id: string }) => void;
  refresh: number;
}) {
  const [offset, setOffset] = useState(0);
  const [localRefresh, setLocalRefresh] = useState(0);
  const queue = useRemote<ReviewQueueResponse>(api,
    `/projects/${projectId}/review-queue?limit=${PAGE_SIZE}&offset=${offset}`, refresh + localRefresh);

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <div>
          <CardTitle className="flex items-center gap-2"><ClipboardCheck className="h-4 w-4 text-[#144d63]" />Officer review queue</CardTitle>
          <CardDescription>Pending findings across all project revisions and completed analysis runs.</CardDescription>
        </div>
        <Badge variant={queue.data?.total ? "warning" : "success"}>
          {queue.data?.total ?? "…"} pending
        </Badge>
      </CardHeader>
      <CardContent className="space-y-3">
        {queue.error && <Alert variant="error" role="alert">{queue.error}</Alert>}
        {queue.data?.items.length === 0 && (
          <Alert variant="success">The project review queue is clear. New pending findings will appear here after an analysis run.</Alert>
        )}
        {queue.data?.items.map((item) => (
          <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 bg-white p-3">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={item.severity === "Critical" || item.severity === "Major" ? "danger" : "warning"}>{item.severity}</Badge>
                {item.rule_code && <Badge variant="outline">{item.rule_code}</Badge>}
                <span className="text-xs text-slate-500">{formatTimestamp(item.run_created_at)}</span>
              </div>
              <p className="break-words text-sm font-semibold text-slate-900">{item.title}</p>
              <p className="break-words text-xs text-slate-600">
                {item.revision_label} · {item.station_label || item.issue_key}
                {item.alignment ? ` · ${formatTitle(item.alignment)}` : ""}
              </p>
              {item.deficiency && <p className="line-clamp-2 text-xs text-slate-700">{item.deficiency}</p>}
            </div>
            <Button type="button" size="sm" variant={canReview ? "primary" : "outline"}
              onClick={() => onOpen({ id: item.id, run_id: item.run_id ?? "", revision_id: item.revision_id })}>
              {canReview ? "Review finding" : "Open finding"}<ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        ))}
        {queue.data && queue.data.total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-100 pt-2">
            <span className="text-xs text-slate-500">Showing {offset + 1}–{Math.min(offset + (queue.data.items.length || PAGE_SIZE), queue.data.total)} of {queue.data.total}</span>
            <div className="flex gap-2">
              <Button type="button" size="sm" variant="outline" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
              <Button type="button" size="sm" variant="outline" disabled={queue.data.next_offset === null} onClick={() => setOffset(queue.data?.next_offset ?? offset)}>Next</Button>
            </div>
          </div>
        )}
        <Button type="button" size="sm" variant="ghost" onClick={() => setLocalRefresh((value) => value + 1)}>Refresh queue</Button>
      </CardContent>
    </Card>
  );
}
