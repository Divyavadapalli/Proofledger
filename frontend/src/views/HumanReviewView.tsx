/**
 * Screen 5 — Human-in-the-Loop Evidence Review View.
 *
 * Strictly backed by POST /documents/review/queue and POST /documents/review/decide:
 * - Lists pending unconfirmed candidates with structured supporting signals & provenance
 * - Requires explicit two-step confirmation before submitting any confirm/reject decision
 * - Prevents duplicate submissions while a decision request is in flight
 * - Handles HTTP 409 stale-state conflicts with clear guidance & one-click queue reload
 *   against the immutable original baseMatchingResponse
 * - Separates Automatic Explicit-Reference Links from Human-Confirmed Links
 * - Preserves Rejected Candidates (suppressed from pending) and immutable Audit History
 */

import { useRef, useState } from "react";

import { EpistemicBadge, type EpistemicTone } from "../components/EpistemicBadge";
import { ProvenanceChip } from "../components/ProvenanceChip";
import { useLedger } from "../state/ledgerStore";
import type { ReviewAction, SignalCategory } from "../types/contracts";

function humanize(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function signalTone(category: SignalCategory): EpistemicTone {
  switch (category) {
    case "reference":
      return "demo";
    case "party":
      return "secondary";
    case "date":
      return "neutral";
    case "amount":
    case "quantity":
      return "warning";
    case "currency":
      return "confirmed";
    case "other":
      return "neutral";
  }
}

export interface HumanReviewViewProps {
  onOpenReconciliation: () => void;
}

export function HumanReviewView({ onOpenReconciliation }: HumanReviewViewProps) {
  const {
    reviewQueue,
    decisionHistory,
    matchingStateFingerprint,
    reviewStateFingerprint,
    isSubmittingDecision,
    reviewError,
    reviewErrorStatus,
    reviewErrorIsStale,
    submitReviewDecision,
    reloadReviewQueue,
    clearReviewError,
  } = useLedger();

  const [rationales, setRationales] = useState<Record<string, string>>({});
  const [pendingConfirm, setPendingConfirm] = useState<{
    candidateId: string;
    action: ReviewAction;
  } | null>(null);
  const [lastAppliedMessage, setLastAppliedMessage] = useState<string | null>(null);
  const inFlightGuardRef = useRef(false);

  if (!reviewQueue) {
    return (
      <section className="rounded-xl border border-stone-200 bg-white p-8 text-center text-xs text-slate-600 shadow-xs">
        No review queue loaded yet. Upload PDFs or run the Synthetic Case 2 demo fixture first.
      </section>
    );
  }

  const handleRequestAction = (candidateId: string, action: ReviewAction) => {
    if (isSubmittingDecision || inFlightGuardRef.current) return;
    setLastAppliedMessage(null);
    setPendingConfirm({ candidateId, action });
  };

  const handleApplyDecision = async () => {
    if (!pendingConfirm || isSubmittingDecision || inFlightGuardRef.current) {
      return;
    }
    inFlightGuardRef.current = true;
    const { candidateId, action } = pendingConfirm;
    const rationaleText = rationales[candidateId]?.trim() || null;

    try {
      const ok = await submitReviewDecision({
        candidate_id: candidateId,
        action,
        rationale: rationaleText,
      });
      if (ok) {
        setPendingConfirm(null);
        setRationales((prev) => {
          const next = { ...prev };
          delete next[candidateId];
          return next;
        });
        setLastAppliedMessage(
          action === "confirm"
            ? `Confirmed link (${candidateId}). Review queue, Evidence Graph, and Reconciliation Report were regenerated from the backend.`
            : `Rejected candidate (${candidateId}). Preserved in audit history and suppressed from pending suggestions.`,
        );
      }
    } finally {
      inFlightGuardRef.current = false;
    }
  };

  return (
    <div className="space-y-6">
      {/* Review Workflow Summary & State Fingerprints */}
      <section
        aria-label="Review workflow overview"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Human-in-the-Loop Evidence Review
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Candidate links never auto-merge documents or grant transaction membership. Every
              confirm or reject decision is immutable and replays against the original automatic
              matching baseline.
            </p>
          </div>
          <button
            type="button"
            disabled={isSubmittingDecision}
            onClick={() => void reloadReviewQueue()}
            className="rounded-md border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-stone-50 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-slate-900"
          >
            Reload Queue
          </button>
        </div>

        <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Pending Candidates</dt>
            <dd className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
              {reviewQueue.summary.pending_candidate_count}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Unmatched Docs</dt>
            <dd className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
              {reviewQueue.summary.unmatched_document_count}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Auto Explicit Links</dt>
            <dd className="mt-0.5 text-lg font-semibold text-emerald-800 tabular-nums">
              {reviewQueue.summary.automatic_confirmed_link_count}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Human Confirmed Links</dt>
            <dd className="mt-0.5 text-lg font-semibold text-teal-800 tabular-nums">
              {reviewQueue.summary.human_confirmed_link_count}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Rejected Candidates</dt>
            <dd className="mt-0.5 text-lg font-semibold text-slate-700 tabular-nums">
              {reviewQueue.summary.rejected_candidate_count}
            </dd>
          </div>
          <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2">
            <dt className="text-[11px] text-slate-500">Audit Decisions</dt>
            <dd className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
              {reviewQueue.summary.total_decision_count}
            </dd>
          </div>
        </dl>

        {(matchingStateFingerprint || reviewStateFingerprint) && (
          <details className="mt-3 rounded-md border border-stone-200/80 bg-stone-50/70 px-3 py-2 text-[11px] text-slate-600">
            <summary className="cursor-pointer font-medium text-slate-600 hover:text-slate-900">
              Audit &amp; technical metadata (state fingerprints)
            </summary>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 border-t border-stone-200/60 pt-2 font-mono text-[10px] text-slate-500">
              {matchingStateFingerprint && (
                <span>Base Matching Fingerprint: {matchingStateFingerprint.slice(0, 26)}&hellip;</span>
              )}
              {reviewStateFingerprint && (
                <span>Review State Fingerprint: {reviewStateFingerprint.slice(0, 26)}&hellip;</span>
              )}
            </div>
          </details>
        )}
      </section>

      {/* Success Banner After Backend Regeneration */}
      {lastAppliedMessage && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-950"
        >
          <p className="font-medium">{lastAppliedMessage}</p>
          <button
            type="button"
            onClick={onOpenReconciliation}
            className="rounded-md bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-emerald-900"
          >
            Inspect Updated Reconciliation &rarr;
          </button>
        </div>
      )}

      {/* HTTP 409 Stale-State / Conflict Error Banner */}
      {reviewError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3.5 text-xs text-rose-950"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="font-semibold">
                {reviewErrorIsStale
                  ? "Stale Review State Conflict (HTTP 409)"
                  : reviewErrorStatus === 409
                    ? "Review Decision Conflict (HTTP 409)"
                    : `Review Action Failed${reviewErrorStatus ? ` (HTTP ${reviewErrorStatus})` : ""}`}
              </p>
              <p className="mt-1 leading-relaxed text-rose-900">{reviewError}</p>
              {reviewErrorIsStale && (
                <p className="mt-1 text-rose-800">
                  The matching data or review decision chain changed since this queue was generated.
                  Reload the review queue to resync against the original matching baseline without
                  losing your baseline data.
                </p>
              )}
            </div>

            <div className="flex flex-wrap gap-2">
              {(reviewErrorIsStale || reviewErrorStatus === 409) && (
                <button
                  type="button"
                  disabled={isSubmittingDecision}
                  onClick={() => {
                    setPendingConfirm(null);
                    void reloadReviewQueue();
                  }}
                  className="rounded-md bg-rose-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-900 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-rose-900"
                >
                  Reload Review Queue
                </button>
              )}
              <button
                type="button"
                onClick={clearReviewError}
                className="rounded-md border border-rose-300 bg-white px-2.5 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100"
              >
                Dismiss
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 1. Pending Candidate Links */}
      <section aria-label="Pending candidate links" className="space-y-4">
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Pending Candidate Links ({reviewQueue.pending_candidates.length})
          </h3>
          <p className="text-xs text-slate-500">
            Review the deterministic supporting signals and source provenance before explicitly
            confirming or rejecting any candidate.
          </p>
        </div>

        {reviewQueue.pending_candidates.length === 0 ? (
          <div className="rounded-xl border border-stone-200 bg-white p-6 text-xs text-slate-600 shadow-xs">
            No pending candidate links remain in this session.
          </div>
        ) : (
          <div className="space-y-4">
            {reviewQueue.pending_candidates.map((cand) => {
              const isAwaitingThisConfirm = pendingConfirm?.candidateId === cand.candidate_id;
              const pendingAction = isAwaitingThisConfirm ? pendingConfirm.action : null;

              return (
                <article
                  key={cand.candidate_id}
                  aria-label={`Candidate ${cand.candidate_id}`}
                  className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
                >
                  {/* Candidate Header */}
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-100 pb-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <EpistemicBadge state="candidate_unconfirmed" />
                        <EpistemicBadge label={humanize(cand.match_rule)} tone="neutral" />
                      </div>
                      <h4 className="mt-2 text-sm font-semibold text-slate-900">
                        {humanize(cand.source_document_type)}{" "}
                        <span className="font-normal text-slate-500">
                          (p.{cand.source_pages.join(",")})
                        </span>{" "}
                        &rarr;{" "}
                        {cand.target_type === "transaction" ? "Transaction " : "Document "}
                        <span className="font-mono">{cand.target_id}</span>
                      </h4>
                      <details className="mt-1 text-[11px] text-slate-500">
                        <summary className="cursor-pointer hover:text-slate-800">
                          Technical identifiers
                        </summary>
                        <p className="mt-1 font-mono text-[10px] text-slate-500">
                          {cand.candidate_id} · Source: {cand.source_bundle_id} ·{" "}
                          {cand.source_filename} ({cand.source_original_document_id}) · Target docs:{" "}
                          {cand.target_document_ids.join(", ")}
                        </p>
                      </details>
                    </div>

                    <div className="flex flex-wrap gap-1">
                      {cand.provenance.slice(0, 2).map((p, idx) => (
                        <ProvenanceChip key={`${cand.candidate_id}-p-${idx}`} provenance={p} compact />
                      ))}
                    </div>
                  </div>

                  {/* Candidate Reason */}
                  <p className="mt-3 text-xs leading-relaxed text-slate-700">{cand.reason}</p>

                  {/* Supporting Signals */}
                  <div className="mt-4">
                    <p className="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">
                      Supporting Signals ({cand.supporting_signals.length})
                    </p>
                    <ul className="mt-2 space-y-2">
                      {cand.supporting_signals.map((sig, idx) => (
                        <li
                          key={`${cand.candidate_id}-sig-${idx}`}
                          className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 text-xs"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <EpistemicBadge
                                label={humanize(sig.category)}
                                tone={signalTone(sig.category)}
                              />
                              <span className="font-mono text-[11px] font-medium text-slate-700">
                                {sig.signal_code}
                              </span>
                            </div>
                            <div className="flex flex-wrap gap-1">
                              {sig.provenance.map((p, pIdx) => (
                                <ProvenanceChip
                                  key={`${cand.candidate_id}-sig-${idx}-p-${pIdx}`}
                                  provenance={p}
                                  compact
                                />
                              ))}
                            </div>
                          </div>
                          <p className="mt-1.5 text-slate-800">{sig.description}</p>
                          {(sig.source_value || sig.target_value) && (
                            <p className="mt-1 font-mono text-[11px] text-slate-600">
                              Source: {sig.source_value ?? "—"} · Target: {sig.target_value ?? "—"}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>

                  {/* Rationale & Explicit Confirm / Reject Controls */}
                  <div className="mt-4 space-y-3 border-t border-stone-200 pt-4">
                    <label className="block text-xs">
                      <span className="font-medium text-slate-700">
                        Reviewer Rationale (optional, recorded in immutable audit history)
                      </span>
                      <input
                        type="text"
                        disabled={isSubmittingDecision}
                        value={rationales[cand.candidate_id] ?? ""}
                        onChange={(e) =>
                          setRationales((prev) => ({
                            ...prev,
                            [cand.candidate_id]: e.target.value,
                          }))
                        }
                        placeholder="e.g., Confirmed challan date and lot count match PO shipment."
                        className="mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus-visible:outline-2 focus-visible:outline-slate-900 disabled:bg-stone-100"
                      />
                    </label>

                    {!isAwaitingThisConfirm ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={isSubmittingDecision}
                          onClick={() => handleRequestAction(cand.candidate_id, "confirm")}
                          className="rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-stone-300 focus-visible:outline-2 focus-visible:outline-teal-800"
                        >
                          Confirm Link
                        </button>
                        <button
                          type="button"
                          disabled={isSubmittingDecision}
                          onClick={() => handleRequestAction(cand.candidate_id, "reject")}
                          className="rounded-md border border-rose-300 bg-rose-50 px-3.5 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-rose-800"
                        >
                          Reject Candidate
                        </button>
                      </div>
                    ) : (
                      <div
                        role="region"
                        aria-label={`Confirm ${pendingAction} action for ${cand.candidate_id}`}
                        className={`rounded-lg border p-3.5 text-xs ${
                          pendingAction === "confirm"
                            ? "border-teal-300 bg-teal-50/70 text-teal-950"
                            : "border-rose-300 bg-rose-50/70 text-rose-950"
                        }`}
                      >
                        <p className="font-semibold">
                          {pendingAction === "confirm"
                            ? `Confirm explicit link: ${cand.source_document_id} -> ${cand.target_id}?`
                            : `Reject candidate link: ${cand.source_document_id} -> ${cand.target_id}?`}
                        </p>
                        <p className="mt-1 leading-relaxed">
                          {pendingAction === "confirm"
                            ? "This records an immutable human review decision, adds only this link (without confirming sibling candidates), and regenerates the Evidence Graph and Reconciliation Report from the backend."
                            : "This records an immutable rejection in the audit history and suppresses this candidate from future pending suggestions."}
                        </p>
                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            disabled={isSubmittingDecision}
                            onClick={() => void handleApplyDecision()}
                            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50 ${
                              pendingAction === "confirm"
                                ? "bg-teal-800 hover:bg-teal-900"
                                : "bg-rose-800 hover:bg-rose-900"
                            }`}
                          >
                            {isSubmittingDecision
                              ? "Submitting Decision..."
                              : pendingAction === "confirm"
                                ? "Confirm & Apply Link"
                                : "Confirm Rejection"}
                          </button>
                          <button
                            type="button"
                            disabled={isSubmittingDecision}
                            onClick={() => setPendingConfirm(null)}
                            className="rounded-md border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-stone-50 disabled:opacity-50"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* 2. Automatic Confirmed Links vs. Human Confirmed Links */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section
          aria-label="Automatic confirmed links"
          className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Automatic Explicit-Reference Links ({reviewQueue.automatic_confirmed_links.length})
            </h3>
            <EpistemicBadge state="automatic_explicit_reference" />
          </div>
          {reviewQueue.automatic_confirmed_links.length === 0 ? (
            <p className="mt-3 text-xs text-slate-500">None.</p>
          ) : (
            <ul className="mt-3 space-y-2.5">
              {reviewQueue.automatic_confirmed_links.map((link) => (
                <li
                  key={link.link_id}
                  className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-slate-900">
                      {link.transaction_id}: {link.source_original_document_id} &harr;{" "}
                      {link.target_original_document_id}
                    </span>
                    {link.matched_value && (
                      <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] text-emerald-800">
                        {link.matched_value}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-slate-600">{link.rationale}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {link.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${link.link_id}-p-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section
          aria-label="Human confirmed links"
          className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Human-Confirmed Links ({reviewQueue.human_confirmed_links.length})
            </h3>
            <EpistemicBadge state="human_confirmed" />
          </div>
          {reviewQueue.human_confirmed_links.length === 0 ? (
            <p className="mt-3 text-xs text-slate-500">No human-confirmed links recorded yet.</p>
          ) : (
            <ul className="mt-3 space-y-2.5">
              {reviewQueue.human_confirmed_links.map((link) => (
                <li
                  key={link.link_id}
                  className="rounded-lg border border-teal-200 bg-teal-50/40 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-slate-900">
                      {link.transaction_id}: {link.source_original_document_id} &harr;{" "}
                      {link.target_original_document_id}
                    </span>
                    {link.review_decision_id && (
                      <span className="rounded bg-teal-100 px-1.5 py-0.5 font-mono text-[11px] text-teal-900">
                        {link.review_decision_id}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-slate-700">{link.rationale}</p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {link.provenance.map((p, idx) => (
                      <ProvenanceChip key={`${link.link_id}-hp-${idx}`} provenance={p} compact />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* 3. Rejected Candidates (Preserved & Suppressed) */}
      <section
        aria-label="Rejected candidates"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
      >
        <h3 className="text-sm font-semibold text-slate-900">
          Rejected Candidates — Suppressed from Pending Queue (
          {reviewQueue.rejected_candidates.length})
        </h3>
        {reviewQueue.rejected_candidates.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">No rejected candidates in this session.</p>
        ) : (
          <ul className="mt-3 space-y-2.5">
            {reviewQueue.rejected_candidates.map((rej) => (
              <li
                key={rej.decision_id}
                className="rounded-lg border border-stone-200 bg-stone-50 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <EpistemicBadge label="Rejected" tone="neutral" />
                    <span className="font-mono font-semibold text-slate-900">
                      {rej.candidate_id}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">{rej.decision_id}</span>
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">{rej.decided_at}</span>
                </div>
                {rej.rationale && <p className="mt-1 text-slate-700">Rationale: {rej.rationale}</p>}
                <div className="mt-2 flex flex-wrap gap-1">
                  {rej.provenance.map((p, idx) => (
                    <ProvenanceChip key={`${rej.decision_id}-p-${idx}`} provenance={p} compact />
                  ))}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 4. Immutable Decision Audit History */}
      <section
        aria-label="Decision audit history"
        className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs"
      >
        <h3 className="text-sm font-semibold text-slate-900">
          Decision Audit History ({decisionHistory.length})
        </h3>
        <p className="mt-0.5 text-xs text-slate-500">
          Chronological immutable record held in the current stateless session. Reviewer identity
          remains unrecorded until server-side authentication is added.
        </p>

        {decisionHistory.length === 0 ? (
          <p className="mt-3 text-xs text-slate-500">No review decisions recorded yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto rounded-lg border border-stone-200">
            <table className="min-w-full divide-y divide-stone-200 text-left text-xs">
              <thead className="bg-stone-50 text-[11px] font-semibold text-slate-600 uppercase">
                <tr>
                  <th className="px-3 py-2">Decision ID</th>
                  <th className="px-3 py-2">Action</th>
                  <th className="px-3 py-2">Candidate</th>
                  <th className="px-3 py-2">Resulting Txn</th>
                  <th className="px-3 py-2">Reviewer</th>
                  <th className="px-3 py-2">UTC Timestamp</th>
                  <th className="px-3 py-2">Rationale</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100 bg-white">
                {decisionHistory.map((dec) => (
                  <tr key={dec.decision_id}>
                    <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                      {dec.decision_id}
                    </td>
                    <td className="px-3 py-2">
                      <EpistemicBadge
                        label={dec.action === "confirm" ? "Confirmed" : "Rejected"}
                        tone={dec.action === "confirm" ? "human_confirmed" : "neutral"}
                      />
                    </td>
                    <td className="px-3 py-2 font-mono text-slate-800">{dec.candidate_id}</td>
                    <td className="px-3 py-2 font-mono text-slate-700">
                      {dec.resulting_transaction_id ?? "—"}
                    </td>
                    <td className="px-3 py-2 text-slate-600">
                      {dec.reviewer.display_name ??
                        dec.reviewer.reviewer_id ??
                        dec.reviewer.identity_source}
                    </td>
                    <td className="px-3 py-2 font-mono text-slate-600">{dec.decided_at}</td>
                    <td className="px-3 py-2 text-slate-700">{dec.rationale ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
