import React from "react";
import type { ImpactEstimate } from "../types/api";
import { Button } from "./ui/button";

export type OpenAnchor = (id: string, slot?: "primary" | "secondary") => void;

export function LinkedEvidence({ ids, openAnchor, label = "Evidence", slot = "primary" }: {
  ids: string[];
  openAnchor: OpenAnchor;
  label?: string;
  slot?: "primary" | "secondary";
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {ids.map((id, index) => (
        <Button key={id} type="button" size="sm" variant="outline" onClick={() => openAnchor(id, slot)}>
          {label}{index ? ` ${index + 1}` : ""}
        </Button>
      ))}
    </div>
  );
}

export function LinkedImpact({ impact, details = false }: { impact: ImpactEstimate; details?: boolean }) {
  return (
    <div className="space-y-1 text-xs text-slate-700">
      <p>
        {impact.signed_exposure == null ? "Unpriced exposure" : `Estimated exposure ${impact.currency} ${impact.signed_exposure}`}
        {impact.direction && ` · ${impact.direction}`}
        {impact.overlap_group && " · Potential overlap"}
      </p>
      {details && (
        <>
          <p className="tabular">
            ({impact.candidate_quantity ?? "—"} − {impact.boq_quantity ?? "—"}) {impact.unit ?? ""} × {impact.unit_rate ?? "unpriced"}
          </p>
          {impact.rate_source && <p>{impact.rate_source}</p>}
          {impact.assumptions.map((assumption, index) => <p key={index}>{assumption}</p>)}
          {impact.approved_adjustment != null && <p>Approved adjustment {impact.currency} {impact.approved_adjustment}</p>}
        </>
      )}
    </div>
  );
}
