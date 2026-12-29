/**
 * Screen 4 — Discrepancies, Missing vs. Unlinked Evidence & Unresolved Questions View.
 *
 * Strictly displays backend ReconciliationReport and TransactionEvidenceGraph items:
 * - Filterable discrepancy ledger distinguishing Confirmed Transaction vs. Unresolved Evidence
 * - Side-by-side separation of Supplied-but-Unlinked Evidence vs. Truly Missing (Not Supplied)
 * - Prioritized Unresolved Questions with required primary evidence and clickable provenance
 */

import { useMemo, useState } from "react";

import { EpistemicBadge } from "../components/EpistemicBadge";
import { ProvenanceChip } from "../components/ProvenanceChip";
import { useLedger } from "../state/ledgerStore";
import type {
  DiscrepancyCategory,
  ReconciliationDiscrepancy,
  UnresolvedQuestion,
} from "../types/contracts";
import { formatIndianNumber } from "../utils/formatCurrency";

const QUANTITY_DISCREPANCY_CATEGORIES = new Set<DiscrepancyCategory>([
  "quantity_mismatch",
  "dispatch_vs_receipt_shortage",
  "ordered_vs_dispatched_mismatch",
  "ordered_vs_received_mismatch",
  "damaged_goods",
  "pending_lot_count",
]);

/**
 * Format discrepancy comparison values only when the category is explicitly a
 * quantity. Monetary categories lack a currency field on ReconciliationDiscrepancy,
 * so they remain verbatim (never inferring currency from context).
 */
function formatDiscrepancyValue(
  value: string | null,
  category: DiscrepancyCategory,
): string {
  if (value === null) return "—";
  if (QUANTITY_DISCREPANCY_CATEGORIES.has(category)) {
    return formatIndianNumber(value);
  }
  return value;
}

