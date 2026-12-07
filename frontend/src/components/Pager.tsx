import React from "react";
import { Button } from "./ui/button";

export function Pager({
  offset,
  count,
  pageSize,
  setOffset,
}: {
  offset: number;
  count: number;
  pageSize: number;
  setOffset: (offset: number) => void;
}) {
  if (!offset && count < pageSize) return null;
  return (
    <div className="mt-3 flex items-center gap-2">
      <Button
        type="button"
        size="sm"
        disabled={!offset}
        onClick={() => setOffset(Math.max(0, offset - pageSize))}
      >
        Previous
      </Button>
      <Button
        type="button"
        size="sm"
        disabled={count < pageSize}
        onClick={() => setOffset(offset + pageSize)}
      >
        Next
      </Button>
      <span className="text-xs text-slate-500 tabular">
        Offset {offset} · Showing {count}
      </span>
    </div>
  );
}
