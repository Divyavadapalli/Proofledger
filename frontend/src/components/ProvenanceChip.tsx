/**
 * Universal clickable ProvenanceChip component.
 *
 * Displays document identity, 1-indexed page number(s), and optional field hint,
 * and opens the slide-over ProvenanceDrawer when clicked.
 */

import { useLedger } from "../state/ledgerStore";
import type { ProvenanceRef } from "../types/contracts";

export interface ProvenanceChipProps {
  provenance: ProvenanceRef;
  label?: string;
  compact?: boolean;
}

function formatPages(pages: number[]): string {
  if (pages.length === 0) return "p.?";
  if (pages.length === 1) return `p.${pages[0]}`;
  return `pp.${pages.join(",")}`;
}

export function ProvenanceChip({ provenance, label, compact = false }: ProvenanceChipProps) {
  const { inspectProvenance } = useLedger();

  const pagesText = formatPages(provenance.source_pages);
  const displayLabel =
    label ??
    (compact
      ? `${provenance.original_document_id} · ${pagesText}`
      : `${provenance.source_filename} · ${provenance.original_document_id} · ${pagesText}`);

  const fieldHint =
    !compact && provenance.field_path && provenance.field_path !== "document"
      ? provenance.field_path
      : null;

  return (
    <button
      type="button"
      onClick={() =>
        inspectProvenance({
          documentId: provenance.document_id,
          provenance,
          title: label ?? provenance.field_path,
        })
      }
      title={`Inspect provenance: ${provenance.document_id} (${provenance.source_filename}, ${pagesText}, ${provenance.field_path})`}
      aria-label={`Inspect source provenance for ${provenance.document_id}, ${pagesText}, ${provenance.field_path}`}
      className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-stone-200 bg-stone-50 px-2 py-0.5 text-left text-[11px] font-medium text-slate-700 transition-colors hover:border-slate-400 hover:bg-white hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-slate-900"
    >
      <span
        aria-hidden="true"
        className="inline-block h-1.5 w-1.5 shrink-0 rounded-xs bg-slate-500"
      />
      <span className="truncate font-mono">{displayLabel}</span>
      {fieldHint && (
        <span className="hidden truncate text-slate-500 sm:inline">· {fieldHint}</span>
      )}
    </button>
  );
}
