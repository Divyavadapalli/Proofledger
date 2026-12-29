/**
 * Slide-over Source Document & Provenance Inspector Drawer.
 *
 * Displays:
 * - Selected ProvenanceRef details (bundle ID, unique & original doc ID, filename, pages, field path, verbatim source text)
 * - Full source document metadata, explicit references, disclaimers, and uncertainties from backend state
 * - Complete field-level provenance table
 * - Live in-browser PDF page preview (#page=N) when the binary PDF was uploaded in this session,
 *   or an honest notice when inspecting a synthetic JSON fixture without a binary PDF.
 */

import { useEffect, useState } from "react";

import { useLedger } from "../state/ledgerStore";
import { EpistemicBadge } from "./EpistemicBadge";

function humanizeDocType(docType: string): string {
  return docType
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function PersistentPdfPreview({
  filename,
  page,
}: {
  filename: string;
  page: number;
}) {
  const { getPersistentPdfUrlForFilename } = useLedger();
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void getPersistentPdfUrlForFilename(filename)
      .then((signedUrl) => {
        if (active) setUrl(signedUrl);
      })
      .catch((caught: unknown) => {
        if (active) {
          setError(caught instanceof Error ? caught.message : "Private PDF preview is unavailable.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [filename, getPersistentPdfUrlForFilename]);

  if (loading) {
    return <div role="status" className="rounded-lg border border-stone-200 bg-stone-50 p-4 text-xs text-slate-600">Requesting a short-lived, organisation-authorised PDF preview...</div>;
  }
  if (error) {
    return <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">{error}</div>;
  }
  if (!url) {
    return <div className="rounded-lg border border-dashed border-stone-300 bg-stone-50 p-4 text-xs text-slate-600">No stored private PDF is associated with <span className="font-mono">{filename}</span>.</div>;
  }
  return (
    <div className="overflow-hidden rounded-lg border border-stone-200 bg-stone-100">
      <iframe title={`PDF preview for ${filename} page ${page}`} src={`${url}#page=${page}`} className="h-72 w-full bg-white" />
    </div>
  );
}

export function ProvenanceDrawer() {
  const {
    inspectedProvenance,
    inspectProvenance,
    evidenceGraph,
    updatedMatchingResponse,
    baseMatchingResponse,
    dataSourceMode,
    getPdfObjectUrlForFilename,
  } = useLedger();

  useEffect(() => {
    if (!inspectedProvenance) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        inspectProvenance(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [inspectedProvenance, inspectProvenance]);

  if (!inspectedProvenance) {
    return null;
  }

  const { documentId, provenance, title } = inspectedProvenance;
  const activeMatching = updatedMatchingResponse ?? baseMatchingResponse;

  const docNode = evidenceGraph?.document_nodes.find((d) => d.document_id === documentId) ?? null;
  const normDoc =
    activeMatching?.normalized_documents.find((d) => d.document_id === documentId) ?? null;

  const filename =
    provenance?.source_filename ?? docNode?.source_filename ?? normDoc?.source_filename ?? "Unknown";
  const bundleId = provenance?.bundle_id ?? docNode?.bundle_id ?? normDoc?.bundle_id ?? "—";
  const originalDocId =
    provenance?.original_document_id ??
    docNode?.original_document_id ??
    normDoc?.original_document_id ??
    "—";
  const sourcePages =
    provenance && provenance.source_pages.length > 0
      ? provenance.source_pages
      : docNode?.page_numbers ?? normDoc?.page_numbers ?? [];
  const primaryPage = sourcePages[0] ?? 1;

  const pdfObjectUrl = getPdfObjectUrlForFilename(filename);
  const fieldProvenanceList = docNode?.field_provenance ?? normDoc?.field_provenance ?? [];
  const disclaimers = normDoc?.document_disclaimers ?? [];
  const uncertainties = normDoc?.uncertainties ?? [];

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          inspectProvenance(null);
        }
      }}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Source document and provenance inspector for ${documentId}`}
        className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl ring-1 ring-stone-200"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-stone-200 bg-stone-50 px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
                Source &amp; Provenance Inspector
              </span>
              {docNode && (
                <EpistemicBadge
                  state={docNode.match_status === "matched" ? "matched" : "unmatched"}
                />
              )}
              {dataSourceMode === "demo_fixture" && <EpistemicBadge state="demo_fixture" />}
            </div>
            <h2 className="mt-1 truncate text-base font-semibold text-slate-900">
              {docNode?.document_type_label ??
                (docNode ? humanizeDocType(docNode.document_type) : documentId)}
            </h2>
            <p className="mt-0.5 font-mono text-xs text-slate-600">
              {documentId} · {filename} ·{" "}
              {sourcePages.length > 0 ? `Page ${sourcePages.join(", ")}` : "Page unknown"}
            </p>
          </div>
          <button
            type="button"
            onClick={() => inspectProvenance(null)}
            aria-label="Close provenance inspector"
            className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-stone-100 focus-visible:outline-2 focus-visible:outline-slate-900"
          >
            Close
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {/* Selected Provenance Ref Highlight */}
          {provenance && (
            <section
              aria-label="Selected field provenance"
              className="rounded-lg border border-slate-200 bg-slate-50 p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                  Selected Evidence Provenance
                </h3>
                <span className="text-xs font-medium text-slate-600 tabular-nums">
                  {filename} · {sourcePages.length > 0 ? `Page ${sourcePages.join(", ")}` : "Page —"}
                </span>
              </div>
              {provenance.source_text && (
                <div className="mt-3 rounded-md border border-stone-200 bg-white p-3">
                  <p className="text-[11px] font-medium text-slate-500">Verbatim Source Excerpt</p>
                  <blockquote className="mt-1 text-xs leading-relaxed text-slate-800">
                    &ldquo;{provenance.source_text}&rdquo;
                  </blockquote>
                </div>
              )}
              <details className="mt-3 rounded-md border border-stone-200/80 bg-white/70 px-3 py-2 text-xs">
                <summary className="cursor-pointer font-medium text-slate-600 hover:text-slate-900">
                  Technical &amp; audit details
                </summary>
                <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-2 border-t border-stone-100 pt-2.5 text-xs sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Bundle ID</dt>
                    <dd className="font-mono font-medium text-slate-900">{bundleId}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Unique Doc ID</dt>
                    <dd className="font-mono font-medium text-slate-900">{documentId}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Original Doc ID</dt>
                    <dd className="font-mono font-medium text-slate-900">{originalDocId}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Source Page(s)</dt>
                    <dd className="font-mono font-medium text-slate-900 tabular-nums">
                      {sourcePages.join(", ") || "—"}
                    </dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-slate-500">Field Path</dt>
                    <dd className="font-mono font-medium break-all text-slate-900">
                      {provenance.field_path}
                    </dd>
                  </div>
                  {title && (
                    <div className="col-span-2 sm:col-span-3">
                      <dt className="text-slate-500">Label</dt>
                      <dd className="font-mono text-slate-700">{title}</dd>
                    </div>
                  )}
                </dl>
              </details>
            </section>
          )}

          {/* PDF Page Preview (available for Live Uploads in current browser session) */}
          <section aria-label="Source PDF page preview" className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                Source PDF Preview (Page {primaryPage})
              </h3>
              {pdfObjectUrl && (
                <a
                  href={`${pdfObjectUrl}#page=${primaryPage}`}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs font-medium text-slate-700 underline hover:text-slate-900"
                >
                  Open PDF in new tab
                </a>
              )}
            </div>
            {pdfObjectUrl ? (
              <div className="overflow-hidden rounded-lg border border-stone-200 bg-stone-100">
                <iframe
                  title={`PDF preview for ${filename} page ${primaryPage}`}
                  src={`${pdfObjectUrl}#page=${primaryPage}`}
                  className="h-72 w-full bg-white"
                />
              </div>
            ) : dataSourceMode !== "demo_fixture" ? (
              <PersistentPdfPreview filename={filename} page={primaryPage} />
            ) : (
              <div className="rounded-lg border border-dashed border-stone-300 bg-stone-50 p-4 text-xs text-slate-600">
                {dataSourceMode === "demo_fixture" ? (
                  <p>
                    <strong className="font-semibold text-slate-800">
                      Demo Fixture Active:
                    </strong>{" "}
                    No binary PDF file was uploaded in this browser session. Verbatim source
                    excerpts and field-level provenance below come directly from the captured
                    Synthetic Case 2 extraction processed by the backend.
                  </p>
                ) : (
                  <p>
                    Demo extraction has no associated source PDF. Only extracted evidence is available.
                  </p>
                )}
              </div>
            )}
          </section>

          {/* Document Identity, References & Caveats */}
          <section aria-label="Document metadata and references" className="space-y-3">
            <h3 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
              Document Details &amp; Explicit References
            </h3>
            <div className="rounded-lg border border-stone-200 bg-white p-4 text-xs">
              <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <dt className="text-slate-500">Document Type</dt>
                  <dd className="mt-0.5 font-medium text-slate-900">
                    {docNode ? humanizeDocType(docNode.document_type) : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Transaction Membership</dt>
                  <dd className="mt-0.5 font-mono font-medium text-slate-900">
                    {docNode?.transaction_id ?? "Unmatched (none)"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Buyer</dt>
                  <dd className="mt-0.5 text-slate-800">{normDoc?.buyer?.raw ?? "Not stated"}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Supplier</dt>
                  <dd className="mt-0.5 text-slate-800">
                    {normDoc?.supplier?.raw ?? "Not stated"}
                  </dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="text-slate-500">Explicit References Extracted</dt>
                  <dd className="mt-1 flex flex-wrap gap-1.5">
                    {docNode && docNode.explicit_references.length > 0 ? (
                      docNode.explicit_references.map((ref) => (
                        <span
                          key={ref}
                          className="rounded-md bg-stone-100 px-2 py-0.5 font-mono text-[11px] text-slate-800"
                        >
                          {ref}
                        </span>
                      ))
                    ) : (
                      <span className="text-slate-500">None</span>
                    )}
                  </dd>
                </div>
              </dl>

              {docNode?.unmatched_reason && (
                <div className="mt-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-amber-900">
                  <p className="font-semibold">Why Unmatched</p>
                  <p className="mt-0.5 leading-relaxed">{docNode.unmatched_reason}</p>
                </div>
              )}

              {docNode?.shares_page_with_other_documents && (
                <div className="mt-3 rounded-md border border-orange-200 bg-orange-50 p-3 text-orange-900">
                  <p className="font-semibold">Shared-Page Isolation Caveat</p>
                  <p className="mt-0.5">
                    This document shares PDF page(s) with another logical document
                    {docNode.region_hint ? ` (region hint: ${docNode.region_hint})` : ""}. Full-page
                    extraction cannot guarantee strict isolation against cross-document bleed.
                  </p>
                </div>
              )}

              {disclaimers.length > 0 && (
                <div className="mt-3 space-y-1">
                  <p className="font-semibold text-slate-700">Document Disclaimers</p>
                  <ul className="list-disc space-y-1 pl-4 text-slate-700">
                    {disclaimers.map((text, idx) => (
                      <li key={idx}>{text}</li>
                    ))}
                  </ul>
                </div>
              )}

              {uncertainties.length > 0 && (
                <div className="mt-3 space-y-1.5">
                  <p className="font-semibold text-slate-700">Preserved Uncertainties &amp; Caveats</p>
                  <ul className="space-y-1.5">
                    {uncertainties.map((unc, idx) => (
                      <li
                        key={idx}
                        className="rounded-md border border-stone-200 bg-stone-50 p-2 text-slate-700"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono text-[11px] font-semibold text-slate-800">
                            {unc.category}
                          </span>
                          <span className="font-mono text-[11px] text-slate-500">
                            p.{unc.provenance.source_pages.join(",")}
                          </span>
                        </div>
                        <p className="mt-0.5">{unc.description}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </section>

          {/* Field-Level Provenance Table */}
          <section aria-label="Field-level provenance table" className="space-y-2">
            <h3 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
              Field-Level Provenance ({fieldProvenanceList.length})
            </h3>
            {fieldProvenanceList.length > 0 ? (
              <div className="overflow-x-auto rounded-lg border border-stone-200">
                <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
                  <thead className="bg-stone-50 text-[11px] font-semibold text-slate-600 uppercase">
                    <tr>
                      <th scope="col" className="px-3 py-2">
                        Page
                      </th>
                      <th scope="col" className="px-3 py-2">
                        Field Path
                      </th>
                      <th scope="col" className="px-3 py-2">
                        Verbatim Source Text
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100 bg-white">
                    {fieldProvenanceList.map((fp, idx) => {
                      const isHighlighted =
                        provenance?.field_path === fp.field_path &&
                        provenance.source_pages.includes(fp.source_page);
                      return (
                        <tr
                          key={`${fp.field_path}-${fp.source_page}-${idx}`}
                          className={isHighlighted ? "bg-amber-50/70" : undefined}
                        >
                          <td className="px-3 py-2 font-mono whitespace-nowrap text-slate-700 tabular-nums">
                            p.{fp.source_page}
                          </td>
                          <td className="px-3 py-2 font-mono break-all text-slate-800">
                            {fp.field_path}
                          </td>
                          <td className="px-3 py-2 text-slate-700">
                            {fp.source_text ?? <span className="text-slate-400">—</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-500">
                No granular field-level provenance entries were emitted for this document.
              </p>
            )}
          </section>
        </div>
      </aside>
    </div>
  );
}
