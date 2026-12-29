/**
 * Activity destination — consolidated session audit trail and rejected decisions.
 *
 * Strictly reads existing backend ReviewQueueResponse and decisionHistory state.
 * Raw cryptographic fingerprints and internal IDs stay progressively disclosed.
 */

import { EpistemicBadge } from "../components/EpistemicBadge";
import { ProvenanceChip } from "../components/ProvenanceChip";
import { useLedger } from "../state/ledgerStore";
import { RELATIONSHIP_STATE_META } from "../types/statusDimensions";

export interface ActivityViewProps {
  onOpenEvidence: () => void;
  onOpenTransactions: () => void;
}

export function ActivityView({ onOpenEvidence, onOpenTransactions }: ActivityViewProps) {
  const {
    reviewQueue,
    decisionHistory,
    matchingStateFingerprint,
    reviewStateFingerprint,
    uploadedFiles,
    dataSourceMode,
    activeFixtureLabel,
  } = useLedger();

  const autoCount = reviewQueue?.summary.automatic_confirmed_link_count ?? 0;
  const humanCount = reviewQueue?.summary.human_confirmed_link_count ?? 0;
  const rejectedCount = reviewQueue?.summary.rejected_candidate_count ?? 0;
  const pendingCount = reviewQueue?.summary.pending_candidate_count ?? 0;

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Activity &amp; Audit History</h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Chronological record of session uploads and immutable human review decisions. All
              decisions replay against the original automatic matching baseline.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={onOpenEvidence}
              className="rounded-md border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-stone-50"
            >
              Review Evidence
            </button>
            <button
              type="button"
              onClick={onOpenTransactions}
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              Open Transactions
            </button>
          </div>
        </div>

        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2.5">
            <dt className="text-[11px] text-slate-500">
              {RELATIONSHIP_STATE_META.automatically_linked.label}
            </dt>
            <dd className="mt-0.5 text-lg font-semibold text-emerald-800 tabular-nums">
              {autoCount}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2.5">
            <dt className="text-[11px] text-slate-500">
              {RELATIONSHIP_STATE_META.human_confirmed.label}
            </dt>
            <dd className="mt-0.5 text-lg font-semibold text-teal-800 tabular-nums">
              {humanCount}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2.5">
            <dt className="text-[11px] text-slate-500">
              {RELATIONSHIP_STATE_META.pending_review.label}
            </dt>
            <dd className="mt-0.5 text-lg font-semibold text-amber-800 tabular-nums">
              {pendingCount}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2.5">
            <dt className="text-[11px] text-slate-500">
              {RELATIONSHIP_STATE_META.rejected.label}
            </dt>
            <dd className="mt-0.5 text-lg font-semibold text-slate-700 tabular-nums">
              {rejectedCount}
            </dd>
          </div>
        </dl>

        {(dataSourceMode || matchingStateFingerprint || reviewStateFingerprint) && (
          <details className="mt-4 rounded-md border border-stone-200/80 bg-stone-50/70 px-3 py-2 text-xs text-slate-600">
            <summary className="cursor-pointer font-medium text-slate-600 hover:text-slate-900">
              Session metadata &amp; state fingerprints
            </summary>
            <div className="mt-2 space-y-1 border-t border-stone-200/70 pt-2 font-mono text-[11px] text-slate-500">
              <p>Mode: {dataSourceMode ?? "none"}</p>
              {activeFixtureLabel && <p>Fixture: {activeFixtureLabel}</p>}
              {matchingStateFingerprint && <p>Base Matching: {matchingStateFingerprint}</p>}
              {reviewStateFingerprint && <p>Review State: {reviewStateFingerprint}</p>}
            </div>
          </details>
        )}
      </section>

      <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
        <h3 className="text-sm font-semibold text-slate-900">
          Human Review Decisions ({decisionHistory.length})
        </h3>
        {decisionHistory.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">
            No human review decisions recorded yet in this session.
          </p>
        ) : (
          <ol className="mt-3 divide-y divide-stone-100">
            {decisionHistory.map((d) => (
              <li key={d.decision_id} className="flex flex-wrap items-start justify-between gap-3 py-3 text-xs">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <EpistemicBadge
                      label={d.action === "confirm" ? "Human Confirmed" : "Rejected"}
                      tone={d.action === "confirm" ? "human_confirmed" : "neutral"}
                    />
                    <span className="font-medium text-slate-900">
                      {d.source_filename} (p.{d.source_pages.join(",")}) &rarr;{" "}
                      <span className="font-mono">{d.resulting_transaction_id ?? d.target_id}</span>
                    </span>
                  </div>
                  {d.rationale && <p className="text-slate-600">Rationale: {d.rationale}</p>}
                  <p className="text-[11px] text-slate-500 tabular-nums">
                    Recorded: {d.decided_at} · Reviewer: {d.reviewer.display_name ?? "Unrecorded"}
                  </p>
                  <details className="text-[11px] text-slate-500">
                    <summary className="cursor-pointer hover:text-slate-800">Audit ID</summary>
                    <p className="mt-0.5 font-mono text-[10px]">
                      {d.decision_id} · {d.candidate_id}
                    </p>
                  </details>
                </div>
                <div className="flex flex-wrap gap-1">
                  {d.provenance.slice(0, 1).map((p, idx) => (
                    <ProvenanceChip key={`${d.decision_id}-p-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>

      {uploadedFiles.length > 0 && (
        <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-semibold text-slate-900">
            Session Uploads ({uploadedFiles.length})
          </h3>
          <ul className="mt-3 divide-y divide-stone-100 text-xs">
            {uploadedFiles.map((f) => (
              <li key={f.fileId} className="flex items-center justify-between py-2">
                <span className="font-medium text-slate-800">{f.filename}</span>
                <EpistemicBadge
                  label={f.status}
                  tone={
                    f.status === "succeeded"
                      ? "confirmed"
                      : f.status === "failed"
                        ? "missing"
                        : "neutral"
                  }
                />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
