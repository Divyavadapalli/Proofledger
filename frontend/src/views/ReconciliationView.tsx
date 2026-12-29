/**
 * Screen 3 — Evidence-Based Reconciliation View.
 *
 * Strictly renders backend ReconciliationReport outputs (zero client-side financial math):
 * - Non-verdict scope notice verbatim from backend
 * - Confirmed transaction evidence (Commercial Comparison, Invoice Presence vs Tax Validity,
 *   Delivery/Lots/Handwritten, Payments, Holds vs Deductions, Reported Secondary)
 * - Request-wide Global Duplicate UTR Findings
 * - Strictly separated Unresolved / Unmatched Evidence section outside confirmed transactions
 */

import { useState } from "react";

import { EpistemicBadge } from "../components/EpistemicBadge";
import { ProvenanceChip } from "../components/ProvenanceChip";
import { useLedger } from "../state/ledgerStore";
import { formatCurrency, formatIndianNumber } from "../utils/formatCurrency";
import type {
  DeliveryEvidenceRecord,
  HoldsAndDeductionsSummary,
  PaymentEvidenceSummary,
  ReportedSecondaryEvidenceItem,
} from "../types/contracts";

function humanize(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function formatAmount(amount: string | null, currency: string | null): string {
  return formatCurrency(amount, currency);
}

function DeliveryRecordCard({ record }: { record: DeliveryEvidenceRecord }) {
  return (
    <div className="rounded-lg border border-stone-200 bg-white p-4 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono font-semibold text-slate-900">
              {record.challan_reference ?? record.document_id}
            </span>
            <EpistemicBadge state={record.match_status} />
            <span className="font-mono text-[11px] text-slate-500">
              {record.bundle_id} · p.{record.page_numbers.join(",")}
            </span>
          </div>
          <p className="mt-0.5 font-mono text-[11px] text-slate-500">{record.source_filename}</p>
        </div>
        <div className="flex flex-wrap gap-1">
          {record.provenance.slice(0, 2).map((p, idx) => (
            <ProvenanceChip key={`${record.document_id}-p-${idx}`} provenance={p} compact />
          ))}
        </div>
      </div>

      {/* Quantity Summary Row (strictly backend-reported values) */}
      <dl className="mt-3 grid grid-cols-2 gap-3 rounded-md bg-stone-50 p-3 sm:grid-cols-5">
        <div>
          <dt className="text-[11px] text-slate-500">Dispatch Date</dt>
          <dd className="mt-0.5 font-mono font-medium text-slate-900">
            {record.dispatch_date ?? "—"}
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-slate-500">Receipt Date</dt>
          <dd className="mt-0.5 font-mono font-medium text-slate-900">
            {record.receipt_date ?? "—"}
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-slate-500">Dispatched</dt>
          <dd className="mt-0.5 font-mono font-semibold text-slate-900 tabular-nums">
            {formatIndianNumber(record.dispatched_quantity)}
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-slate-500">Physically Received</dt>
          <dd className="mt-0.5 font-mono font-semibold text-slate-900 tabular-nums">
            {formatIndianNumber(record.physically_received_quantity)}
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-slate-500">Visibly Damaged</dt>
          <dd className="mt-0.5 font-mono font-semibold text-rose-800 tabular-nums">
            {formatIndianNumber(record.damaged_quantity)}
          </dd>
        </div>
      </dl>

      {/* Acceptance Statuses & Scope Clause */}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <EpistemicBadge
          label={`Quality Acceptance: ${humanize(record.quality_acceptance_status)}`}
          tone={record.quality_acceptance_status === "evidenced" ? "confirmed" : "warning"}
        />
        <EpistemicBadge
          label={`Final Qty Acceptance: ${humanize(record.final_quantity_acceptance_status)}`}
          tone={record.final_quantity_acceptance_status === "evidenced" ? "confirmed" : "warning"}
        />
      </div>

      {record.acceptance_scope_clause && (
        <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-amber-950">
          <strong className="font-semibold">Receipt Scope Clause: </strong>
          {record.acceptance_scope_clause}
        </p>
      )}

      {/* Lot-Level Breakdown */}
      {record.lots.length > 0 && (
        <div className="mt-3">
          <p className="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">
            Lot-Level Records ({record.lots.length})
          </p>
          <div className="mt-1.5 overflow-x-auto rounded-md border border-stone-200">
            <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
              <thead className="bg-stone-50 text-[10px] font-semibold text-slate-600 uppercase">
                <tr>
                  <th className="px-2.5 py-1.5">Lot</th>
                  <th className="px-2.5 py-1.5">Dispatched</th>
                  <th className="px-2.5 py-1.5">Received</th>
                  <th className="px-2.5 py-1.5">Status</th>
                  <th className="px-2.5 py-1.5">Provenance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 bg-white">
                {record.lots.map((lot) => (
                  <tr key={lot.evidence_node_id}>
                    <td className="px-2.5 py-1.5 font-medium text-slate-900">
                      {lot.lot_name ?? "Unnamed lot"}
                    </td>
                    <td className="px-2.5 py-1.5 font-mono tabular-nums">
                      {formatIndianNumber(lot.dispatched_quantity)}
                    </td>
                    <td className="px-2.5 py-1.5 font-mono tabular-nums">
                      {lot.received_quantity === null
                        ? "Pending"
                        : formatIndianNumber(lot.received_quantity)}
                    </td>
                    <td className="px-2.5 py-1.5">
                      {lot.is_count_pending ? (
                        <EpistemicBadge label="Count Pending" tone="warning" />
                      ) : (
                        <EpistemicBadge label="Counted" tone="confirmed" />
                      )}
                      {lot.status_note && (
                        <span className="ml-2 text-slate-600">{lot.status_note}</span>
                      )}
                    </td>
                    <td className="px-2.5 py-1.5">
                      <div className="flex flex-wrap gap-1">
                        {lot.provenance.map((p, idx) => (
                          <ProvenanceChip key={`${lot.evidence_node_id}-${idx}`} provenance={p} compact />
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Unverified Handwritten / Unsigned / Undated Quantities */}
      {record.unverified_quantities.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="text-[11px] font-semibold tracking-wide text-orange-900 uppercase">
            Unverified Handwritten / Unsigned Annotations ({record.unverified_quantities.length})
          </p>
          {record.unverified_quantities.map((uq) => (
            <div
              key={uq.uncertainty_node_id}
              className="rounded-md border border-orange-200 bg-orange-50/70 p-3 text-orange-950"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <EpistemicBadge state="unverified_handwritten" />
                  <span className="font-mono font-semibold tabular-nums">
                    Stated: {uq.stated_value}
                  </span>
                  <span className="text-[11px] text-orange-800">
                    signed={String(uq.is_signed)} · dated={String(uq.is_dated)} · binding=
                    {String(uq.is_binding)}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {uq.provenance.map((p, idx) => (
                    <ProvenanceChip key={`${uq.uncertainty_node_id}-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </div>
              <p className="mt-1 text-orange-900">{uq.description}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function PaymentSummaryPanel({
  summary,
  emptyLabel,
}: {
  summary: PaymentEvidenceSummary;
  emptyLabel: string;
}) {
  const hasAny =
    summary.confirmed_bank_settlements.length > 0 ||
    summary.unconfirmed_payment_advices.length > 0 ||
    summary.duplicate_utr_entries.length > 0 ||
    summary.reported_secondary_payments.length > 0;

  if (!hasAny) {
    return (
      <p className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-500">
        {emptyLabel}
      </p>
    );
  }

  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold text-slate-600 uppercase">
          Bank Confirmation Status:
        </span>
        <EpistemicBadge
          label={humanize(summary.bank_confirmation_status)}
          tone={
            summary.bank_confirmation_status === "confirmed"
              ? "confirmed"
              : summary.bank_confirmation_status === "unconfirmed_advice_only"
                ? "warning"
                : summary.bank_confirmation_status === "duplicate_only"
                  ? "missing"
                  : "neutral"
          }
        />
      </div>

      {/* Confirmed Bank Settlements */}
      {summary.confirmed_bank_settlements.length > 0 && (
        <div className="space-y-2">
          <p className="text-[11px] font-semibold text-emerald-900 uppercase">
            Confirmed Bank Settlements ({summary.confirmed_bank_settlements.length})
          </p>
          {summary.confirmed_bank_settlements.map((pay) => (
            <div
              key={pay.evidence_node_id}
              className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <EpistemicBadge state="bank_confirmed_settlement" />
                  <span className="font-mono font-semibold text-slate-900">
                    {pay.payment_reference_canonical ?? pay.payment_label ?? pay.evidence_node_id}
                  </span>
                  <span className="font-mono font-semibold text-slate-900 tabular-nums">
                    {formatAmount(pay.amount, pay.currency_iso ?? pay.currency_raw)}
                  </span>
                  {pay.payment_date && (
                    <span className="font-mono text-slate-600">{pay.payment_date}</span>
                  )}
                </div>
                <div className="flex flex-wrap gap-1">
                  {pay.provenance.map((p, idx) => (
                    <ProvenanceChip key={`${pay.evidence_node_id}-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Unconfirmed Payer-Side Payment Advices */}
      {summary.unconfirmed_payment_advices.length > 0 && (
        <div className="space-y-2">
          <p className="text-[11px] font-semibold text-orange-900 uppercase">
            Unconfirmed Payer-Side Payment Advices ({summary.unconfirmed_payment_advices.length})
          </p>
          {summary.unconfirmed_payment_advices.map((pay) => (
            <div
              key={pay.evidence_node_id}
              className="rounded-lg border border-orange-200 bg-white p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <EpistemicBadge state="payer_advice_unconfirmed" />
                  {pay.payment_label && (
                    <span className="font-semibold text-slate-900">{pay.payment_label}</span>
                  )}
                  <span className="font-mono text-slate-800">
                    {pay.payment_reference_canonical ?? pay.payment_reference_raw ?? "No UTR"}
                  </span>
                  <span className="font-mono font-semibold text-slate-900 tabular-nums">
                    {formatAmount(pay.amount, pay.currency_iso ?? pay.currency_raw)}
                  </span>
                  {pay.payment_date && (
                    <span className="font-mono text-slate-500">{pay.payment_date}</span>
                  )}
                  {pay.stated_status && (
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-slate-700">
                      Stated: {pay.stated_status}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap gap-1">
                  {pay.provenance.map((p, idx) => (
                    <ProvenanceChip key={`${pay.evidence_node_id}-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </div>
              {pay.confirmation_note && (
                <p className="mt-1.5 text-slate-600">{pay.confirmation_note}</p>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Suppressed Duplicate UTR Entries */}
      {summary.duplicate_utr_entries.length > 0 && (
        <div className="space-y-2">
          <p className="text-[11px] font-semibold text-rose-900 uppercase">
            Suppressed Duplicate UTR Entries ({summary.duplicate_utr_entries.length})
          </p>
          {summary.duplicate_utr_entries.map((dup) => (
            <div
              key={dup.evidence_node_id}
              className="rounded-lg border border-rose-200 bg-rose-50/60 p-3 text-rose-950"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <EpistemicBadge label="Duplicate UTR — Excluded" tone="missing" />
                  <span className="font-mono font-semibold">
                    {dup.payment_reference_canonical ?? dup.payment_reference_raw}
                  </span>
                  <span className="font-mono tabular-nums">
                    {formatAmount(dup.amount, dup.currency_iso ?? dup.currency_raw)}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {dup.provenance.map((p, idx) => (
                    <ProvenanceChip key={`${dup.evidence_node_id}-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </div>
              <p className="mt-1 text-rose-900">
                Duplicate of{" "}
                <span className="font-mono">{dup.duplicate_of_document_id ?? "primary record"}</span>
                {dup.duplicate_of_transaction_id
                  ? ` (in ${dup.duplicate_of_transaction_id})`
                  : ""}{" "}
                — excluded from distinct payment counts to prevent double-counting.
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function HoldsSummaryPanel({
  holds,
  emptyLabel,
}: {
  holds: HoldsAndDeductionsSummary;
  emptyLabel: string;
}) {
  const hasAny =
    holds.provisional_holds.length > 0 ||
    holds.approved_deductions.length > 0 ||
    holds.unspecified_or_disputed_holds.length > 0;

  if (!hasAny) {
    return (
      <p className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-500">
        {emptyLabel}
      </p>
    );
  }

  return (
    <div className="space-y-3 text-xs">
      {holds.provisional_holds.map((item) => (
        <div
          key={item.evidence_node_id}
          className="rounded-lg border border-orange-200 bg-orange-50/50 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <EpistemicBadge state="provisional_unagreed" />
              <span className="font-mono font-semibold text-slate-900 tabular-nums">
                {formatAmount(item.amount, item.currency_iso ?? item.currency_raw)}
              </span>
              <span className="text-[11px] text-orange-900">
                Never auto-subtracted from invoice totals
              </span>
            </div>
            <div className="flex flex-wrap gap-1">
              {item.provenance.map((p, idx) => (
                <ProvenanceChip key={`${item.evidence_node_id}-${idx}`} provenance={p} compact />
              ))}
            </div>
          </div>
          {item.reason && <p className="mt-1.5 text-slate-700">{item.reason}</p>}
          {item.missing_supporting_documents.length > 0 && (
            <p className="mt-1 text-[11px] text-orange-900">
              <strong className="font-semibold">Missing supporting artefacts:</strong>{" "}
              {item.missing_supporting_documents.join(", ")}
            </p>
          )}
        </div>
      ))}

      {holds.approved_deductions.map((item) => (
        <div
          key={item.evidence_node_id}
          className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <EpistemicBadge state="approved_deduction" />
              <span className="font-mono font-semibold text-slate-900 tabular-nums">
                {formatAmount(item.amount, item.currency_iso ?? item.currency_raw)}
              </span>
            </div>
            <div className="flex flex-wrap gap-1">
              {item.provenance.map((p, idx) => (
                <ProvenanceChip key={`${item.evidence_node_id}-${idx}`} provenance={p} compact />
              ))}
            </div>
          </div>
          {item.reason && <p className="mt-1 text-slate-700">{item.reason}</p>}
        </div>
      ))}

      {holds.unspecified_or_disputed_holds.map((item) => (
        <div
          key={item.evidence_node_id}
          className="rounded-lg border border-stone-200 bg-stone-50 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <EpistemicBadge label="Unspecified / Disputed Hold" tone="unlinked" />
              <span className="font-mono font-semibold text-slate-900 tabular-nums">
                {formatAmount(item.amount, item.currency_iso ?? item.currency_raw)}
              </span>
            </div>
            <div className="flex flex-wrap gap-1">
              {item.provenance.map((p, idx) => (
                <ProvenanceChip key={`${item.evidence_node_id}-${idx}`} provenance={p} compact />
              ))}
            </div>
          </div>
          {item.reason && <p className="mt-1 text-slate-700">{item.reason}</p>}
        </div>
      ))}
    </div>
  );
}

function SecondaryReportedList({ items }: { items: ReportedSecondaryEvidenceItem[] }) {
  if (items.length === 0) return null;
  return (
    <div className="space-y-2">
      <p className="text-[11px] font-semibold tracking-wide text-indigo-900 uppercase">
        Reported Secondary References — Not Counted as Independent Primary Evidence ({items.length})
      </p>
      {items.map((item) => (
        <div
          key={item.evidence_node_id}
          className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-3 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <EpistemicBadge state="reported_secondary" />
              <span className="font-medium text-slate-900">{item.label}</span>
            </div>
            <div className="flex flex-wrap gap-1">
              {item.provenance.map((p, idx) => (
                <ProvenanceChip key={`${item.evidence_node_id}-${idx}`} provenance={p} compact />
              ))}
            </div>
          </div>
          {item.reported_source_note && (
            <p className="mt-1 text-indigo-950">{item.reported_source_note}</p>
          )}
        </div>
      ))}
    </div>
  );
}

export interface ReconciliationViewProps {
  onOpenReview: () => void;
}

export function ReconciliationView({ onOpenReview }: ReconciliationViewProps) {
  const { reconciliationReport } = useLedger();
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);

  if (!reconciliationReport) {
    return (
      <section className="rounded-xl border border-stone-200 bg-white p-8 text-center text-xs text-slate-600 shadow-xs">
        No reconciliation report loaded yet. Upload PDFs or run the Synthetic Case 2 demo fixture
        first.
      </section>
    );
  }

  const cases = reconciliationReport.transaction_cases;
  const activeCase =
    cases.find((c) => c.case_id === selectedCaseId) ?? cases[0] ?? null;
  const unres = reconciliationReport.unresolved_evidence;

  return (
    <div className="space-y-6">
      {/* Verbatim Backend Non-Verdict Notice */}
      <div
        role="note"
        className="rounded-lg border border-stone-200 bg-white px-4 py-3 text-xs text-slate-700 shadow-xs"
      >
        <strong className="font-semibold text-slate-900">No Payable / Settlement Verdict: </strong>
        {reconciliationReport.summary.reconciliation_verdict_withheld_reason}
      </div>

      {/* Request-Wide Global Duplicate UTR Findings (if any) */}
      {reconciliationReport.global_duplicate_utrs.length > 0 && (
        <section
          aria-label="Global duplicate UTR findings"
          className="rounded-xl border border-rose-300 bg-rose-50/70 p-5 shadow-xs"
        >
          <h2 className="text-sm font-semibold text-rose-950">
            Global Duplicate UTR Alerts ({reconciliationReport.global_duplicate_utrs.length})
          </h2>
          <p className="mt-0.5 text-xs text-rose-900">
            Same UTR detected across multiple documents, transactions, bundles, or match states.
            Counted once globally to prevent double-counting.
          </p>
          <div className="mt-3 space-y-3">
            {reconciliationReport.global_duplicate_utrs.map((finding) => (
              <div
                key={finding.finding_id}
                className="rounded-lg border border-rose-200 bg-white p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold text-rose-900">
                      {finding.utr_canonical}
                    </span>
                    <EpistemicBadge
                      label={`${finding.occurrence_count} Occurrences`}
                      tone="missing"
                    />
                    {finding.spans_multiple_transactions && (
                      <EpistemicBadge label="Cross-Transaction" tone="warning" />
                    )}
                    {finding.spans_multiple_bundles && (
                      <EpistemicBadge label="Cross-Bundle" tone="warning" />
                    )}
                    {finding.spans_matched_and_unmatched && (
                      <EpistemicBadge label="Matched + Unmatched" tone="warning" />
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {finding.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${finding.finding_id}-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                </div>
                <p className="mt-2 text-slate-700">{finding.description}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* SECTION A: Confirmed Transaction Evidence */}
      <section aria-label="Confirmed transaction reconciliation" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Confirmed Transaction Evidence ({cases.length})
            </h2>
            <p className="text-xs text-slate-500">
              Computed strictly from explicitly linked or human-confirmed documents inside each
              transaction group.
            </p>
          </div>

          {cases.length > 1 && (
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Transaction cases">
              {cases.map((c) => (
                <button
                  key={c.case_id}
                  type="button"
                  role="tab"
                  aria-selected={activeCase?.case_id === c.case_id}
                  onClick={() => setSelectedCaseId(c.case_id)}
                  className={`rounded-md px-3 py-1.5 font-mono text-xs font-medium ${
                    activeCase?.case_id === c.case_id
                      ? "bg-slate-900 text-white"
                      : "border border-stone-300 bg-white text-slate-700 hover:bg-stone-50"
                  }`}
                >
                  {c.transaction_id}
                </button>
              ))}
            </div>
          )}
        </div>

        {!activeCase ? (
          <div className="rounded-xl border border-stone-200 bg-white p-6 text-xs text-slate-600">
            No confirmed transaction cases exist yet. Review unmatched documents below or confirm
            candidate links in Human Review.
          </div>
        ) : (
          <div className="space-y-5 rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
            {/* Case Header */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 pb-4">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-mono text-sm font-semibold text-slate-900">
                  {activeCase.transaction_id}
                </h3>
                <EpistemicBadge
                  label={humanize(activeCase.status)}
                  tone={
                    activeCase.status === "evidence_aligned"
                      ? "confirmed"
                      : activeCase.status === "discrepancies_identified"
                        ? "missing"
                        : "unlinked"
                  }
                />
                <span className="font-mono text-xs text-slate-500">
                  {activeCase.confirmed_document_ids.length} confirmed doc(s)
                </span>
              </div>
              <div className="flex flex-wrap gap-1">
                {activeCase.provenance.map((p, idx) => (
                  <ProvenanceChip key={`${activeCase.case_id}-p-${idx}`} provenance={p} compact />
                ))}
              </div>
            </div>

            {/* 1. Commercial Comparison & Invoice Presence vs Tax Validity */}
            <div className="space-y-3">
              <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                A. Commercial Comparison (Purchase Order vs. Invoice)
              </h4>

              {/* Invoice Presence vs Tax Validity Card */}
              {(() => {
                const ia = activeCase.commercial_comparison.invoice_assessment;
                return (
                  <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-900">
                          Invoice Presence vs. Tax Validity:
                        </span>
                        <EpistemicBadge
                          label={
                            ia.invoice_document_supplied
                              ? "Invoice Document Supplied"
                              : "Invoice Document Not Supplied"
                          }
                          tone={ia.invoice_document_supplied ? "confirmed" : "missing"}
                        />
                        <EpistemicBadge state={ia.tax_validity_status} />
                        <EpistemicBadge
                          label={
                            ia.valid_tax_invoice_requirement_satisfied
                              ? "Valid Tax Invoice Satisfied"
                              : "Valid Tax Invoice Not Satisfied"
                          }
                          tone={
                            ia.valid_tax_invoice_requirement_satisfied ? "confirmed" : "warning"
                          }
                        />
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {(ia.disclaimer_provenance.length > 0
                          ? ia.disclaimer_provenance
                          : ia.provenance
                        ).map((p, idx) => (
                          <ProvenanceChip key={`inv-assess-${idx}`} provenance={p} compact />
                        ))}
                      </div>
                    </div>
                    <p className="mt-2 text-slate-700">{ia.reason}</p>
                    {ia.non_tax_disclaimers.length > 0 && (
                      <div className="mt-2 rounded-md border border-orange-200 bg-orange-50 px-3 py-2 text-orange-950">
                        <strong className="font-semibold">Original Non-Tax Disclaimer: </strong>
                        {ia.non_tax_disclaimers.join(" | ")}
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Stated Commercial Totals */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-stone-200 p-3 text-xs">
                  <p className="text-[11px] font-semibold text-slate-500 uppercase">
                    Purchase Order Stated Total
                  </p>
                  {activeCase.commercial_comparison.ordered_totals.length > 0 ? (
                    activeCase.commercial_comparison.ordered_totals.map((t) => (
                      <div key={t.evidence_node_id} className="mt-1.5 space-y-1">
                        <p className="font-mono text-base font-semibold text-slate-900 tabular-nums">
                          {formatAmount(t.total_amount, t.currency_iso ?? t.currency_raw)}
                        </p>
                        <p className="text-slate-600 tabular-nums">
                          Ordered Qty:{" "}
                          {formatIndianNumber(
                            activeCase.commercial_comparison.ordered_quantity_total,
                          )}{" "}
                          {activeCase.commercial_comparison.ordered_quantity_unit ?? ""}
                          {t.tax_note ? ` · ${t.tax_note}` : ""}
                        </p>
                        <div className="flex flex-wrap gap-1">
                          {t.provenance.map((p, idx) => (
                            <ProvenanceChip key={`ot-${idx}`} provenance={p} compact />
                          ))}
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="mt-1 text-slate-500">No PO total recorded.</p>
                  )}
                </div>

                <div className="rounded-lg border border-stone-200 p-3 text-xs">
                  <p className="text-[11px] font-semibold text-slate-500 uppercase">
                    Invoice Stated Total
                  </p>
                  {activeCase.commercial_comparison.invoiced_totals.length > 0 ? (
                    activeCase.commercial_comparison.invoiced_totals.map((t) => (
                      <div key={t.evidence_node_id} className="mt-1.5 space-y-1">
                        <p className="font-mono text-base font-semibold text-slate-900 tabular-nums">
                          {formatAmount(t.total_amount, t.currency_iso ?? t.currency_raw)}
                        </p>
                        <p className="text-slate-600 tabular-nums">
                          Invoiced Qty:{" "}
                          {formatIndianNumber(
                            activeCase.commercial_comparison.invoiced_quantity_total,
                          )}{" "}
                          {activeCase.commercial_comparison.invoiced_quantity_unit ?? ""}
                          {t.tax_note ? ` · Tax note: ${t.tax_note}` : ""}
                        </p>
                        <div className="flex flex-wrap gap-1">
                          {t.provenance.map((p, idx) => (
                            <ProvenanceChip key={`it-${idx}`} provenance={p} compact />
                          ))}
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="mt-1 text-slate-500">No linked invoice total recorded.</p>
                  )}
                </div>
              </div>

              {/* Line Item Comparison Table */}
              {activeCase.commercial_comparison.line_item_comparisons.length > 0 && (
                <div className="overflow-x-auto rounded-lg border border-stone-200">
                  <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
                    <thead className="bg-stone-50 text-[11px] font-semibold text-slate-600 uppercase">
                      <tr>
                        <th className="px-3 py-2">Description</th>
                        <th className="px-3 py-2">Match Rule</th>
                        <th className="px-3 py-2">PO Qty / Price</th>
                        <th className="px-3 py-2">Invoice Qty / Price</th>
                        <th className="px-3 py-2">Provenance</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100 bg-white">
                      {(() => {
                        const docCurrency = new Map<string, string | null>();
                        for (const tot of activeCase.commercial_comparison.ordered_totals) {
                          docCurrency.set(tot.document_id, tot.currency_iso ?? tot.currency_raw);
                        }
                        for (const tot of activeCase.commercial_comparison.invoiced_totals) {
                          docCurrency.set(tot.document_id, tot.currency_iso ?? tot.currency_raw);
                        }
                        return activeCase.commercial_comparison.line_item_comparisons.map((cmp) => (
                          <tr key={cmp.comparison_id}>
                            <td className="px-3 py-2 font-medium text-slate-900">
                              {cmp.po_line?.item_description ??
                                cmp.invoice_line?.item_description ??
                                "—"}
                            </td>
                            <td className="px-3 py-2">
                              <EpistemicBadge
                                label={humanize(cmp.match_basis)}
                                tone={cmp.description_exact_match ? "confirmed" : "warning"}
                              />
                            </td>
                            <td className="px-3 py-2 font-mono tabular-nums">
                              {cmp.po_line
                                ? `${formatIndianNumber(cmp.po_line.quantity)} @ ${formatCurrency(
                                    cmp.po_line.unit_price,
                                    docCurrency.get(cmp.po_line.document_id) ?? null,
                                  )}`
                                : "—"}
                            </td>
                            <td className="px-3 py-2 font-mono tabular-nums">
                              {cmp.invoice_line
                                ? `${formatIndianNumber(cmp.invoice_line.quantity)} @ ${formatCurrency(
                                    cmp.invoice_line.unit_price,
                                    docCurrency.get(cmp.invoice_line.document_id) ?? null,
                                  )}`
                                : "—"}
                            </td>
                            <td className="px-3 py-2">
                              <div className="flex flex-wrap gap-1">
                                {cmp.provenance.map((p, idx) => (
                                  <ProvenanceChip
                                    key={`${cmp.comparison_id}-${idx}`}
                                    provenance={p}
                                    compact
                                  />
                                ))}
                              </div>
                            </td>
                          </tr>
                        ));
                      })()}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 2. Confirmed Delivery & Receipt Evidence */}
            <div className="space-y-3 border-t border-stone-200 pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                  B. Confirmed Delivery &amp; Receipt Evidence (
                  {activeCase.delivery_comparison.confirmed_delivery_records.length})
                </h4>
                {activeCase.delivery_comparison.confirmed_delivery_records.length > 0 && (
                  <div className="flex flex-wrap gap-2 font-mono text-xs text-slate-700 tabular-nums">
                    <span>
                      Dispatched:{" "}
                      {formatIndianNumber(
                        activeCase.delivery_comparison.dispatched_quantity_total,
                      )}
                    </span>
                    <span>·</span>
                    <span>
                      Received:{" "}
                      {formatIndianNumber(
                        activeCase.delivery_comparison.physically_received_quantity_total,
                      )}
                    </span>
                    <span>·</span>
                    <span>
                      Damaged:{" "}
                      {formatIndianNumber(
                        activeCase.delivery_comparison.damaged_quantity_total,
                      )}
                    </span>
                  </div>
                )}
              </div>

              {activeCase.delivery_comparison.confirmed_delivery_records.length === 0 ? (
                <p className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-600">
                  No delivery challan or warehouse receipt is confirmed linked to{" "}
                  <span className="font-mono">{activeCase.transaction_id}</span>. Check the
                  Unresolved Evidence section below or Human Review if unlinked delivery documents
                  exist.
                </p>
              ) : (
                <div className="space-y-3">
                  {activeCase.delivery_comparison.confirmed_delivery_records.map((rec) => (
                    <DeliveryRecordCard key={rec.document_id} record={rec} />
                  ))}
                </div>
              )}
            </div>

            {/* 3. Confirmed Payment Evidence */}
            <div className="space-y-3 border-t border-stone-200 pt-4">
              <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                C. Confirmed Transaction Payment Evidence
              </h4>
              <PaymentSummaryPanel
                summary={activeCase.payment_evidence}
                emptyLabel={`No payment advice or bank confirmation is confirmed linked to ${activeCase.transaction_id}.`}
              />
            </div>

            {/* 4. Confirmed Holds & Deductions */}
            <div className="space-y-3 border-t border-stone-200 pt-4">
              <h4 className="text-xs font-semibold tracking-wide text-slate-700 uppercase">
                D. Confirmed Transaction Holds &amp; Deductions
              </h4>
              <HoldsSummaryPanel
                holds={activeCase.holds_and_deductions}
                emptyLabel={`No holds or deductions are confirmed linked to ${activeCase.transaction_id}.`}
              />
            </div>

            {/* 5. Reported Secondary Evidence inside Confirmed Transaction */}
            {activeCase.reported_secondary_evidence.length > 0 && (
              <div className="border-t border-stone-200 pt-4">
                <SecondaryReportedList items={activeCase.reported_secondary_evidence} />
              </div>
            )}
          </div>
        )}
      </section>

      {/* SECTION B: Unresolved / Unmatched Evidence (Strictly Separated) */}
      <section
        aria-label="Unresolved and unlinked evidence"
        className="space-y-4 rounded-xl border-2 border-amber-200 bg-amber-50/35 p-5 shadow-xs"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-amber-950">
                Unresolved / Unlinked Evidence ({unres.unmatched_documents.length} Unmatched
                Document{unres.unmatched_documents.length === 1 ? "" : "s"})
              </h2>
              <EpistemicBadge
                label="Excluded from Confirmed Transaction Totals"
                tone="unlinked"
              />
            </div>
            <p className="mt-1 text-xs text-amber-900">
              These documents lack an explicit reference or human confirmation linking them to a
              transaction. Their facts are preserved transparently below without contaminating
              confirmed transaction comparisons.
            </p>
          </div>
          {unres.unmatched_documents.length > 0 && (
            <button
              type="button"
              onClick={onOpenReview}
              className="rounded-md bg-amber-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-800 focus-visible:outline-2 focus-visible:outline-amber-900"
            >
              Review Candidate Links &rarr;
            </button>
          )}
        </div>

        {unres.unmatched_documents.length === 0 ? (
          <p className="rounded-lg border border-amber-200 bg-white p-4 text-xs text-slate-600">
            No unmatched documents remain outside confirmed transaction groups.
          </p>
        ) : (
          <div className="space-y-4">
            {/* Unmatched Delivery Records */}
            {unres.delivery_records.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-xs font-semibold tracking-wide text-amber-950 uppercase">
                  Unmatched Delivery / Warehouse Records ({unres.delivery_records.length})
                </h3>
                {unres.delivery_records.map((rec) => (
                  <DeliveryRecordCard key={rec.document_id} record={rec} />
                ))}
              </div>
            )}

            {/* Unmatched Payment Evidence */}
            <div className="space-y-2">
              <h3 className="text-xs font-semibold tracking-wide text-amber-950 uppercase">
                Unmatched Payment Evidence
              </h3>
              <PaymentSummaryPanel
                summary={unres.payment_evidence}
                emptyLabel="No unmatched payment records."
              />
            </div>

            {/* Unmatched Holds & Deductions */}
            <div className="space-y-2">
              <h3 className="text-xs font-semibold tracking-wide text-amber-950 uppercase">
                Unmatched Holds &amp; Deductions
              </h3>
              <HoldsSummaryPanel
                holds={unres.holds_and_deductions}
                emptyLabel="No unmatched holds or deductions."
              />
            </div>

            {/* Unmatched Reported Secondary Evidence */}
            <SecondaryReportedList items={unres.reported_secondary_evidence} />
          </div>
        )}
      </section>
    </div>
  );
}