function humanize(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export interface DiscrepanciesViewProps {
  onOpenReview: () => void;
}

export function DiscrepanciesView({ onOpenReview }: DiscrepanciesViewProps) {
  const { reconciliationReport, evidenceGraph } = useLedger();
  const [scopeFilter, setScopeFilter] = useState<"all" | "transaction" | "unresolved_evidence">(
    "all",
  );
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  const allDiscrepancies = useMemo<ReconciliationDiscrepancy[]>(() => {
    if (!reconciliationReport) return [];
    const txnDiscs = reconciliationReport.transaction_cases.flatMap((c) => c.discrepancies);
    const unresDiscs = reconciliationReport.unresolved_evidence.discrepancies;
    return [...txnDiscs, ...unresDiscs];
  }, [reconciliationReport]);

  const allQuestions = useMemo<UnresolvedQuestion[]>(() => {
    if (!reconciliationReport) return [];
    const txnQs = reconciliationReport.transaction_cases.flatMap((c) => c.unresolved_questions);
    const unresQs = reconciliationReport.unresolved_evidence.unresolved_questions;
    return [...txnQs, ...unresQs];
  }, [reconciliationReport]);

  const categories = useMemo(
    () => Array.from(new Set(allDiscrepancies.map((d) => d.category))).sort(),
    [allDiscrepancies],
  );

  const filteredDiscrepancies = useMemo(
    () =>
      allDiscrepancies.filter((d) => {
        if (scopeFilter !== "all" && d.scope !== scopeFilter) return false;
        if (categoryFilter !== "all" && d.category !== categoryFilter) return false;
        return true;
      }),
    [allDiscrepancies, scopeFilter, categoryFilter],
  );

  if (!reconciliationReport || !evidenceGraph) {
    return (
      <section className="rounded-xl border border-stone-200 bg-white p-8 text-center text-xs text-slate-600 shadow-xs">
        No discrepancies loaded yet. Upload PDFs or run the Synthetic Case 2 demo fixture first.
      </section>
    );
  }

  const unlinkedEvidence = evidenceGraph.available_unlinked_evidence;
  const missingRequirements = reconciliationReport.all_missing_evidence_requirements;

  return (
    <div className="space-y-6">
      {/* 1. Filterable Discrepancy Ledger */}
      <section
        aria-label="Identified discrepancies"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Identified Discrepancies ({filteredDiscrepancies.length} of {allDiscrepancies.length})
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              All discrepancies remain unresolved until primary supporting evidence is supplied.
              Factual deltas never represent payable deductions or legal conclusions.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-xs text-slate-600">
              <span>Scope</span>
              <select
                aria-label="Filter discrepancies by scope"
                value={scopeFilter}
                onChange={(e) =>
                  setScopeFilter(e.target.value as "all" | "transaction" | "unresolved_evidence")
                }
                className="rounded-md border border-stone-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-2 focus-visible:outline-slate-900"
              >
                <option value="all">All Scopes</option>
                <option value="transaction">Confirmed Transaction</option>
                <option value="unresolved_evidence">Unresolved Evidence (Unmatched)</option>
              </select>
            </label>

            <label className="flex items-center gap-1.5 text-xs text-slate-600">
              <span>Category</span>
              <select
                aria-label="Filter discrepancies by category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-md border border-stone-300 bg-white px-2 py-1 text-xs text-slate-800 focus-visible:outline-2 focus-visible:outline-slate-900"
              >
                <option value="all">All Categories</option>
                {categories.map((cat) => (
                  <option key={cat} value={cat}>
                    {humanize(cat)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        {filteredDiscrepancies.length === 0 ? (
          <p className="mt-4 rounded-lg border border-stone-200 bg-stone-50 p-4 text-xs text-slate-600">
            No discrepancies match the selected filters.
          </p>
        ) : (
          <ul className="mt-4 space-y-3">
            {filteredDiscrepancies.map((disc) => (
              <li
                key={disc.discrepancy_id}
                className={`rounded-lg border p-4 text-xs ${
                  disc.scope === "transaction"
                    ? "border-rose-200 bg-white"
                    : "border-amber-200 bg-amber-50/40"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <EpistemicBadge
                      label={
                        disc.scope === "transaction"
                          ? `Confirmed Transaction (${disc.transaction_id ?? "txn"})`
                          : "Unresolved Evidence (Unmatched)"
                      }
                      tone={disc.scope === "transaction" ? "confirmed" : "unlinked"}
                    />
                    <EpistemicBadge label={humanize(disc.category)} tone="missing" />
                    <EpistemicBadge label={humanize(disc.epistemic_status)} tone="neutral" />
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">
                    {disc.discrepancy_id}
                  </span>
                </div>

                <p className="mt-2 text-sm text-slate-900">{disc.description}</p>

                {(disc.expected_or_primary_value !== null ||
                  disc.observed_or_comparing_value !== null ||
                  disc.delta_value !== null) && (
                  <dl className="mt-2.5 grid grid-cols-1 gap-2 rounded-md bg-stone-50 p-2.5 sm:grid-cols-3">
                    <div>
                      <dt className="text-[10px] font-semibold text-slate-500 uppercase">
                        Expected / Primary
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-slate-900 tabular-nums">
                        {formatDiscrepancyValue(disc.expected_or_primary_value, disc.category)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-semibold text-slate-500 uppercase">
                        Observed / Comparing
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-slate-900 tabular-nums">
                        {formatDiscrepancyValue(disc.observed_or_comparing_value, disc.category)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-semibold text-slate-500 uppercase">
                        Factual Delta (Not a Deduction)
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-rose-800 tabular-nums">
                        {formatDiscrepancyValue(disc.delta_value, disc.category)}
                      </dd>
                    </div>
                  </dl>
                )}

                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-medium text-slate-500">Source Provenance:</span>
                  {disc.provenance.map((p, idx) => (
                    <ProvenanceChip
                      key={`${disc.discrepancy_id}-p-${idx}`}
                      provenance={p}
                      compact
                    />
                  ))}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 2. Side-by-Side Separation: Supplied-but-Unlinked vs. Truly Missing Evidence */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Supplied-but-Unlinked Evidence */}
        <section
          aria-label="Supplied but unlinked evidence"
          className="rounded-xl border border-amber-200 bg-white p-5 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-slate-900">
                  Supplied — Unlinked Evidence ({unlinkedEvidence.length})
                </h2>
                <EpistemicBadge state="supplied_but_unlinked" />
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                Documents exist in the input but are not explicitly linked to a transaction. Not
                counted as missing.
              </p>
            </div>
            {unlinkedEvidence.length > 0 && (
              <button
                type="button"
                onClick={onOpenReview}
                className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-950 hover:bg-amber-100"
              >
                Open Review
              </button>
            )}
          </div>

          {unlinkedEvidence.length === 0 ? (
            <p className="mt-4 rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-500">
              No supplied-but-unlinked evidence items.
            </p>
          ) : (
            <ul className="mt-4 space-y-3">
              {unlinkedEvidence.map((item) => (
                <li
                  key={item.item_id}
                  className="rounded-lg border border-amber-200 bg-amber-50/40 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">
                      {humanize(item.category)}
                    </span>
                    <span className="font-mono text-[11px] text-amber-900">
                      Target: {item.transaction_id}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-700">{item.description}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {item.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${item.item_id}-p-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Truly Missing Evidence Requirements (Not Supplied) */}
        <section
          aria-label="Truly missing evidence requirements"
          className="rounded-xl border border-rose-200 bg-white p-5 shadow-xs"
        >
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900">
              Truly Missing Evidence — Not Supplied ({missingRequirements.length})
            </h2>
            <EpistemicBadge state="not_supplied" />
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Supporting primary artefacts absent from the entire input or unsatisfied (for example,
            a valid tax invoice when only a non-tax invoice was supplied).
          </p>

          {missingRequirements.length === 0 ? (
            <p className="mt-4 rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs text-slate-500">
              No missing evidence requirements recorded.
            </p>
          ) : (
            <ul className="mt-4 space-y-3">
              {missingRequirements.map((req) => (
                <li
                  key={req.requirement_id}
                  className="rounded-lg border border-rose-200 bg-rose-50/40 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{humanize(req.category)}</span>
                    <span className="font-mono text-[11px] text-rose-900">
                      {req.scope === "transaction"
                        ? `Transaction ${req.transaction_id ?? ""}`
                        : `Document ${req.related_document_ids.join(", ")}`}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-700">{req.description}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {req.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${req.requirement_id}-p-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* 3. Unresolved Questions Requiring Human Action / Primary Evidence */}
      <section
        aria-label="Unresolved reconciliation questions"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
      >
        <h2 className="text-base font-semibold text-slate-900">
          Open Reconciliation Questions ({allQuestions.length})
        </h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Actionable evidence gaps and linkage questions surfaced by the deterministic engine.
        </p>

        {allQuestions.length === 0 ? (
          <p className="mt-4 rounded-lg border border-stone-200 bg-stone-50 p-4 text-xs text-slate-500">
            No open questions remaining.
          </p>
        ) : (
          <ul className="mt-4 space-y-3">
            {allQuestions.map((q) => (
              <li
                key={q.question_id}
                className="rounded-lg border border-stone-200 bg-stone-50/50 p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <EpistemicBadge
                      label={`Priority: ${q.priority.toUpperCase()}`}
                      tone={
                        q.priority === "high"
                          ? "missing"
                          : q.priority === "medium"
                            ? "warning"
                            : "neutral"
                      }
                    />
                    <EpistemicBadge
                      label={
                        q.scope === "transaction"
                          ? `Transaction ${q.transaction_id ?? ""}`
                          : "Unresolved Evidence"
                      }
                      tone={q.scope === "transaction" ? "confirmed" : "unlinked"}
                    />
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">{q.question_id}</span>
                </div>

                <p className="mt-2 font-semibold text-slate-900">{q.question}</p>
                <p className="mt-1 text-slate-600">{q.reason}</p>

                {q.required_evidence.length > 0 && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-medium text-slate-500">
                      Required Evidence:
                    </span>
                    {q.required_evidence.map((ev) => (
                      <span
                        key={ev}
                        className="rounded bg-white px-2 py-0.5 font-mono text-[11px] text-slate-800 ring-1 ring-stone-200"
                      >
                        {humanize(ev)}
                      </span>
                    ))}
                  </div>
                )}

                {q.provenance.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1">
                    {q.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${q.question_id}-p-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
