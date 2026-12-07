import React, { useEffect, useRef, useState } from "react";
import { Columns2, RotateCw, X } from "lucide-react";
import { getDocument, GlobalWorkerOptions, version } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { formatTitle, shortHash } from "./lib/utils";
import type { AnchorDetail } from "./types/api";
import { Badge } from "./components/ui/badge";
import { Button } from "./components/ui/button";

GlobalWorkerOptions.workerSrc = workerUrl;
const assets = `/pdfjs/${version}/`;

export type Anchor = AnchorDetail;

export function PdfEvidence({
  anchor,
  slotLabel,
  ariaLabel = "Original PDF",
  onClose,
  onSwap,
}: {
  anchor: Anchor;
  slotLabel?: string;
  ariaLabel?: string;
  onClose?: () => void;
  onSwap?: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState(1);
  const [status, setStatus] = useState("Loading original PDF");
  const [size, setSize] = useState<{ width: number; height: number }>();
  const file = useRef<ReturnType<typeof getDocument> | null>(null);

  useEffect(() => {
    const task = getDocument({
      url: anchor.content_url,
      withCredentials: true,
      disableAutoFetch: true,
      disableStream: true,
      isEvalSupported: false,
      cMapUrl: assets + "cmaps/",
      cMapPacked: true,
      iccUrl: assets + "iccs/",
      standardFontDataUrl: assets + "standard_fonts/",
      wasmUrl: assets + "wasm/",
    });
    file.current = task;
    return () => {
      file.current = null;
      void task.destroy();
    };
  }, [anchor.content_url]);

  useEffect(() => {
    let active = true;
    let render: { cancel(): void; promise: Promise<void> } | undefined;
    const source = file.current;
    setStatus("Loading original PDF");

    async function display() {
      const pdf = await source!.promise;
      const page = await pdf.getPage(anchor.page_index + 1);
      if (!active || !canvas.current) return;
      const original = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({
        scale: Math.min(1.5, 900 / original.width, 1700 / original.height) * zoom,
      });
      const dpi = Math.min(window.devicePixelRatio || 1, 2);
      canvas.current.width = Math.ceil(viewport.width * dpi);
      canvas.current.height = Math.ceil(viewport.height * dpi);
      setSize({ width: viewport.width, height: viewport.height });
      render = page.render({
        canvas: canvas.current,
        viewport,
        transform: [dpi, 0, 0, dpi, 0, 0],
      });
      await render.promise;
      if (active) setStatus("");
    }

    display().catch(() => {
      if (active) setStatus("Unable to display the original PDF");
    });
    return () => {
      active = false;
      render?.cancel();
    };
  }, [anchor.content_url, anchor.page_index, zoom]);

  const [left, top, right, bottom] = anchor.region ?? [0, 0, 0, 0];

  return (
    <section className="panel space-y-2.5" aria-label={ariaLabel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {slotLabel && <Badge variant="default">{slotLabel}</Badge>}
            <h2 className="break-words font-semibold text-slate-900">
              {anchor.filename} · Page {anchor.printed_label}
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
            <Badge variant="outline" className="capitalize">
              {formatTitle(anchor.kind)}
            </Badge>
            {anchor.method && (
              <Badge variant="secondary" className="capitalize">
                {formatTitle(anchor.method)}
              </Badge>
            )}
            {anchor.rotation !== undefined && anchor.rotation !== 0 && (
              <Badge variant="secondary" className="gap-1">
                <RotateCw className="h-3 w-3" />
                {anchor.rotation}°
              </Badge>
            )}
            {anchor.source_sha256 && (
              <span className="font-mono text-[11px] text-slate-500">
                SHA {shortHash(anchor.source_sha256, 10)}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
            Zoom{" "}
            <select
              className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs"
              value={zoom}
              onChange={(event) => setZoom(Number(event.target.value))}
            >
              <option value={0.75}>75%</option>
              <option value={1}>100%</option>
              <option value={1.5}>150%</option>
              <option value={2}>200%</option>
            </select>
          </label>
          {onSwap && (
            <Button type="button" size="sm" variant="outline" onClick={onSwap} title="Swap panes">
              <Columns2 className="h-3.5 w-3.5" />
            </Button>
          )}
          {onClose && (
            <Button type="button" size="sm" variant="ghost" onClick={onClose} title="Close pane">
              <X className="h-3.5 w-3.5" />
            </Button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="text-sm text-slate-600">
          {status || (anchor.region ? "Source region highlighted" : "Page-only evidence")}
        </p>
        {anchor.issue && (
          <Badge variant="warning" className="capitalize">
            {formatTitle(anchor.issue)}
          </Badge>
        )}
      </div>

      {anchor.raw_text && (
        <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800">
          <span className="font-semibold text-slate-600">Source text: </span>
          <span className="break-words">{anchor.raw_text}</span>
        </div>
      )}

      <div className="max-h-[75vh] overflow-auto rounded-md border border-slate-200 bg-slate-100 p-2">
        <div className="relative mx-auto" style={size} hidden={Boolean(status)}>
          <canvas ref={canvas} style={size} aria-label={`Source page ${anchor.printed_label}`} />
          {anchor.region && (
            <div
              aria-label="Evidence highlight"
              className="pointer-events-none absolute border-2 border-amber-600 bg-amber-300/30"
              style={{
                left: `${left * 100}%`,
                top: `${top * 100}%`,
                width: `${(right - left) * 100}%`,
                height: `${(bottom - top) * 100}%`,
              }}
            />
          )}
        </div>
      </div>
    </section>
  );
}

export function SplitEvidencePane({
  primary,
  secondary,
  onClearPrimary,
  onClearSecondary,
  onSwap,
}: {
  primary?: Anchor;
  secondary?: Anchor;
  onClearPrimary: () => void;
  onClearSecondary: () => void;
  onSwap: () => void;
}) {
  if (!primary && !secondary) return null;
  const split = Boolean(primary && secondary);

  return (
    <div className={split ? "grid gap-4 xl:grid-cols-2" : "grid gap-4"}>
      {primary && (
        <PdfEvidence
          anchor={primary}
          slotLabel={split ? "Source A" : undefined}
          ariaLabel="Original PDF"
          onClose={split ? onClearPrimary : undefined}
          onSwap={split ? onSwap : undefined}
        />
      )}
      {secondary && (
        <PdfEvidence
          anchor={secondary}
          slotLabel="Source B (Compare)"
          ariaLabel="Comparison PDF"
          onClose={onClearSecondary}
          onSwap={split ? onSwap : undefined}
        />
      )}
    </div>
  );
}
