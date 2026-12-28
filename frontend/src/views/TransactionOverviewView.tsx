/**
 * Screen 2 — Transaction Overview View.
 *
 * Renders strictly backend-produced TransactionEvidenceGraph, ReconciliationReport,
 * and ReviewQueueResponse data:
 * - Structural KPI strip (zero fabricated payable/balance calculations)
 * - Explicit non-verdict notice from reconciliationReport.summary
 * - Transaction cards with Evidence Availability Matrix (Confirmed Linked vs.
 *   Supplied — Unlinked vs. Not Supplied)
 * - Confirmed link origin breakdown (Automatic Explicit Reference vs. Human Confirmed)
 * - Unmatched documents panel kept strictly separate from confirmed transaction groups,
 *   showing unconfirmed candidate counts without granting membership
 */

import { EpistemicBadge } from "../components/EpistemicBadge";
import { ProvenanceChip } from "../components/ProvenanceChip";
import { useLedger } from "../state/ledgerStore";
import type { DocumentNode } from "../types/contracts";

function humanizeIdentifier(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export interface TransactionOverviewViewProps {
  onBackToUpload: () => void;
}

export function TransactionOverviewView({ onBackToUpload }: TransactionOverviewViewProps) {
  const { evidenceGraph, reconciliationReport, reviewQueue, inspectProvenance } = useLedger();

  if (!evidenceGraph || !reconciliationReport || !reviewQueue) {
    return (
      <section className="rounded-xl border border-stone-200 bg-white p-8 text-center shadow-xs">
        <h2 className="text-base font-semibold text-slate-900">No Evidence Loaded Yet</h2>
        <p className="mt-1 text-xs text-slate-600">
          Upload PDFs or run the Synthetic Case 2 demo fixture through the live backend first.
        </p>
        <button
          type="button"
          onClick={onBackToUpload}
          className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
        >
          Go to Upload &amp; Pipeline
        </button>
      </section>
    );
  }

  const docById = new Map<string, DocumentNode>(
    evidenceGraph.document_nodes.map((d) => [d.document_id, d]),
  );
  const caseByTxnId = new Map(
    reconciliationReport.transaction_cases.map((c) => [c.transaction_id, c]),
  );

  const totalDiscrepancies =
    reconciliationReport.summary.transaction_discrepancy_count +
    reconciliationReport.summary.unresolved_evidence_discrepancy_count;

  const kpis = [
    { label: "Confirmed Transactions", value: evidenceGraph.summary.transaction_count },
    { label: "Confirmed Documents", value: evidenceGraph.summary.matched_document_count },
    { label: "Unmatched Documents", value: evidenceGraph.summary.unmatched_document_count },
    { label: "Pending Review Candidates", value: reviewQueue.summary.pending_candidate_count },
    { label: "Discrepancies Identified", value: totalDiscrepancies },
    {
      label: "Missing Requirements (Not Supplied)",
      value: evidenceGraph.summary.missing_evidence_requirement_count,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Non-Verdict Evidence Boundary Notice */}
      <div
        role="note"
        className="rounded-lg border border-stone-200 bg-white px-4 py-3 text-xs text-slate-700 shadow-xs"
      >
        <strong className="font-semibold text-slate-900">Evidence-Only Scope: </strong>
        {reconciliationReport.summary.reconciliation_verdict_withheld_reason}
      </div>

      {/* Structural KPI Strip (Zero Payable/Balance Math) */}
      <section aria-label="Transaction overview summary metrics">
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {kpis.map((kpi) => (
            <div
              key={kpi.label}
              className="rounded-xl border border-stone-200 bg-white px-4 py-3 shadow-xs"
            >
              <dt className="text-[11px] font-medium text-slate-500">{kpi.label}</dt>
              <dd className="mt-1 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">
                {kpi.value}
              </dd>
            </div>
          ))}
        </dl>
      </section>

      {/* Confirmed Transaction Groups */}
      <section aria-label="Confirmed transaction groups" className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Confirmed Transaction Groups ({evidenceGraph.transaction_nodes.length})
            </h2>
            <p className="text-xs text-slate-500">
              Contains only documents linked via exact explicit references or explicit human review
              confirmation. Unmatched documents are never included here.
            </p>
          </div>
        </div>

        {evidenceGraph.transaction_nodes.length === 0 ? (
          <div className="rounded-xl border border-stone-200 bg-white p-6 text-xs text-slate-600">
            No confirmed multi-document transaction groups were formed from explicit references.
            Inspect unmatched documents below to review candidate links.
          </div>
        ) : (
          evidenceGraph.transaction_nodes.map((txn) => {
            const txnCase = caseByTxnId.get(txn.transaction_id);
            const autoLinks = reviewQueue.automatic_confirmed_links.filter(
              (l) => l.transaction_id === txn.transaction_id,
            );
            const humanLinks = reviewQueue.human_confirmed_links.filter(
              (l) => l.transaction_id === txn.transaction_id,
            );
            const unlinkedItems = evidenceGraph.available_unlinked_evidence.filter(
              (u) => u.transaction_id === txn.transaction_id,
            );
            const missingReqs = evidenceGraph.missing_evidence_requirements.filter(
              (m) => m.transaction_id === txn.transaction_id,
            );
            const invoiceAssessment = txnCase?.commercial_comparison.invoice_assessment ?? null;

            return (
              <article
                key={txn.node_id}
                aria-label={`Transaction ${txn.transaction_id}`}
                className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs"
              >
                {/* Transaction Card Header */}
                <div className="border-b border-stone-200 bg-stone-50/80 px-5 py-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-mono text-sm font-semibold text-slate-900">
                          {txn.transaction_id}
                        </h3>
                        <EpistemicBadge
                          label={
                            txn.is_complete_evidence_chain
                              ? "Complete Evidence Chain"
                              : "Incomplete Evidence Chain"
                          }
                          tone={txn.is_complete_evidence_chain ? "confirmed" : "unlinked"}
                        />
                        {invoiceAssessment && (
                          <EpistemicBadge state={invoiceAssessment.tax_validity_status} />
                        )}
                      </div>

                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
                        <span className="font-medium text-slate-500">Anchor References:</span>
                        {txn.anchor_references.length > 0 ? (
                          txn.anchor_references.map((ref) => (
                            <span
                              key={ref}
                              className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] font-medium text-slate-800 ring-1 ring-stone-200"
                            >
                              {ref}
                            </span>
                          ))
                        ) : (
                          <span>None (human-confirmed group)</span>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {txn.provenance.map((prov, idx) => (
                        <ProvenanceChip
                          key={`${prov.document_id}-${prov.field_path}-${idx}`}
                          provenance={prov}
                          compact
                        />
                      ))}
                    </div>
                  </div>

                  {/* Confirmed Member Documents */}
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                      Confirmed Members ({txn.confirmed_document_ids.length}):
                    </span>
                    {txn.confirmed_document_ids.map((docId) => {
                      const dNode = docById.get(docId);
                      return (
                        <button
                          key={docId}
                          type="button"
                          onClick={() =>
                            inspectProvenance({
                              documentId: docId,
                              provenance: dNode?.provenance ?? null,
                              title: dNode?.document_type_label ?? docId,
                            })
                          }
                          className="inline-flex items-center gap-1.5 rounded-md border border-emerald-200 bg-emerald-50/70 px-2.5 py-1 text-xs font-medium text-emerald-950 hover:bg-emerald-100 focus-visible:outline-2 focus-visible:outline-emerald-800"
                        >
                          <span className="font-mono text-[11px]">
                            {dNode?.original_document_id ?? docId}
                          </span>
                          <span>
                            {dNode ? humanizeIdentifier(dNode.document_type) : docId}
                          </span>
                          {dNode && (
                            <span className="font-mono text-[10px] text-emerald-700">
                              p.{dNode.page_numbers.join(",")}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Card Body */}
                <div className="space-y-6 p-5">
                  {/* Evidence Availability Matrix */}
                  <div>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                        Evidence Availability Matrix
                      </h4>
                      <span className="text-[11px] text-slate-500">
                        Distinguishes Confirmed Linked vs. Supplied — Unlinked vs. Not Supplied
                      </span>
                    </div>

                    <div className="mt-2.5 overflow-x-auto rounded-lg border border-stone-200">
                      <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
                        <thead className="bg-stone-50 text-[11px] font-semibold text-slate-600 uppercase">
                          <tr>
                            <th scope="col" className="px-3 py-2">
                              Evidence Category
                            </th>
                            <th scope="col" className="px-3 py-2">
                              Availability Status
                            </th>
                            <th scope="col" className="px-3 py-2">
                              Details
                            </th>
                            <th scope="col" className="px-3 py-2">
                              Provenance
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-stone-100 bg-white">
                          {txn.evidence_availability.map((item) => (
                            <tr key={item.category}>
                              <td className="px-3 py-2.5 font-medium whitespace-nowrap text-slate-900">
                                {humanizeIdentifier(item.category)}
                              </td>
                              <td className="px-3 py-2.5 whitespace-nowrap">
                                <EpistemicBadge state={item.status} />
                              </td>
                              <td className="px-3 py-2.5 text-slate-700">{item.reason}</td>
                              <td className="px-3 py-2.5">
                                <div className="flex flex-wrap gap-1">
                                  {item.provenance.length > 0 ? (
                                    item.provenance.map((prov, idx) => (
                                      <ProvenanceChip
                                        key={`${prov.document_id}-${prov.field_path}-${idx}`}
                                        provenance={prov}
                                        compact
                                      />
                                    ))
                                  ) : (
                                    <span className="text-slate-400">—</span>
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Confirmed Links Breakdown: Automatic Explicit Reference vs. Human Confirmed */}
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                    <div className="rounded-lg border border-stone-200 bg-stone-50/50 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                          Automatic Explicit-Reference Links ({autoLinks.length})
                        </h4>
                        <EpistemicBadge state="automatic_explicit_reference" />
                      </div>
                      {autoLinks.length === 0 ? (
                        <p className="mt-2 text-xs text-slate-500">
                          No automatic explicit-reference links in this group.
                        </p>
                      ) : (
                        <ul className="mt-3 space-y-2.5">
                          {autoLinks.map((link) => (
                            <li
                              key={link.link_id}
                              className="rounded-md border border-stone-200 bg-white p-3 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-mono font-semibold text-slate-900">
                                  {link.source_original_document_id} &harr;{" "}
                                  {link.target_original_document_id}
                                </span>
                                {link.matched_value && (
                                  <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] text-emerald-800">
                                    {link.matched_value}
                                  </span>
                                )}
                              </div>
                              <p className="mt-1 text-slate-600">{link.rationale}</p>
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {link.provenance.map((prov, idx) => (
                                  <ProvenanceChip
                                    key={`${link.link_id}-p-${idx}`}
                                    provenance={prov}
                                    compact
                                  />
                                ))}
                              </div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="rounded-lg border border-stone-200 bg-stone-50/50 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                          Human-Confirmed Links ({humanLinks.length})
                        </h4>
                        <EpistemicBadge state="human_confirmed" />
                      </div>
                      {humanLinks.length === 0 ? (
                        <p className="mt-2 text-xs text-slate-500">
                          No human-confirmed links recorded for this transaction yet.
                        </p>
                      ) : (
                        <ul className="mt-3 space-y-2.5">
                          {humanLinks.map((link) => (
                            <li
                              key={link.link_id}
                              className="rounded-md border border-teal-200 bg-white p-3 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-mono font-semibold text-slate-900">
                                  {link.source_original_document_id} &harr;{" "}
                                  {link.target_original_document_id}
                                </span>
                                {link.review_decision_id && (
                                  <span className="rounded bg-teal-50 px-1.5 py-0.5 font-mono text-[11px] text-teal-800">
                                    {link.review_decision_id}
                                  </span>
                                )}
                              </div>
                              <p className="mt-1 text-slate-600">{link.rationale}</p>
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {link.provenance.map((prov, idx) => (
                                  <ProvenanceChip
                                    key={`${link.link_id}-hp-${idx}`}
                                    provenance={prov}
                                    compact
                                  />
                                ))}
                              </div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>

                  {/* Separate Callouts: Available-but-Unlinked vs. Truly Missing Requirements */}
                  {(unlinkedItems.length > 0 || missingReqs.length > 0) && (
                    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                      <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-4">
                        <h4 className="text-xs font-semibold tracking-wide text-amber-950 uppercase">
                          Supplied — Unlinked Evidence ({unlinkedItems.length})
                        </h4>
                        {unlinkedItems.length === 0 ? (
                          <p className="mt-1.5 text-xs text-amber-900/80">None.</p>
                        ) : (
                          <ul className="mt-2 space-y-2">
                            {unlinkedItems.map((item) => (
                              <li key={item.item_id} className="text-xs text-amber-950">
                                <p className="font-semibold">{humanizeIdentifier(item.category)}</p>
                                <p className="mt-0.5 text-amber-900">{item.description}</p>
                                <div className="mt-1.5 flex flex-wrap gap-1">
                                  {item.provenance.map((prov, idx) => (
                                    <ProvenanceChip
                                      key={`${item.item_id}-p-${idx}`}
                                      provenance={prov}
                                      compact
                                    />
                                  ))}
                                </div>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      <div className="rounded-lg border border-rose-200 bg-rose-50/60 p-4">
                        <h4 className="text-xs font-semibold tracking-wide text-rose-950 uppercase">
                          Truly Missing Requirements — Not Supplied ({missingReqs.length})
                        </h4>
                        {missingReqs.length === 0 ? (
                          <p className="mt-1.5 text-xs text-rose-900/80">None.</p>
                        ) : (
                          <ul className="mt-2 space-y-2">
                            {missingReqs.map((req) => (
                              <li key={req.requirement_id} className="text-xs text-rose-950">
                                <p className="font-semibold">{humanizeIdentifier(req.category)}</p>
                                <p className="mt-0.5 text-rose-900">{req.description}</p>
                                <div className="mt-1.5 flex flex-wrap gap-1">
                                  {req.provenance.map((prov, idx) => (
                                    <ProvenanceChip
                                      key={`${req.requirement_id}-p-${idx}`}
                                      provenance={prov}
                                      compact
                                    />
                                  ))}
                                </div>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </article>
            );
          })
        )}
      </section>

      {/* Unmatched Documents Panel (Strictly Separate from Confirmed Transactions) */}
      <section aria-label="Unmatched documents" className="space-y-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            Unmatched Documents ({reviewQueue.unmatched_documents.length})
          </h2>
          <p className="text-xs text-slate-500">
            Kept strictly outside confirmed transaction groups. Matching party names, dates, or
            amounts alone never auto-link documents.
          </p>
        </div>

        {reviewQueue.unmatched_documents.length === 0 ? (
          <div className="rounded-xl border border-stone-200 bg-white p-5 text-xs text-slate-600">
            All documents in this session belong to confirmed transaction groups.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {reviewQueue.unmatched_documents.map((doc) => (
              <article
                key={doc.document_id}
                aria-label={`Unmatched document ${doc.document_id}`}
                className="flex flex-col justify-between rounded-xl border border-amber-200 bg-white p-4 shadow-xs"
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <EpistemicBadge state="unmatched" />
                    <span className="font-mono text-[11px] text-slate-500">
                      {doc.bundle_id} · {doc.original_document_id} · p.{doc.page_numbers.join(",")}
                    </span>
                  </div>
                  <h3 className="mt-2 text-sm font-semibold text-slate-900">
                    {doc.document_type_label ?? humanizeIdentifier(doc.document_type)}
                  </h3>
                  <p className="mt-0.5 truncate font-mono text-[11px] text-slate-500">
                    {doc.source_filename}
                  </p>
                  <p className="mt-2 text-xs leading-relaxed text-slate-700">
                    {doc.unmatched_reason}
                  </p>

                  {doc.explicit_references.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1">
                      {doc.explicit_references.map((ref) => (
                        <span
                          key={ref}
                          className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                        >
                          {ref}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="mt-4 space-y-2 border-t border-stone-100 pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <EpistemicBadge
                      state="candidate_unconfirmed"
                      label={`${doc.pending_candidate_ids.length} Unconfirmed Candidate${
                        doc.pending_candidate_ids.length === 1 ? "" : "s"
                      }`}
                    />
                    {doc.rejected_candidate_ids.length > 0 && (
                      <span className="text-[11px] text-slate-500 tabular-nums">
                        {doc.rejected_candidate_ids.length} rejected
                      </span>
                    )}
                  </div>
                  <ProvenanceChip provenance={doc.provenance} label="Inspect Source & Provenance" />
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
